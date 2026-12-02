"""Deterministically join browser, edge, API, and provider JSON/JSONL/HAR records by typed ID.

Preserves identifier types (request_id, trace_id/W3C traceparent, correlation_id), keeps
parser-assigned source locators immutable, separates HAR request vs. response headers,
tracks per-layer serving revisions, and never invents correlations across incompatible IDs.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REQUEST_ID_KEYS = ("request_id", "requestId", "x_request_id", "x-request-id", "X-Request-ID")
TRACE_ID_KEYS = ("trace_id", "traceId")
CORRELATION_ID_KEYS = ("correlation_id", "correlationId", "x_correlation_id", "x-correlation-id")
TRACEPARENT_KEYS = ("traceparent",)
SPAN_ID_KEYS = ("span_id", "spanId")
PARENT_SPAN_ID_KEYS = ("parent_span_id", "parentSpanId", "parent_id", "parentId")
ATTEMPT_ID_KEYS = ("attempt_id", "attemptId", "retry_attempt", "attempt")

REVISION_KEYS = ("revision", "deployed_revision", "build", "version", "release", "commit")
TIME_KEYS = ("timestamp", "ts", "at", "time", "created_at", "startedDateTime")

_TRACEPARENT_RE = re.compile(
    r"^\s*([0-9a-fA-F]{2})-([0-9a-fA-F]{32})-([0-9a-fA-F]{16})-([0-9a-fA-F]{2})\s*$"
)
_NUMERIC_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)$")


def _parse_traceparent(raw: str) -> dict[str, str] | None:
    match = _TRACEPARENT_RE.match(raw)
    if not match:
        return None
    version, trace_id, parent_id, flags = (part.lower() for part in match.groups())
    if version == "ff" or trace_id == "0" * 32 or parent_id == "0" * 16:
        return None
    return {
        "version": version,
        "trace_id": trace_id,
        "span_id": parent_id,
        "flags": flags,
        "raw": f"{version}-{trace_id}-{parent_id}-{flags}",
    }


def _extract_from_headers(headers: Any, keys: tuple[str, ...]) -> str | None:
    lower_keys = {k.lower() for k in keys}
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
                if name in lower_keys:
                    val = item.get("value")
                    if val is not None and str(val).strip():
                        return str(val).strip()
    return None


def _extract_first(record: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        val = record.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    for header_field in ("headers", "request_headers", "response_headers"):
        val = _extract_from_headers(record.get(header_field), keys)
        if val is not None:
            return val
    return None


def _extract_typed_identifiers(record: dict[str, Any]) -> tuple[dict[str, str], list[dict[str, str]]]:
    """Extract typed identifiers and flag HAR request/response header conflicts."""
    ids: dict[str, str] = {}
    conflicts: list[dict[str, str]] = []

    req_headers = record.get("request_headers")
    resp_headers = record.get("response_headers")

    def _resolve_family(family: str, keys: tuple[str, ...]) -> str | None:
        direct = None
        for key in keys:
            val = record.get(key)
            if val is not None and str(val).strip():
                direct = str(val).strip()
                break
        if direct is not None:
            return direct
        if req_headers is not None or resp_headers is not None:
            req_val = _extract_from_headers(req_headers, keys)
            resp_val = _extract_from_headers(resp_headers, keys)
            if req_val and resp_val and req_val != resp_val:
                conflicts.append({"type": family, "request": req_val, "response": resp_val})
                return req_val
            return req_val or resp_val
        return _extract_from_headers(record.get("headers"), keys)

    req_id = _resolve_family("request_id", REQUEST_ID_KEYS)
    if req_id:
        ids["request_id"] = req_id

    trace_id = _resolve_family("trace_id", TRACE_ID_KEYS)
    if trace_id:
        ids["trace_id"] = trace_id

    corr_id = _resolve_family("correlation_id", CORRELATION_ID_KEYS)
    if corr_id:
        ids["correlation_id"] = corr_id

    raw_tp = _resolve_family("traceparent", TRACEPARENT_KEYS)
    if raw_tp:
        parsed_tp = _parse_traceparent(raw_tp)
        if parsed_tp:
            ids["traceparent"] = parsed_tp["raw"]
            if "trace_id" not in ids:
                ids["trace_id"] = parsed_tp["trace_id"]
            elif ids["trace_id"].lower() != parsed_tp["trace_id"]:
                conflicts.append(
                    {"type": "trace_id", "field": ids["trace_id"], "traceparent": parsed_tp["trace_id"]}
                )
            ids.setdefault("traceparent_span_id", parsed_tp["span_id"])

    span_id = _resolve_family("span_id", SPAN_ID_KEYS)
    if span_id:
        ids["span_id"] = span_id
    elif "traceparent_span_id" in ids:
        ids["span_id"] = ids["traceparent_span_id"]

    parent_span_id = _resolve_family("parent_span_id", PARENT_SPAN_ID_KEYS)
    if parent_span_id:
        ids["parent_span_id"] = parent_span_id

    attempt_id = _resolve_family("attempt_id", ATTEMPT_ID_KEYS)
    if attempt_id:
        ids["attempt_id"] = attempt_id

    return ids, conflicts


def _primary_join_key(ids: dict[str, str]) -> tuple[str, str] | None:
    for id_type in ("request_id", "trace_id", "correlation_id"):
        if id_type in ids:
            return (id_type, ids[id_type])
    return None


def _timestamp_sort_key(ts: Any) -> tuple[int, float | str]:
    if ts is None:
        return (2, "")
    if isinstance(ts, (int, float)):
        return (0, float(ts))
    text = str(ts).strip()
    if not text:
        return (2, "")
    if _NUMERIC_RE.match(text):
        return (0, float(text))
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (0, dt.timestamp())
    except ValueError:
        return (1, text)


def _load_records(path: Path) -> tuple[list[tuple[str, int, dict[str, Any]]], int]:
    """Return parser-owned (source_name, line_or_entry, record) tuples and unsupported count."""
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return [], 0

    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict) and isinstance(parsed.get("log", {}).get("entries"), list):
            out: list[tuple[str, int, dict[str, Any]]] = []
            for idx, entry in enumerate(parsed["log"]["entries"], 1):
                req = entry.get("request", {})
                resp = entry.get("response", {})
                out.append(
                    (
                        path.name,
                        idx,
                        {
                            "layer": "browser_har",
                            "method": req.get("method"),
                            "url": req.get("url"),
                            "status": resp.get("status"),
                            "time_ms": entry.get("time"),
                            "timestamp": entry.get("startedDateTime"),
                            "request_headers": req.get("headers") or [],
                            "response_headers": resp.get("headers") or [],
                        },
                    )
                )
            return out, 0
        if isinstance(parsed, dict) and isinstance(parsed.get("resourceSpans"), list):
            return [], len(parsed["resourceSpans"]) or 1
        if isinstance(parsed, list):
            return [
                (path.name, idx, row)
                for idx, row in enumerate(parsed, 1)
                if isinstance(row, dict)
            ], 0
        if isinstance(parsed, dict):
            return [(path.name, 1, parsed)], 0
    except json.JSONDecodeError:
        pass

    records: list[tuple[str, int, dict[str, Any]]] = []
    for idx, line in enumerate(raw.splitlines(), 1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict):
                records.append((path.name, idx, obj))
        except json.JSONDecodeError:
            records.append((path.name, idx, {"_unparsed": stripped[:200]}))
    return records, 0


def correlate(paths: list[Path], target_id: str | None = None) -> dict[str, Any]:
    by_typed_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    types_by_value: dict[str, set[str]] = defaultdict(set)
    unmatched: list[dict[str, Any]] = []
    unsupported_count = 0

    for path in paths:
        loaded, unsupported = _load_records(path)
        unsupported_count += unsupported
        for source_name, line_no, rec in loaded:
            ids, conflicts = _extract_typed_identifiers(rec)
            primary = _primary_join_key(ids)
            summary: dict[str, Any] = {
                "source": f"{source_name}:{line_no}",
                "layer": rec.get("layer") or rec.get("service") or Path(source_name).stem,
                "timestamp": _extract_first(rec, TIME_KEYS),
                "revision": _extract_first(rec, REVISION_KEYS),
                "status": rec.get("status") or rec.get("status_code") or rec.get("http_status"),
                "event": rec.get("event") or rec.get("error") or rec.get("message") or rec.get("url"),
            }
            if ids:
                summary["identifiers"] = {k: v for k, v in ids.items() if k != "traceparent_span_id"}
            if conflicts:
                summary["header_conflicts"] = conflicts

            if primary:
                id_type, id_value = primary
                by_typed_key[(id_type, id_value)].append(summary)
                types_by_value[id_value].add(id_type)
            else:
                unmatched.append(summary)

    ambiguous_collisions: list[dict[str, Any]] = []
    for raw_value, id_types in sorted(types_by_value.items()):
        if len(id_types) > 1:
            sources = sorted(
                e["source"]
                for id_type in id_types
                for e in by_typed_key[(id_type, raw_value)]
            )
            ambiguous_collisions.append(
                {
                    "value": raw_value,
                    "types": sorted(id_types),
                    "sources": sources,
                    "note": "Identical identifier text across distinct ID types; kept separate.",
                }
            )

    joined: dict[str, Any] = {}
    for (id_type, id_value), events in sorted(by_typed_key.items()):
        typed_key = f"{id_type}:{id_value}"
        if target_id and target_id not in {id_value, typed_key}:
            continue
        events_sorted = sorted(events, key=lambda e: _timestamp_sort_key(e.get("timestamp")))
        layers = sorted({str(e["layer"]) for e in events_sorted})
        revisions_by_layer_map: dict[str, set[str]] = defaultdict(set)
        for ev in events_sorted:
            if ev.get("revision"):
                revisions_by_layer_map[str(ev["layer"])].add(str(ev["revision"]))
        revisions_by_layer = {layer: sorted(revs) for layer, revs in sorted(revisions_by_layer_map.items())}
        same_layer_conflicts = [layer for layer, revs in revisions_by_layer.items() if len(revs) > 1]
        revisions = sorted({rev for revs in revisions_by_layer.values() for rev in revs})

        spans = sorted(
            {
                e["identifiers"]["span_id"]
                for e in events_sorted
                if e.get("identifiers", {}).get("span_id")
            }
        )
        attempts = sorted(
            {
                e["identifiers"]["attempt_id"]
                for e in events_sorted
                if e.get("identifiers", {}).get("attempt_id")
            }
        )
        has_header_conflict = any(e.get("header_conflicts") for e in events_sorted)

        if len(layers) < 2:
            join_status = "single_layer_only"
        elif has_header_conflict:
            join_status = "header_conflict"
        elif id_type == "trace_id" and (len(spans) > 1 or len(attempts) > 1):
            join_status = "same_trace_multiple_spans"
        else:
            join_status = f"exact_{id_type}_match"

        # Use bare id_value when unambiguous for backward compatibility; namespace on cross-type collision.
        output_key = typed_key if len(types_by_value[id_value]) > 1 else id_value

        entry: dict[str, Any] = {
            "id_type": id_type,
            "typed_key": typed_key,
            "join_status": join_status,
            "layers": layers,
            "revisions": revisions,
            "revisions_by_layer": revisions_by_layer,
            "same_layer_revision_conflicts": same_layer_conflicts,
            "cross_layer_correlated": len(layers) >= 2 and not has_header_conflict,
            "events": events_sorted,
        }
        if spans:
            entry["spans"] = spans
        if attempts:
            entry["attempts"] = attempts
        joined[output_key] = entry

    result: dict[str, Any] = {
        "files_inspected": [str(p) for p in paths],
        "joined_attempts": joined,
        "ambiguous_collisions": ambiguous_collisions,
        "unmatched_count": len(unmatched),
        "unmatched_sample": unmatched[:10],
    }
    if unsupported_count:
        result["unsupported_record_count"] = unsupported_count
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+", type=Path, help="HAR, JSON, or JSONL trace files.")
    parser.add_argument(
        "--id",
        dest="target_id",
        default=None,
        help="Filter to one request/trace ID (raw value or typed key such as request_id:r1).",
    )
    args = parser.parse_args()
    print(json.dumps(correlate(args.files, target_id=args.target_id), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
