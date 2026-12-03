"""
enrichment.py - live external enrichment for extracted leads.

Input : extracted_jsons (list of dicts from extractor.extract_data)
Output: enrich_content (list of {"external_id": ..., "enrichment": {...}})

Each enrichment object matches the assignment schema:
{
  "domain_valid": bool,
  "is_free_email": bool,
  "website_live": bool,
  "website_status_code": int | None,
  "website_title": str | None,
  "enrichment_errors": [str]
}

Dependencies: standard library only. `dnspython` is optional but recommended
(pip install dnspython) - without it, MX records cannot be checked and the
code falls back to a plain A/AAAA resolution check.

Usage:
    from enrichment import enrich_content
    enrich_content(extracted_jsons)

    python enrichment.py extracted.json -o enrich_content.json
"""

from __future__ import annotations

import argparse
import html
import ipaddress
import json
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any

try:
    import dns.exception
    import dns.resolver

    HAS_DNSPYTHON = True
except ImportError:  # optional dependency
    HAS_DNSPYTHON = False

HTTP_TIMEOUT = 5          # seconds, per request
DNS_TIMEOUT = 5           # seconds
MAX_BODY_BYTES = 65_536   # only read the first 64 KB to find <title>
MAX_WORKERS = 5           # controlled concurrency for batches
USER_AGENT = "LeadTriageBot/1.0 (+enrichment check)"

FREE_EMAIL_PROVIDERS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.in", "yahoo.co.in",
    "ymail.com", "outlook.com", "hotmail.com", "live.com", "msn.com",
    "aol.com", "icloud.com", "me.com", "mac.com", "proton.me",
    "protonmail.com", "gmx.com", "gmx.net", "mail.com", "zoho.com",
    "yandex.com", "rediffmail.com", "qq.com", "163.com",
}

_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


# --------------------------------------------------------------------------
# Domain helpers
# --------------------------------------------------------------------------
def normalize_domain(value: str | None) -> str | None:
    """Turn 'https://WWW.Acme.io/path' or 'acme.io' into a bare hostname."""
    if not value or not isinstance(value, str):
        return None
    v = value.strip().lower()
    if "://" in v:
        v = urllib.parse.urlparse(v).hostname or ""
    else:
        v = v.split("/")[0].split("?")[0].split("#")[0]
    v = v.split(":")[0].strip(".")
    return v if _HOSTNAME_RE.match(v) else None


def email_domain(email: str | None) -> str | None:
    if not email or not _EMAIL_RE.match(email.strip()):
        return None
    return normalize_domain(email.strip().rsplit("@", 1)[1])


# --------------------------------------------------------------------------
# DNS / MX verification
# --------------------------------------------------------------------------
def check_dns(domain: str) -> tuple[bool, str | None]:
    """
    Returns (valid, error_message). Valid = MX records exist, or (per RFC 5321
    fallback) the domain resolves to an address. Without dnspython, only the
    address check is possible.
    """
    if HAS_DNSPYTHON:
        resolver = dns.resolver.Resolver()
        resolver.lifetime = DNS_TIMEOUT
        resolver.timeout = DNS_TIMEOUT
        try:
            if list(resolver.resolve(domain, "MX")):
                return True, None
        except dns.resolver.NXDOMAIN:
            return False, f"dns: domain '{domain}' does not exist (NXDOMAIN)"
        except dns.resolver.NoAnswer:
            pass  # no MX; try address records below
        except dns.exception.Timeout:
            return False, f"dns: MX lookup for '{domain}' timed out"
        except Exception as exc:  # noqa: BLE001
            return False, f"dns: MX lookup failed for '{domain}': {type(exc).__name__}"
        for rtype in ("A", "AAAA"):
            try:
                if list(resolver.resolve(domain, rtype)):
                    return True, None
            except Exception:  # noqa: BLE001
                continue
        return False, f"dns: '{domain}' has no MX or address records"

    # Fallback: stdlib can only tell us whether the name resolves.
    try:
        socket.setdefaulttimeout(DNS_TIMEOUT)
        socket.getaddrinfo(domain, None)
        return True, None
    except socket.gaierror:
        return False, f"dns: '{domain}' does not resolve"
    except Exception as exc:  # noqa: BLE001
        return False, f"dns: lookup failed for '{domain}': {type(exc).__name__}"


# --------------------------------------------------------------------------
# SSRF guard + live website check
# --------------------------------------------------------------------------
class UnsafeURLError(Exception):
    pass


