"""Structured JSON event logging and optional JSONL trace persistence."""

import json
import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("workbench.eval")


def emit_event(event: str, **fields: Any) -> dict[str, Any]:
    """Emit a structured JSON log event and optionally append it to TRACE_LOG_PATH."""
    record: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": event,
        **fields,
    }
    line = json.dumps(record, sort_keys=True, default=str)
    logger.info(line)

    trace_path = os.getenv("TRACE_LOG_PATH")
    if trace_path:
        target = Path(trace_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    return record
