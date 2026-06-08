"""Shared helpers for the logs tools package.

These are intentionally private (underscore-prefixed) but are re-exported from
the package __init__ for use by verify.py and ad-hoc callers.
"""
import glob
import json
import os

import config


def _log_files():
    """Absolute paths of all .log files in the configured log directory."""
    return sorted(glob.glob(os.path.join(config.LOG_DIR, "*.log")))


def _iter_events(path):
    """Yield (line_number, parsed_dict) for each JSON line; skip bad lines."""
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                yield i, json.loads(line)
            except json.JSONDecodeError:
                continue


def _meta(event, key):
    """Read a key from the event's metadata sub-object (or top level)."""
    md = event.get("metadata")
    if isinstance(md, dict) and key in md:
        return md[key]
    return event.get(key)


def _text(payload):
    """Wrap a result in the content shape the SDK expects."""
    return {"content": [{"type": "text", "text": payload}]}


def _fmt_event(line_no, file_base, ev):
    """One-line human-readable rendering of an event for traces/filters."""
    ts = ev.get("timestamp", "?")
    clock = ts[11:23] if len(ts) >= 23 else ts  # HH:MM:SS.mmm
    level = ev.get("level", "?")
    module = ev.get("module", "?")
    msg = ev.get("message")
    if not isinstance(msg, str):
        msg = json.dumps(msg)
    if len(msg) > 200:
        msg = msg[:200] + "..."

    extras = []
    for k in ("flow", "name", "type", "statusCode", "method", "path"):
        v = _meta(ev, k)
        if v not in (None, ""):
            extras.append(f"{k}={v}")
    err = _meta(ev, "error")
    if isinstance(err, dict):
        code = err.get("code") or err.get("status")
        emsg = err.get("message")
        if code is not None:
            extras.append(f"err.code={code}")
        if emsg:
            extras.append(f"err.msg={str(emsg)[:120]}")
    tail = ("  {" + " ".join(extras) + "}") if extras else ""
    return f"{clock} [{level:<5}] {module:<22} | {msg}{tail}  ({file_base}:{line_no})"