def assert_public_url(url: str) -> None:
    """Reject non-http(s) schemes and hosts resolving to non-public IPs."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURLError(f"scheme '{parsed.scheme}' not allowed")
    host = parsed.hostname
    if not host:
        raise UnsafeURLError("missing hostname")
    try:
        infos = socket.getaddrinfo(host, parsed.port or 80, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise UnsafeURLError(f"cannot resolve '{host}'") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise UnsafeURLError(f"'{host}' resolves to non-public address {ip}")


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Re-validates every redirect target so a public site can't bounce us inward."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        assert_public_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirectHandler)


def _extract_title(body: bytes, content_type: str | None) -> str | None:
    charset = "utf-8"
    if content_type:
        m = re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE)
        if m:
            charset = m.group(1)
    try:
        text = body.decode(charset, errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    m = _TITLE_RE.search(text)
    if not m:
        return None
    title = re.sub(r"\s+", " ", html.unescape(m.group(1))).strip()
    return title[:200] or None


def check_website(domain: str) -> dict[str, Any]:
    """
    Live GET against https://domain (falling back to http://). Returns
    {"status_code", "title", "error"}; never raises.
    """
    last_error: str | None = None
    for scheme in ("https", "http"):
        url = f"{scheme}://{domain}"
        try:
            assert_public_url(url)
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with _opener.open(req, timeout=HTTP_TIMEOUT) as resp:
                body = resp.read(MAX_BODY_BYTES)
                return {
                    "status_code": resp.status,
                    "title": _extract_title(body, resp.headers.get("Content-Type")),
                    "error": None,
                }
        except urllib.error.HTTPError as exc:
            # Server answered with 4xx/5xx: it exists, but report the code.
            title = None
            try:
                title = _extract_title(exc.read(MAX_BODY_BYTES), exc.headers.get("Content-Type"))
            except Exception:  # noqa: BLE001
                pass
            return {
                "status_code": exc.code,
                "title": title,
                "error": f"http: {url} returned status {exc.code}",
            }
        except UnsafeURLError as exc:
            return {"status_code": None, "title": None, "error": f"blocked unsafe url: {exc}"}
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, socket.timeout) or "timed out" in str(reason).lower():
                last_error = f"http: {url} timed out after {HTTP_TIMEOUT}s"
            else:
                last_error = f"http: {url} unreachable ({reason})"
        except socket.timeout:
            last_error = f"http: {url} timed out after {HTTP_TIMEOUT}s"
        except Exception as exc:  # noqa: BLE001
            last_error = f"http: {url} failed ({type(exc).__name__})"
    return {"status_code": None, "title": None, "error": last_error}


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def enrich_lead(lead: dict[str, Any]) -> dict[str, Any]:
    """Enrich one extracted lead. Never raises; failures go to enrichment_errors."""
    errors: list[str] = []
    result: dict[str, Any] = {
        "domain_valid": False,
        "is_free_email": False,
        "website_live": False,
        "website_status_code": None,
        "website_title": None,
        "enrichment_errors": errors,
    }

    try:
        raw_email = lead.get("email")
        e_domain = email_domain(raw_email)
        c_domain = normalize_domain(lead.get("company_domain"))

        if raw_email and not e_domain:
            errors.append(f"email: '{raw_email}' is not a valid email address")

        result["is_free_email"] = bool(e_domain and e_domain in FREE_EMAIL_PROVIDERS)

        # 1) DNS/MX: verify the email's domain if there is one, else the company domain.
        dns_target = e_domain or c_domain
        if dns_target:
            valid, err = check_dns(dns_target)
            result["domain_valid"] = valid
            if err:
                errors.append(err)
            if not HAS_DNSPYTHON:
                errors.append("dns: dnspython not installed; MX records not checked (address check only)")
        else:
            errors.append("dns: no email or company domain available to verify")

        # 2) Website: company domain, else the email domain if it is a business one.
        site_target = c_domain or (e_domain if e_domain and not result["is_free_email"] else None)
        if site_target:
            site = check_website(site_target)
            code = site["status_code"]
            result["website_status_code"] = code
            result["website_title"] = site["title"]
            result["website_live"] = code is not None and code < 400
            if site["error"]:
                errors.append(site["error"])
        else:
            errors.append("website: no company domain available to check")

    except Exception as exc:  # noqa: BLE001 - last-resort guard
        errors.append(f"enrichment: unexpected failure ({type(exc).__name__}: {exc})")

    return result


def enrich_content(
    extracted_jsons: list[dict[str, Any]], max_workers: int = MAX_WORKERS
) -> list[dict[str, Any]]:
    """
    Enrich a batch of extracted leads with bounded concurrency.
    Output order matches input order.
    """
    if not extracted_jsons:
        return []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        enrichments = list(pool.map(enrich_lead, extracted_jsons))
    return [
        {"external_id": lead.get("external_id"), "enrichment": enr}
        for lead, enr in zip(extracted_jsons, enrichments)
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrich extracted leads.")
    parser.add_argument("input", help="JSON file containing the extracted_jsons list")
    parser.add_argument("-o", "--output", default="enrich_content.json")
    args = parser.parse_args()

    with open(args.input, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = [data]

    result = enrich_content(data)
    with open(args.output, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print(f"Wrote {len(result)} enrichment record(s) to {args.output}", file=sys.stderr)


if __name__ == "__main__":
    main()