"""Line Awaaz server.

Browser  <-- WebSocket -->  this server  <-- Gemini Live API -->  Gemini
  mic audio (PCM 16 kHz) goes up, spoken replies (PCM 24 kHz) come down,
  and tool calls from Gemini are executed here against the mock plant systems.
"""
import asyncio
import json
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from google.genai import types

from . import agent, config, store, tools

log = logging.getLogger("line_awaaz")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


@asynccontextmanager
async def lifespan(_: FastAPI):
    store.init()
    backend = "Vertex AI" if config.USE_VERTEX else "Gemini API key"
    log.info("Line Awaaz ready. Backend: %s. Model: %s", backend, config.LIVE_MODEL)
    problem = config.credentials_problem()
    if problem:
        log.warning(problem)
    yield


app = FastAPI(title="Line Awaaz", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=config.STATIC_DIR), name="static")


@app.get("/")
async def index():
    return FileResponse(config.STATIC_DIR / "index.html")


@app.get("/api/health")
async def health():
    return {"model": config.LIVE_MODEL,
            "backend": "vertex" if config.USE_VERTEX else "api_key",
            "problem": config.credentials_problem()}


@app.get("/api/state")
async def state():
    data = store.snapshot()
    data["summary"] = tools.get_production_summary("yesterday")
    return JSONResponse(data)


@app.post("/api/reset")
async def reset():
    store.init(reset=True)
    tools._last_written.clear()
    return {"status": "reset"}


async def _browser_to_gemini(ws: WebSocket, session) -> None:
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            return
        if message.get("bytes"):
            await session.send_realtime_input(
                audio=types.Blob(data=message["bytes"], mime_type="audio/pcm;rate=16000"))
        elif message.get("text"):
            data = json.loads(message["text"])
            if data.get("type") == "text" and data.get("text", "").strip():
                text = data["text"].strip()
                # Typed fallback for testing without a mic. The 2.5 Live models take typed
                # turns as client content; newer Live models take them as realtime input.
                if "2.5" in config.LIVE_MODEL:
                    await session.send_client_content(
                        turns=types.Content(role="user", parts=[types.Part(text=text)]),
                        turn_complete=True)
                else:
                    await session.send_realtime_input(text=text)


async def _gemini_to_browser(ws: WebSocket, session) -> None:
    while True:
        got_message = False
        async for message in session.receive():
            got_message = True
            content = message.server_content
            if content:
                if content.interrupted:
                    await ws.send_json({"type": "interrupted"})
                if content.input_transcription and content.input_transcription.text:
                    await ws.send_json({"type": "input_transcript",
                                        "text": content.input_transcription.text})
                if content.output_transcription and content.output_transcription.text:
                    await ws.send_json({"type": "output_transcript",
                                        "text": content.output_transcription.text})
                if content.model_turn and content.model_turn.parts:
                    for part in content.model_turn.parts:
                        if part.inline_data and part.inline_data.data:
                            await ws.send_bytes(part.inline_data.data)
                if content.turn_complete:
                    await ws.send_json({"type": "turn_complete"})
            if message.tool_call and message.tool_call.function_calls:
                responses = []
                for call in message.tool_call.function_calls:
                    args = dict(call.args or {})
                    result = await asyncio.to_thread(tools.run, call.name, args)
                    log.info("tool %s %s -> %s", call.name, args, result.get("status"))
                    await ws.send_json({"type": "tool", "name": call.name, "args": args,
                                        "result": result,
                                        "write": call.name in tools.WRITE_TOOLS})
                    responses.append(types.FunctionResponse(
                        id=call.id, name=call.name, response=result))
                await session.send_tool_response(function_responses=responses)
            if message.go_away:
                await ws.send_json({"type": "notice",
                                    "text": "Session is about to expire. Press Stop, then Start."})
        if not got_message:
            return  # Gemini closed the session


@app.websocket("/ws")
async def voice(ws: WebSocket):
    await ws.accept()
    problem = config.credentials_problem()
    if problem:
        await ws.send_json({"type": "error", "text": problem})
        await ws.close()
        return
    try:
        async with agent.connect_live() as session:
            await ws.send_json({"type": "ready", "model": config.LIVE_MODEL})
            up = asyncio.create_task(_browser_to_gemini(ws, session))
            down = asyncio.create_task(_gemini_to_browser(ws, session))
            done, pending = await asyncio.wait({up, down}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                task.result()  # re-raise any error from the finished side
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        log.exception("voice session failed")
        try:
            await ws.send_json({"type": "error", "text": f"{type(exc).__name__}: {exc}"})
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass
