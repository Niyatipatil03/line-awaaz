"""Offline tests: tools, business rules and the WebSocket relay (with a fake Gemini session).

Run from the project folder:   python tests/test_all.py
No Google account is needed for these.
"""
import asyncio
import os
import sys
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["LINE_AWAAZ_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ.setdefault("GOOGLE_API_KEY", "test-key")

from google.genai import types  # noqa: E402

from app import agent, knowledge, server, store, tools  # noqa: E402


def test_knowledge():
    assert len(knowledge.DOCS) >= 9
    assert knowledge.work_instruction(2, 7).id == "WI-L2-S07"
    assert knowledge.reaction_rule(2, 7) == {
        "source_doc": "WI-L2-S07", "recheck_vehicles": 5, "hold_after_misses": 3}
    assert knowledge.reaction_rule(9, 99)["source_doc"] == "SOP-QA-01"
    hits = knowledge.search("hinge bolt torque past countermeasure")
    assert {h["doc_id"] for h in hits} >= {"WI-L2-S07", "8D-2025-014"}


def test_tools_and_rules():
    store.init(reset=True)
    tools._last_written.clear()
    wi = tools.run("get_work_instruction", {"line": 2.0, "station": 7.0})  # floats, as Gemini sends
    assert wi["status"] == "ok" and wi["source_doc"] == "WI-L2-S07" and "28 Nm" in wi["text"]
    assert tools.run("get_work_instruction", {"line": 5, "station": 1})["status"] == "not_found"

    # Nothing is written without confirmation.
    guard = tools.run("log_deviation", {"line": 2, "station": 7, "task": "torque marking"})
    assert guard["status"] == "needs_confirmation"
    assert store.count_misses(2, 7, store.today()) == 0

    # Third miss in a day reaches the hold threshold from the work instruction.
    results = [tools.run("log_deviation", {"line": 2, "station": 7, "task": "torque marking",
                                           "shift": "b", "confirmed": True}) for _ in range(3)]
    assert [r["hold_recommended"] for r in results] == [False, False, True]
    assert results[0]["deviation_id"].startswith("DEV-")

    task = tools.run("create_recheck_task", {"line": 2, "station": 7, "confirmed": True})
    assert task["status"] == "saved" and task["vehicles"] == 5
    hold = tools.run("flag_quality_hold", {"line": 2, "station": 7, "confirmed": True})
    assert hold["hold_id"].startswith("HLD-")
    cm = tools.run("create_countermeasure_task", {
        "line": 2, "station": 7, "action": "Check poka-yoke counter", "owner": "Line 2 supervisor",
        "due_date": "2026-12-06", "confirmed": True})
    assert cm["countermeasure_id"].startswith("CM-")

    # Undo removes only the newest record.
    assert tools.run("undo_last_action", {})["status"] == "needs_confirmation"
    undone = tools.run("undo_last_action", {"confirmed": True})
    assert undone == {"status": "undone", "record": cm["countermeasure_id"]}
    assert store.rows("countermeasures") == []

    # Missing details come back as a message, never as a crash.
    assert tools.run("create_countermeasure_task", {"line": 2, "confirmed": True})["status"] == "error"
    assert tools.run("no_such_tool", {})["status"] == "error"


def test_summary_links_defects_to_misses():
    store.init(reset=True)
    summary = tools.run("get_production_summary", {"day": "yesterday"})
    by_line = {entry["line"]: entry for entry in summary["lines"]}
    assert set(by_line) == {1, 2, 3}
    line2 = by_line[2]["findings"][0]
    assert line2["qty"] == 6 and line2["linked_task_misses"] == 3
    assert line2["past_countermeasure_doc"] == "8D-2025-014"
    line3 = by_line[3]["findings"][0]
    assert line3["linked_task_misses"] == 0 and "No task miss" in line3["link"]
    only1 = tools.run("get_production_summary", {"day": "yesterday", "line": 1})
    assert [entry["line"] for entry in only1["lines"]] == [1]


def test_live_config_is_valid():
    cfg = agent.build_config()
    assert cfg.response_modalities == ["AUDIO"]
    names = [d.name for d in cfg.tools[0].function_declarations]
    assert set(names) == set(tools.REGISTRY)
    assert store.yesterday() in cfg.system_instruction


class FakeSession:
    """Plays one scripted turn: transcript, tool call, then audio after the tool response."""

    def __init__(self):
        self.queue: asyncio.Queue = asyncio.Queue()
        self.audio_chunks = 0
        self.tool_responses = []
        self.typed = []

    async def send_realtime_input(self, *, audio=None, text=None, **_):
        if text:
            self.typed.append(text)
        if audio is not None:
            assert audio.mime_type == "audio/pcm;rate=16000"
            self.audio_chunks += 1
            if self.audio_chunks == 1:
                await self._start_turn()

    async def send_client_content(self, *, turns=None, turn_complete=True):
        self.typed.append(turns.parts[0].text)
        await self._start_turn()

    async def _start_turn(self):
        await self.queue.put(types.LiveServerMessage(server_content=types.LiveServerContent(
            input_transcription=types.Transcription(text="Line 2 station 7 pe torque marking miss"))))
        await self.queue.put(types.LiveServerMessage(tool_call=types.LiveServerToolCall(
            function_calls=[types.FunctionCall(id="c1", name="get_work_instruction",
                                               args={"line": 2, "station": 7})])))

    async def send_tool_response(self, *, function_responses):
        self.tool_responses.extend(function_responses)
        await self.queue.put(types.LiveServerMessage(server_content=types.LiveServerContent(
            model_turn=types.Content(role="model", parts=[types.Part(
                inline_data=types.Blob(data=b"\x01\x02" * 240, mime_type="audio/pcm;rate=24000"))]),
            output_transcription=types.Transcription(text="WI-L2-S07 ke hisaab se..."))))
        await self.queue.put(types.LiveServerMessage(
            server_content=types.LiveServerContent(turn_complete=True)))

    async def receive(self):
        while True:
            message = await self.queue.get()
            yield message
            if message.server_content and message.server_content.turn_complete:
                return


def _run_relay(send_first):
    from fastapi.testclient import TestClient

    fake = FakeSession()

    @asynccontextmanager
    async def fake_connect():
        yield fake

    original = agent.connect_live
    agent.connect_live = fake_connect
    try:
        with TestClient(server.app) as client:
            assert client.get("/").status_code == 200
            assert client.get("/static/app.js").status_code == 200
            state = client.get("/api/state").json()
            assert len(state["summary"]["lines"]) == 3
            with client.websocket_connect("/ws") as ws:
                assert ws.receive_json()["type"] == "ready"
                send_first(ws)
                assert ws.receive_json()["type"] == "input_transcript"
                tool = ws.receive_json()
                assert tool["type"] == "tool" and tool["name"] == "get_work_instruction"
                assert tool["result"]["source_doc"] == "WI-L2-S07" and tool["write"] is False
                seen = []
                while "turn_complete" not in seen:
                    message = ws.receive()
                    if message.get("bytes"):
                        seen.append("audio")
                    else:
                        import json
                        seen.append(json.loads(message["text"])["type"])
                assert "audio" in seen and "output_transcript" in seen
    finally:
        agent.connect_live = original
    assert fake.tool_responses[0].id == "c1"
    assert fake.tool_responses[0].response["status"] == "ok"
    return fake


def test_relay_with_audio():
    fake = _run_relay(lambda ws: ws.send_bytes(b"\x00\x00" * 800))
    assert fake.audio_chunks >= 1


def test_relay_with_typed_text():
    fake = _run_relay(lambda ws: ws.send_json({"type": "text", "text": "Line 2 station 7"}))
    assert fake.typed == ["Line 2 station 7"]


if __name__ == "__main__":
    failed = 0
    for name, func in list(globals().items()):
        if name.startswith("test_") and callable(func):
            try:
                func()
                print("PASS", name)
            except Exception as exc:  # show every failure, then exit non-zero
                failed += 1
                import traceback
                traceback.print_exc()
                print("FAIL", name, exc)
    sys.exit(1 if failed else 0)
