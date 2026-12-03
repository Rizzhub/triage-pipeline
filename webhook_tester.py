from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import requests


@dataclass
class WebhookTestResult:
    url: str
    is_valid_post: bool
    status_code: int | None
    message: str
    response_body: Any = None


def validate_webhook_url(url: str) -> tuple[bool, str]:
    cleaned = (url or "").strip()
    if not cleaned:
        return False, "Webhook URL is empty."

    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https"):
        return False, "Webhook URL must start with http:// or https://."
    if not parsed.netloc:
        return False, "Webhook URL is missing a valid host."

    return True, "URL format is valid."


def test_webhook_post(
    url: str,
    payload: dict[str, Any] | None = None,
    timeout: float = 10.0,
    allow_405_as_reachable: bool = False,
) -> WebhookTestResult:
    """
    Send a HEAD request to `url` to check reachability without sending a POST body.
    """
    valid_fmt, fmt_msg = validate_webhook_url(url)
    if not valid_fmt:
        return WebhookTestResult(
            url=url,
            is_valid_post=False,
            status_code=None,
            message=fmt_msg,
        )

    cleaned_url = url.strip()

    try:
        resp = requests.head(
            cleaned_url,
            timeout=timeout,
            allow_redirects=True,
        )
    except requests.Timeout:
        return WebhookTestResult(
            url=cleaned_url,
            is_valid_post=False,
            status_code=None,
            message=f"HEAD request timed out after {timeout}s.",
        )
    except requests.ConnectionError as exc:
        return WebhookTestResult(
            url=cleaned_url,
            is_valid_post=False,
            status_code=None,
            message=f"Connection failed: {exc}",
        )
    except requests.RequestException as exc:
        return WebhookTestResult(
            url=cleaned_url,
            is_valid_post=False,
            status_code=None,
            message=f"Request error: {exc}",
        )

    if 200 <= resp.status_code < 300:
        return WebhookTestResult(
            url=cleaned_url,
            is_valid_post=True,
            status_code=resp.status_code,
            message=f"HEAD succeeded (HTTP {resp.status_code}).",
            response_body=dict(resp.headers),
        )

    if resp.status_code == 405 and allow_405_as_reachable:
        return WebhookTestResult(
            url=cleaned_url,
            is_valid_post=False,
            status_code=resp.status_code,
            message="Endpoint reachable, but HTTP 405 Method Not Allowed for HEAD.",
            response_body=dict(resp.headers),
        )

    return WebhookTestResult(
        url=cleaned_url,
        is_valid_post=False,
        status_code=resp.status_code,
        message=f"HEAD returned HTTP {resp.status_code}.",
        response_body=dict(resp.headers),
    )


if __name__ == "__main__":
    test_url = input("Enter webhook URL: ").strip()
    res = test_webhook_post(test_url)
    print(f"Reachable: {res.is_valid_post} | Status: {res.status_code} | {res.message}")