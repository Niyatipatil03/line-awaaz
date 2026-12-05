"""The actions Line Awaaz can take. Business rules live here, not in the prompt:

- every write needs confirmed=true, which the agent may only send after it has read the
  action back and the speaker has said yes;
- recheck counts and quality-hold thresholds come from the work instruction for the station.
"""
from google.genai import types

from . import knowledge, store

_last_written: list[str] = []  # record codes written in this run, newest last


def _need_confirmation(summary: str) -> dict:
    return {"status": "needs_confirmation",
            "instruction": "Nothing was saved. Read this back to the speaker in their "
                           "language and call the tool again with confirmed=true only "
                           "after they say yes.",
            "read_back": summary}


# ---------- read tools ----------

def get_work_instruction(line: int, station: int) -> dict:
    doc = knowledge.work_instruction(line, station)
    rule = knowledge.reaction_rule(line, station)
    if not doc:
        return {"status": "not_found",
                "message": f"No work instruction for Line {line}, Station {station}. "
                           "Ask the speaker to repeat the line and station. Do not guess.",
                "fallback_rule": rule}
    return {"status": "ok", "source_doc": doc.id, "title": doc.title, "text": doc.body,
            "recheck_vehicles": rule["recheck_vehicles"],
            "hold_after_misses": rule["hold_after_misses"],
            "misses_today_at_station": store.count_misses(line, station, store.today())}


def search_knowledge(query: str, line: int | None = None, station: int | None = None) -> dict:
    hits = knowledge.search(query, line, station)
    if not hits:
        return {"status": "not_found",
                "message": "Nothing in the plant documents matches. Say so; do not invent."}
    return {"status": "ok", "results": hits}


def get_production_summary(day: str = "yesterday", line: int | None = None) -> dict:
    the_day = store.today() if day == "today" else store.yesterday()
    where, params = "day=?", [the_day]
    if line is not None:
        where += " AND line=?"
        params.append(line)
    defects = store.rows("defects", where, tuple(params))
    misses = store.rows("deviations", where, tuple(params))
    lines = sorted({d["line"] for d in defects} | {m["line"] for m in misses})
    per_line = []
    for ln in lines:
        line_defects = [d for d in defects if d["line"] == ln]
        line_misses = [m for m in misses if m["line"] == ln]
        findings = []
        for d in line_defects:
            linked = [m for m in line_misses if m["station"] == d["station"]]
            past = knowledge.countermeasure_for(ln, d["station"])
            findings.append({
                "defect": d["defect"], "qty": d["qty"], "found_at": d["found_at"],
                "station": d["station"],
                "linked_task_misses": len(linked),
                "linked_task": linked[0]["task"] if linked else None,
                "linked_shift": linked[0]["shift"] if linked else None,
                "link": ("Defect matches logged task misses at the same station"
                         if linked else "No task miss was logged at this station"),
                "past_countermeasure_doc": past.id if past else None,
                "past_countermeasure": past.body if past else None,
            })
        per_line.append({"line": ln,
                         "total_defects": sum(d["qty"] for d in line_defects),
                         "total_task_misses": len(line_misses),
                         "findings": findings})
    return {"status": "ok", "day": the_day, "lines": per_line,
            "open_recheck_tasks": len(store.rows("recheck_tasks", "status='Open'")),
            "open_countermeasures": len(store.rows("countermeasures", "status='Open'")),
            "active_holds": len(store.rows("holds", "status='On hold'"))}


def get_open_items(line: int | None = None) -> dict:
    def pick(table: str, status: str) -> list[dict]:
        where, params = "status=?", [status]
        if line is not None:
            where += " AND line=?"
            params.append(line)
        return store.rows(table, where, tuple(params))

    return {"status": "ok",
            "recheck_tasks": pick("recheck_tasks", "Open"),
            "countermeasures": pick("countermeasures", "Open"),
            "holds": pick("holds", "On hold")}


# ---------- write tools ----------

