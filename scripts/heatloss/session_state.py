import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path


INTERACTION_MODES = ("auto", "live", "file")


class IntegrationError(ValueError):
    pass


def select_interaction_mode(requested, live_available, reason=""):
    if requested not in INTERACTION_MODES:
        raise IntegrationError("Неизвестный interaction.mode: {}".format(requested))
    if requested == "live" and not live_available:
        raise IntegrationError("Запрошен live-режим, но MCP недоступен: {}".format(reason or "причина не указана"))
    actual = "live" if live_available and requested != "file" else "file"
    return {
        "requested": requested,
        "actual": actual,
        "reason": reason,
        "visual_control": actual == "live",
    }


def atomic_write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(".{}.{}.tmp".format(path.name, uuid.uuid4().hex))
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


def append_change_journal(path, event):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    required = {"action", "status", "request_id"}
    missing = sorted(required - set(event))
    if missing:
        raise IntegrationError("В событии журнала отсутствуют поля: {}".format(", ".join(missing)))
    record = dict(event)
    record["timestamp"] = datetime.now(timezone.utc).isoformat()
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
        handle.flush()
        os.fsync(handle.fileno())
    return path
