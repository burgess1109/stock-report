"""建議紀錄：render 成功時以 JSON Lines 附加到 records/advice.jsonl。規則見 openspec/specs/advice-tracking/spec.md。"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from stock_report.ai.analysis import Parsed
from stock_report.config import TAIPEI

RECORDS_PATH = Path("records/advice.jsonl")


def build_records(parsed: Parsed, doc: dict, report: Path, rendered_at: datetime) -> list[dict]:
    """短期與長期各一筆；長期為「資料不足，無法評估」時沒有長期紀錄（parsed.advice 不含它）。"""
    facts = doc["facts"]
    base_close = facts.get("price.close", {}).get("value")
    out = []
    for adv in parsed.advice:
        out.append(
            {
                "id": uuid.uuid4().hex,
                "code": doc["code"],
                "base_date": doc["base_date"],
                "horizon": adv.horizon,
                "direction": adv.direction,
                "base_close": base_close,
                "invalidations": [{"op": op, "key": key, "value": facts[key]["value"]} for op, key in adv.invalidations],
                "period": {"count": adv.period[0], "unit": adv.period[1]},
                "key_levels": [{"key": k, "value": facts[k]["value"]} for k in adv.key_levels if k in facts],
                "model": parsed.meta.get("model"),
                "generated_at": parsed.meta.get("generated_at"),
                "rendered_at": rendered_at.isoformat(),
                "report": str(report),
                "schema_version": doc.get("schema_version"),
            }
        )
    return out


def append(records: list[dict], path: Path = RECORDS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def load(path: Path = RECORDS_PATH) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def now() -> datetime:
    return datetime.now(TAIPEI)
