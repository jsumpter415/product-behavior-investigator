"""Deterministically join browser, edge, API, and provider JSON/JSONL records by request or trace ID.

Never invents correlations: records without a matching join key are explicitly separated into
`unmatched` so the investigator keeps attribution honest and provisional.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

JOIN_KEYS = (
    "request_id",
    "requestId",
    "x_request_id",
    "x-request-id",
    "X-Request-ID",
    "trace_id",
    "traceId",
    "correlation_id",
    "correlationId",
)

REVISION_KEYS = ("revision", "deployed_revision", "build", "version", "release", "commit")
TIME_KEYS = ("timestamp", "ts", "at", "time", "created_at", "startedDateTime")


def _extract_first(record: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        val = record.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    headers = record.get("headers")
    if isinstance(headers, dict):
        lower_map = {str(k).lower(): v for k, v in headers.items()}
        for key in keys:
            val = lower_map.get(key.lower())
            if val is not None and str(val).strip():
                return str(val).strip()
    elif isinstance(headers, list):
        for item in headers:
            if isinstance(item, dict):
                name = str(item.get("name", "")).lower()
                if any(name == k.lower() for k in keys):
                    val = item.get("value")
                    if val is not None and str(val).strip():
                        return str(val).strip()
    return None


def _load_records(path: Path) -> list[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    # Support HAR files, JSON arrays, single JSON objects, and JSONL
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("log", {}).get("entries"), list):
            out = []
            for idx, entry in enumerate(parsed["log"]["entries"], 1):
                req = entry.get("request", {})
                resp = entry.get("response", {})
                combined_headers = (req.get("headers") or []) + (resp.get("headers") or [])
                out.append(
                    {
                        "_source": path.name,
                        "_line": idx,
                        "layer": "browser_har",
                        "method": req.get("method"),
                        "url": req.get("url"),
                        "status": resp.get("status"),
                        "time_ms": entry.get("time"),
                        "timestamp": entry.get("startedDateTime"),
                        "headers": combined_headers,
                    }
                )
            return out
        if isinstance(parsed, list):
            return [
                {"_source": path.name, "_line": idx, **row}
                for idx, row in enumerate(parsed, 1)
                if isinstance(row, dict)
            ]
        if isinstance(parsed, dict):
            return [{"_source": path.name, "_line": 1, **parsed}]
    except json.JSONDecodeError:
        pass

    records = []
    for idx, line in enumerate(raw.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                records.append({"_source": path.name, "_line": idx, **obj})
        except json.JSONDecodeError:
            records.append({"_source": path.name, "_line": idx, "_unparsed": stripped[:200]})
    return records


def correlate(paths: list[Path], target_id: str | None = None) -> dict[str, Any]:
    by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
    unmatched: list[dict[str, Any]] = []

    for path in paths:
        for rec in _load_records(path):
            join_id = _extract_first(rec, JOIN_KEYS)
            summary = {
                "source": f"{rec.get('_source')}:{rec.get('_line')}",
                "layer": rec.get("layer") or rec.get("service") or Path(str(rec.get("_source"))).stem,
                "timestamp": _extract_first(rec, TIME_KEYS),
                "revision": _extract_first(rec, REVISION_KEYS),
                "status": rec.get("status") or rec.get("status_code") or rec.get("http_status"),
                "event": rec.get("event") or rec.get("error") or rec.get("message") or rec.get("url"),
            }
            if join_id:
                by_id[join_id].append(summary)
            else:
                unmatched.append(summary)

    joined: dict[str, Any] = {}
    for join_id, events in sorted(by_id.items()):
        if target_id and join_id != target_id:
            continue
        events_sorted = sorted(events, key=lambda e: str(e.get("timestamp") or ""))
        revisions = sorted({e["revision"] for e in events_sorted if e.get("revision")})
        layers = sorted({str(e["layer"]) for e in events_sorted})
        joined[join_id] = {
            "layers": layers,
            "revisions": revisions,
            "cross_layer_correlated": len(layers) >= 2,
            "events": events_sorted,
        }

    return {
        "files_inspected": [str(p) for p in paths],
        "joined_attempts": joined,
        "unmatched_count": len(unmatched),
        "unmatched_sample": unmatched[:10],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, help="HAR, JSON, or JSONL trace files.")
    parser.add_argument("--id", dest="target_id", default=None, help="Filter to one request/trace ID.")
    args = parser.parse_args()
    print(json.dumps(correlate(args.files, target_id=args.target_id), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
