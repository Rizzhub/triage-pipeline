#!/usr/bin/env bash
set -e

uvicorn main:app --host 127.0.0.1 --port 8000 &
streamlit run dashboard.py --server.port 8502 --server.address 127.0.0.1 --server.headless true &

exec streamlit run livesite.py --server.port "$PORT" --server.address 0.0.0.0 --server.headless true