def log_deviation(line: int, station: int, task: str, description: str = "",
                  shift: str = "", confirmed: bool = False) -> dict:
    rule = knowledge.reaction_rule(line, station)
    if not confirmed:
        return _need_confirmation(
            f"Log deviation: Line {line}, Station {station}, {task}. "
            f"Reaction plan from {rule['source_doc']}: recheck last "
            f"{rule['recheck_vehicles']} vehicles.")
    record = store.insert("deviations", line=line, station=station, task=task,
                          description=description, shift=shift.upper()[:1],
                          source_doc=rule["source_doc"])
    _last_written.append(record)
    misses = store.count_misses(line, station, store.today())
    hold = misses >= rule["hold_after_misses"]
    return {"status": "saved", "deviation_id": record, "source_doc": rule["source_doc"],
            "recheck_vehicles_required": rule["recheck_vehicles"],
            "misses_today_at_station": misses,
            "hold_recommended": hold,
            "next_step": ("This station has reached the hold threshold. Tell the speaker and "
                          "ask whether to flag a quality hold." if hold else
                          "Create the recheck task if not already done.")}


def create_recheck_task(line: int, station: int, vehicles: int | None = None,
                        reason: str = "", confirmed: bool = False) -> dict:
    rule = knowledge.reaction_rule(line, station)
    count = vehicles or rule["recheck_vehicles"]
    if not confirmed:
        return _need_confirmation(
            f"Create recheck task: Line {line}, Station {station}, last {count} vehicles.")
    record = store.insert("recheck_tasks", line=line, station=station, vehicles=count,
                          reason=reason or f"Task miss, per {rule['source_doc']}")
    _last_written.append(record)
    return {"status": "saved", "recheck_task_id": record, "vehicles": count,
            "source_doc": rule["source_doc"]}


def flag_quality_hold(line: int, station: int, reason: str = "",
                      confirmed: bool = False) -> dict:
    if not confirmed:
        return _need_confirmation(
            f"Flag quality hold on the lot from Line {line}, Station {station}. "
            "Only the quality engineer can release it (SOP-QA-05).")
    record = store.insert("holds", line=line, station=station,
                          reason=reason or "Repeat task miss in one shift")
    _last_written.append(record)
    return {"status": "saved", "hold_id": record, "source_doc": "SOP-QA-05"}


def create_countermeasure_task(line: int, action: str, owner: str, due_date: str,
                               station: int | None = None, confirmed: bool = False) -> dict:
    if not confirmed:
        where = f"Line {line}" + (f", Station {station}" if station else "")
        return _need_confirmation(
            f"Create countermeasure task for {where}: {action}. Owner: {owner}. Due: {due_date}.")
    record = store.insert("countermeasures", line=line, station=station, action=action,
                          owner=owner, due_date=due_date)
    _last_written.append(record)
    return {"status": "saved", "countermeasure_id": record, "owner": owner,
            "due_date": due_date}


def undo_last_action(confirmed: bool = False) -> dict:
    if not _last_written:
        return {"status": "nothing_to_undo"}
    record = _last_written[-1]
    if not confirmed:
        return _need_confirmation(f"Cancel the last saved record, {record}.")
    _last_written.pop()
    ok = store.delete_by_code(record)
    return {"status": "undone" if ok else "not_found", "record": record}


REGISTRY = {f.__name__: f for f in (
    get_work_instruction, search_knowledge, get_production_summary, get_open_items,
    log_deviation, create_recheck_task, flag_quality_hold, create_countermeasure_task,
    undo_last_action)}
WRITE_TOOLS = {"log_deviation", "create_recheck_task", "flag_quality_hold",
               "create_countermeasure_task", "undo_last_action"}


def run(name: str, args: dict) -> dict:
    """Execute a tool call from the model. Never raises."""
    func = REGISTRY.get(name)
    if not func:
        return {"status": "error", "message": f"Unknown tool {name}"}
    try:
        clean = {}
        for key, value in (args or {}).items():
            if key in ("line", "station", "vehicles") and value is not None:
                value = int(float(value))
            clean[key] = value
        result = func(**clean)
    except TypeError as exc:
        result = {"status": "error",
                  "message": f"Missing or wrong details: {exc}. Ask the speaker for them."}
    except Exception as exc:  # keep the voice session alive whatever happens
        result = {"status": "error", "message": str(exc)}
    store.log_action(name, args or {}, result)
    return result


