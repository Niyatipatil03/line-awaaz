"""Mock plant systems in one SQLite file: deviations, recheck tasks, quality holds,
countermeasure tasks and the final-inspection defect report.

This stands in for the plant's quality and maintenance systems. The sample rows are
invented for the demo and are re-dated to "yesterday" every time the server starts.
"""
import json
import sqlite3
import threading
from datetime import date, datetime, timedelta

from . import config

_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS deviations (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, day TEXT, line INTEGER, station INTEGER,
  task TEXT, description TEXT, shift TEXT, source_doc TEXT, sample INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS recheck_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, day TEXT, line INTEGER, station INTEGER,
  vehicles INTEGER, reason TEXT, status TEXT DEFAULT 'Open', sample INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS holds (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, day TEXT, line INTEGER, station INTEGER,
  reason TEXT, status TEXT DEFAULT 'On hold', sample INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS countermeasures (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, day TEXT, line INTEGER, station INTEGER,
  action TEXT, owner TEXT, due_date TEXT, status TEXT DEFAULT 'Open', sample INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS defects (
  id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT, line INTEGER, station INTEGER,
  defect TEXT, qty INTEGER, found_at TEXT, sample INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS action_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, tool TEXT, args TEXT, result TEXT);
"""

PREFIX = {"deviations": "DEV", "recheck_tasks": "RCK", "holds": "HLD",
          "countermeasures": "CM", "defects": "DEF"}
WRITE_TABLES = ("deviations", "recheck_tasks", "holds", "countermeasures")

# (line, station, task, description, shift)
SAMPLE_DEVIATIONS = [
    (2, 7, "hinge bolt torque marking", "Paint mark missing on rear door hinge bolts", "B"),
    (2, 7, "hinge bolt torque marking", "Torque marking skipped on front left door", "B"),
    (2, 7, "hinge bolt torque marking", "Marking missed, green lamp not confirmed", "B"),
    (1, 4, "wiring harness clip fitment", "Two sill clips not pushed to click", "A"),
    (1, 4, "wiring harness clip fitment", "Pull test not done on harness clips", "A"),
]
# (line, station, defect, qty, found_at)
SAMPLE_DEFECTS = [
    (2, 7, "under-torqued hinge bolt", 6, "final inspection"),
    (1, 4, "loose harness clip", 3, "rattle test"),
    (3, 12, "sealant gap, water leak", 2, "shower test"),
]


def _conn() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def today() -> str:
    return date.today().isoformat()


def yesterday() -> str:
    return (date.today() - timedelta(days=1)).isoformat()


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def code(table: str, row_id: int) -> str:
    return f"{PREFIX[table]}-{1000 + row_id}"


def init(reset: bool = False) -> None:
    """Create tables, seed sample data once, and keep sample rows dated yesterday."""
    with _lock, _conn() as conn:
        if reset:
            for table in (*WRITE_TABLES, "defects", "action_log"):
                conn.execute(f"DROP TABLE IF EXISTS {table}")
        conn.executescript(SCHEMA)
        yday = yesterday()
        if conn.execute("SELECT COUNT(*) FROM defects").fetchone()[0] == 0:
            for line, station, task, desc, shift in SAMPLE_DEVIATIONS:
                conn.execute(
                    "INSERT INTO deviations (ts, day, line, station, task, description, shift,"
                    " source_doc, sample) VALUES (?,?,?,?,?,?,?,?,1)",
                    (f"{yday}T15:00:00", yday, line, station, task, desc, shift,
                     f"WI-L{line}-S{station:02d}"))
            for line, station, defect, qty, found_at in SAMPLE_DEFECTS:
                conn.execute(
                    "INSERT INTO defects (day, line, station, defect, qty, found_at, sample)"
                    " VALUES (?,?,?,?,?,?,1)", (yday, line, station, defect, qty, found_at))
        conn.execute("UPDATE defects SET day=? WHERE sample=1", (yday,))
        conn.execute("UPDATE deviations SET day=?, ts=? WHERE sample=1",
                     (yday, f"{yday}T15:00:00"))


def insert(table: str, **fields) -> str:
    assert table in WRITE_TABLES
    fields = {"ts": _now(), "day": today(), **fields}
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    with _lock, _conn() as conn:
        cur = conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})",
                           tuple(fields.values()))
        return code(table, cur.lastrowid)


def rows(table: str, where: str = "", params: tuple = ()) -> list[dict]:
    with _lock, _conn() as conn:
        sql = f"SELECT * FROM {table} {('WHERE ' + where) if where else ''} ORDER BY id DESC"
        out = []
        for row in conn.execute(sql, params):
            item = dict(row)
            if table in PREFIX:
                item["code"] = code(table, item["id"])
            out.append(item)
        return out


def count_misses(line: int, station: int, day: str) -> int:
    with _lock, _conn() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM deviations WHERE line=? AND station=? AND day=?",
            (line, station, day)).fetchone()[0]


def log_action(tool: str, args: dict, result: dict) -> None:
    with _lock, _conn() as conn:
        conn.execute("INSERT INTO action_log (ts, tool, args, result) VALUES (?,?,?,?)",
                     (_now(), tool, json.dumps(args, ensure_ascii=False),
                      json.dumps(result, ensure_ascii=False)))


def delete_by_code(record_code: str) -> bool:
    prefix, _, number = record_code.partition("-")
    table = next((t for t, p in PREFIX.items() if p == prefix and t in WRITE_TABLES), None)
    if not table or not number.isdigit():
        return False
    with _lock, _conn() as conn:
        cur = conn.execute(f"DELETE FROM {table} WHERE id=? AND sample=0",
                           (int(number) - 1000,))
        return cur.rowcount > 0


def snapshot() -> dict:
    """Everything the dashboard shows."""
    data = {table: rows(table) for table in (*WRITE_TABLES, "defects")}
    log = rows("action_log")[:40]
    for entry in log:
        entry["args"] = json.loads(entry["args"])
        entry["result"] = json.loads(entry["result"])
    data["action_log"] = log
    data["today"] = today()
    data["yesterday"] = yesterday()
    return data
