"""The parts that a panel is made of, and one request for a panel."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

Row = dict[str, Any]

def col(key: str, label: str, kind: str = "text", digits: int = 2) -> dict[str, Any]:
    return {"key": key, "label": label, "kind": kind, "digits": digits}


def table(columns: list[dict[str, Any]], rows: list[Row], *, title: str = "", empty: str = "Nothing to show.", sort: str = "", limit: int = 400) -> dict[str, Any]:
    if sort:
        key, down = sort.lstrip("-"), sort.startswith("-")
        known = [r for r in rows if r.get(key) is not None]
        rows = sorted(known, key=lambda r: r[key], reverse=down) + [r for r in rows if r.get(key) is None]
    keep = {c["key"] for c in columns} | {"go", "url"}
    return {
        "type": "table", "title": title, "columns": columns, "empty": empty, "total": len(rows),
        "rows": [{k: v for k, v in r.items() if k in keep} for r in rows[:limit]],
    }


def cards(items: list[tuple[str, Any, str, str] | None], *, title: str = "") -> dict[str, Any]:
    """Each item: label, value, kind, small note."""
    return {"type": "cards", "title": title, "items": [dict(zip(("label", "value", "kind", "note"), i)) for i in items if i and i[1] is not None]}


def lines(series: list[tuple[str, list[list[float]]]], *, title: str = "", x: str = "time", unit: str = "", digits: int = 2) -> dict[str, Any]:
    return {"type": "lines", "title": title, "x": x, "unit": unit, "digits": digits, "series": [{"label": n, "points": p} for n, p in series if len(p) > 1]}


QUOTE = [col("sym", "Symbol", "go"), col("name", "Name"), col("last", "Last", "price"), col("chg", "Change", "pct")]
SOURCE = col("source", "Source")


@dataclass
class Ask:
    """One request: who asks, what for, and what went wrong on the way."""

    user_id: UUID
    is_owner: bool
    symbol: str | None
    options: dict[str, str]
    watch: list[str]
    now: datetime
    choices: list[dict[str, Any]] = field(default_factory=list)
    inputs: list[dict[str, Any]] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    used: set[str] = field(default_factory=set)
    wrong: list[str] = field(default_factory=list)
    old: bool = False

    def choose(self, key: str, values: dict[str, str], first: str | None = None, label: str = "") -> str:
        first = first or next(iter(values))
        picked = self.options.get(key, first)
        picked = picked if picked in values else first
        self.choices.append({"key": key, "label": label, "selected": picked, "values": [{"value": v, "label": t} for v, t in values.items()]})
        return picked

    def type_in(self, key: str, label: str, first: str, limit: int = 200) -> str:
        text = self.options.get(key, first)[:limit]
        self.inputs.append({"key": key, "label": label, "value": text})
        return text
