"""Plant knowledge: work instructions, SOPs and past countermeasure (8D) reports.

Documents are markdown files in data/knowledge with a small header. They are written
in English; the agent answers in the speaker's language.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import config

_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "of", "and", "or", "to", "is", "in", "on", "at", "for", "with",
         "what", "how", "if", "be", "it", "that", "this", "was", "are", "by"}


@dataclass
class Doc:
    id: str
    title: str
    type: str
    body: str
    line: int | None = None
    station: int | None = None
    meta: dict = field(default_factory=dict)

    def brief(self) -> dict:
        return {"doc_id": self.id, "title": self.title, "type": self.type,
                "line": self.line, "station": self.station}


def _parse(path: Path) -> Doc:
    text = path.read_text(encoding="utf-8")
    meta: dict = {}
    body = text
    if text.startswith("---"):
        _, header, body = text.split("---", 2)
        for raw in header.strip().splitlines():
            if ":" in raw:
                key, value = raw.split(":", 1)
                meta[key.strip()] = value.strip()

    def as_int(key: str) -> int | None:
        return int(meta[key]) if meta.get(key, "").isdigit() else None

    return Doc(id=meta.get("id", path.stem), title=meta.get("title", path.stem),
               type=meta.get("type", "document"), body=body.strip(),
               line=as_int("line"), station=as_int("station"), meta=meta)


def load_all() -> list[Doc]:
    return [_parse(p) for p in sorted(config.KNOWLEDGE_DIR.glob("*.md"))]


DOCS: list[Doc] = load_all()


def get(doc_id: str) -> Doc | None:
    for doc in DOCS:
        if doc.id.lower() == doc_id.lower():
            return doc
    return None


def work_instruction(line: int, station: int) -> Doc | None:
    for doc in DOCS:
        if doc.type == "work_instruction" and doc.line == line and doc.station == station:
            return doc
    return None


def countermeasure_for(line: int, station: int) -> Doc | None:
    for doc in DOCS:
        if doc.type == "countermeasure" and doc.line == line and doc.station == station:
            return doc
    return None


def reaction_rule(line: int, station: int) -> dict:
    """Recheck count and hold threshold for a station. Falls back to SOP-QA-01."""
    doc = work_instruction(line, station)
    if doc:
        return {"source_doc": doc.id,
                "recheck_vehicles": int(doc.meta.get("recheck_vehicles", 5)),
                "hold_after_misses": int(doc.meta.get("hold_after_misses", 3))}
    return {"source_doc": "SOP-QA-01", "recheck_vehicles": 5, "hold_after_misses": 3}


def _tokens(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1]


def search(query: str, line: int | None = None, station: int | None = None,
           limit: int = 3) -> list[dict]:
    """Keyword search over all documents. Query should be English keywords."""
    q = set(_tokens(query))
    scored = []
    for doc in DOCS:
        title_words = set(_tokens(doc.title + " " + doc.meta.get("task", "") + " "
                                  + doc.meta.get("defect", "")))
        body_words = _tokens(doc.body)
        score = 3 * len(q & title_words) + sum(1 for w in body_words if w in q) * 0.5
        if line is not None and doc.line == line:
            score += 2
        if station is not None and doc.station == station:
            score += 3
        if score > 0:
            scored.append((score, doc))
    scored.sort(key=lambda pair: -pair[0])
    return [{**doc.brief(), "text": doc.body} for _, doc in scored[:limit]]
