#!/bin/sh
. .venv/bin/activate
python -m uvicorn app.server:app --port 8000
