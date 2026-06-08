"""error_summary — ranked aggregation of error/warn events."""
import json
from collections import Counter, defaultdict

from claude_agent_sdk import tool

from ._common import _log_files, _iter_events, _meta, _text


@tool(
    "error_summary",
    "Aggregate all error and warn level events across every log file into "
    "ranked buckets. group_by is one of: message, module, flow, status "
    "(default: message). Returns counts plus example transactionIds per bucket.",
    {"group_by": str},
)
async def error_summary(args):
    group_by = (args.get("group_by") or "message").strip().lower()
    valid = {"message", "module", "flow", "status"}
    if group_by not in valid:
        return _text(f"Invalid group_by '{group_by}'. Choose one of: {sorted(valid)}")

    counts = Counter()
    examples = defaultdict(list)

    for path in _log_files():
        for _, ev in _iter_events(path):
            if ev.get("level") not in ("error", "warn"):
                continue
            if group_by == "module":
                key = ev.get("module", "?")
            elif group_by == "flow":
                key = _meta(ev, "flow") or "?"
            elif group_by == "status":
                err = _meta(ev, "error")
                key = (err.get("code") if isinstance(err, dict) else None) or "?"
            else:  # message
                msg = ev.get("message")
                key = msg if isinstance(msg, str) else json.dumps(msg)[:120]
            counts[key] += 1
            txid = _meta(ev, "transactionId")
            if txid and len(examples[key]) < 3 and txid not in examples[key]:
                examples[key].append(txid)

    if not counts:
        return _text("No error/warn events found.")

    out = [f"Error/warn events grouped by '{group_by}' ({sum(counts.values())} total):", ""]
    for key, n in counts.most_common():
        ex = ", ".join(examples[key]) if examples[key] else "-"
        out.append(f"{n:>5}  {key}")
        out.append(f"        e.g. txn: {ex}")
    return _text("\n".join(out))
