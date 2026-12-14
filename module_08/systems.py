"""Separate stdio process. No model credentials required."""
import json
from pathlib import Path
from uuid import uuid4
from datetime import datetime, timezone
from mcp.server.mcpserver import MCPServer

ROOT = Path(__file__).resolve().parent
app = MCPServer("Shift")


def load(name):
    return json.loads((ROOT / "data" / (name + ".json")).read_text("utf8"))


@app.tool()
def status(code: str) -> dict:
    """Look up exact registry ID and current accounting status."""
    item = next((x for x in load("equipment_registry")["equipment"]
                 if x["id"].casefold() == code.casefold()), None)
    if not item:
        return {"error": "Код не найден в реестре"}
    source = load("equipment_status")
    for row in source["equipment"]:
        if row["id"] == item["id"]:
            return {**item, **row, "as_of": source["updated_at"]}
    return {"error": "Нет оперативного статуса"}


@app.tool()
def ticket(code: str, reason: str, approved: bool = False) -> dict:
    """Write a local inspection request only on explicit host approval."""
    if not approved or "error" in status(code) or not reason.strip():
        return {"error": "Отказ в записи"}
    record = dict(id=uuid4().hex, equipment=code, reason=reason,
                  created=datetime.now(timezone.utc).isoformat(), state="open")
    ledger = ROOT / "outbox" / "ledger"
    ledger.mkdir(parents=True, exist_ok=True)
    with (ledger / (record["id"] + ".json")).open("x", encoding="utf8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    return record


if __name__ == "__main__":
    app.run()
