@echo off
call .venv\Scripts\activate
start "" http://localhost:8000
python -m uvicorn app.server:app --port 8000
