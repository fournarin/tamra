"""Server-sent events framing.

Hand-written rather than a dependency: the format is three lines, and the only
subtlety — a payload containing a newline would end the event early — is
avoided by always sending single-line JSON.
"""

import json
from typing import Any

SSE_HEADERS = {
    "Cache-Control": "no-cache",
    # Stops a reverse proxy buffering the stream into one late response.
    "X-Accel-Buffering": "no",
}


def event(name: str, data: Any) -> str:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"event: {name}\ndata: {payload}\n\n"


__all__ = ["SSE_HEADERS", "event"]