# ---------- declarations sent to Gemini ----------

def _schema(props: dict, required: list[str]) -> types.Schema:
    return types.Schema(type="OBJECT", properties=props, required=required)


_INT = lambda d: types.Schema(type="INTEGER", description=d)  # noqa: E731
_STR = lambda d: types.Schema(type="STRING", description=d)  # noqa: E731
_CONFIRM = types.Schema(
    type="BOOLEAN",
    description="Set true ONLY after you read the action back and the speaker said yes.")
_LINE = _INT("Production line number, for example 2")
_STATION = _INT("Station number on that line, for example 7")

DECLARATIONS = [
    types.FunctionDeclaration(
        name="get_work_instruction",
        description="Get the work instruction and reaction plan for a station. Call this "
                    "first whenever a supervisor reports a missed or improperly done task.",
        parameters=_schema({"line": _LINE, "station": _STATION}, ["line", "station"])),
    types.FunctionDeclaration(
        name="search_knowledge",
        description="Search SOPs, work instructions and past 8D countermeasure reports. "
                    "Write the query as English keywords even if the speaker used Hindi "
                    "or Marathi.",
        parameters=_schema({"query": _STR("English keywords"), "line": _LINE,
                            "station": _STATION}, ["query"])),
    types.FunctionDeclaration(
        name="get_production_summary",
        description="Defects, logged task misses, the link between them and past "
                    "countermeasures, per line. Use for questions about yesterday's or "
                    "today's production, for one line or all lines.",
        parameters=_schema({"day": _STR("'yesterday' or 'today'"),
                            "line": _INT("Line number. Omit for all lines.")}, [])),
    types.FunctionDeclaration(
        name="get_open_items",
        description="Open recheck tasks, open countermeasure tasks and active quality holds.",
        parameters=_schema({"line": _INT("Line number. Omit for all lines.")}, [])),
    types.FunctionDeclaration(
        name="log_deviation",
        description="Record that part of an operator's task was missed or not done properly.",
        parameters=_schema({"line": _LINE, "station": _STATION,
                            "task": _STR("The task or step, in English"),
                            "description": _STR("What was missed or done wrongly, in English"),
                            "shift": _STR("Shift letter A, B or C if the speaker said it"),
                            "confirmed": _CONFIRM}, ["line", "station", "task"])),
    types.FunctionDeclaration(
        name="create_recheck_task",
        description="Create a task to recheck the vehicles that already passed the station. "
                    "Leave vehicles empty to use the count from the reaction plan.",
        parameters=_schema({"line": _LINE, "station": _STATION,
                            "vehicles": _INT("How many vehicles to recheck"),
                            "reason": _STR("Short reason in English"),
                            "confirmed": _CONFIRM}, ["line", "station"])),
    types.FunctionDeclaration(
        name="flag_quality_hold",
        description="Put the lot from a station on quality hold.",
        parameters=_schema({"line": _LINE, "station": _STATION,
                            "reason": _STR("Short reason in English"),
                            "confirmed": _CONFIRM}, ["line", "station"])),
    types.FunctionDeclaration(
        name="create_countermeasure_task",
        description="Create a countermeasure task decided in the production meeting.",
        parameters=_schema({"line": _LINE, "station": _STATION,
                            "action": _STR("The countermeasure, in English"),
                            "owner": _STR("Who must do it, for example 'Line 2 supervisor'"),
                            "due_date": _STR("Due date as YYYY-MM-DD"),
                            "confirmed": _CONFIRM}, ["line", "action", "owner", "due_date"])),
    types.FunctionDeclaration(
        name="undo_last_action",
        description="Cancel the most recent record saved in this session.",
        parameters=_schema({"confirmed": _CONFIRM}, [])),
]
