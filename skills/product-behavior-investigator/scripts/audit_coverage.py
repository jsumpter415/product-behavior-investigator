"""Programmatic line-range, binary, exclusion, and 3-run runtime-boundary coverage ledger for PBI audits."""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
DEFAULT_MAX_RANGE_LINES = 800
VERDICTS = ("PASS", "PARTIAL", "BLOCKED", "FAIL")
RUNTIME_STATUSES = ("verified", "unverified", "not_applicable")
RUNTIME_INVALID_REASONS = frozenset(
    {
        "invalid_runtime_boundary",
        "invalid_runtime_plan",
        "invalid_runtime_review",
        "invalid_runtime_discoveries",
        "runtime_exclusion_missing_reason",
    }
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _git(repo: Path, *args: str) -> bytes | None:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return None
    return proc.stdout


def _git_text(repo: Path, *args: str) -> str | None:
    out = _git(repo, *args)
    if out is None:
        return None
    return out.decode("utf-8", errors="replace").strip()


def _normalize_patterns(patterns: list[str]) -> list[str]:
    result: list[str] = []
    for raw in patterns:
        norm = raw.strip().replace("\\", "/").lstrip("./")
        norm = norm.rstrip("/")
        if norm:
            result.append(norm)
    return result


def _matches_any(rel_path: str, patterns: list[str]) -> bool:
    for pat in patterns:
        if rel_path == pat or rel_path.startswith(pat + "/") or fnmatch.fnmatch(rel_path, pat):
            return True
    return False


def _validate_relpath(root: Path, rel_path: str) -> str:
    if not rel_path or not isinstance(rel_path, str):
        raise ValueError("Path must be a non-empty relative path.")
    candidate = Path(rel_path)
    if candidate.is_absolute():
        raise ValueError(f"Path must be relative to target root, got absolute path: {rel_path}")
    if ".." in candidate.parts:
        raise ValueError(f"Path traversal ('..') is not allowed: {rel_path}")
    resolved_root = root.resolve()
    resolved_target = (resolved_root / candidate).resolve()
    try:
        rel_resolved = resolved_target.relative_to(resolved_root)
    except ValueError as exc:
        raise ValueError(f"Path escapes target root: {rel_path}") from exc
    return rel_resolved.as_posix()


def _is_safe_file(root: Path, candidate: Path) -> bool:
    try:
        resolved_root = root.resolve()
        resolved_candidate = candidate.resolve()
        resolved_candidate.relative_to(resolved_root)
    except (OSError, ValueError):
        return False
    return resolved_candidate.is_file()


def discover_files(
    root: Path,
    scope: list[str],
    include_ignored: bool,
    skip_resolved: set[Path] | None = None,
) -> list[str]:
    resolved_root = root.resolve()
    skip_set = {p.resolve() for p in (skip_resolved or set())}
    rel_paths: list[str] = []

    top = _git_text(resolved_root, "rev-parse", "--show-toplevel")
    use_git = top is not None and not include_ignored

    if use_git:
        raw = _git(resolved_root, "ls-files", "--cached", "--others", "--exclude-standard", "-z")
        if raw is None:
            raise ValueError("git ls-files failed while discovering files.")
        for entry in raw.split(b"\x00"):
            if not entry:
                continue
            rel = entry.decode("utf-8", errors="surrogateescape")
            candidate = resolved_root / rel
            if not _is_safe_file(resolved_root, candidate):
                continue
            if candidate.resolve() in skip_set:
                continue
            posix_rel = Path(rel).as_posix()
            if not scope or _matches_any(posix_rel, scope):
                rel_paths.append(posix_rel)
    else:
        for dirpath, dirnames, filenames in os.walk(resolved_root):
            dirnames[:] = sorted(d for d in dirnames if d != ".git")
            for fname in sorted(filenames):
                candidate = Path(dirpath) / fname
                if not _is_safe_file(resolved_root, candidate):
                    continue
                if candidate.resolve() in skip_set:
                    continue
                posix_rel = candidate.resolve().relative_to(resolved_root).as_posix()
                if not scope or _matches_any(posix_rel, scope):
                    rel_paths.append(posix_rel)

    return sorted(set(rel_paths))


def _inspect_disk_file(file_path: Path) -> dict[str, Any]:
    data = file_path.read_bytes()
    file_sha = hashlib.sha256(data).hexdigest()
    size_bytes = len(data)
    if b"\x00" in data[:8192]:
        return {
            "kind": "binary",
            "size_bytes": size_bytes,
            "sha256": file_sha,
        }
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return {
            "kind": "binary",
            "size_bytes": size_bytes,
            "sha256": file_sha,
        }
    lines = text.splitlines()
    return {
        "kind": "text",
        "size_bytes": size_bytes,
        "sha256": file_sha,
        "lines": lines,
        "total_lines": len(lines),
    }


def _slice_sha256(lines: list[str], start: int, end: int) -> str:
    if start == 0 and end == 0:
        return hashlib.sha256(b"").hexdigest()
    joined = "\n".join(lines[start - 1 : end]).encode("utf-8")
    return hashlib.sha256(joined).hexdigest()


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged: list[list[int]] = [[ordered[0][0], ordered[0][1]]]
    for start, end in ordered[1:]:
        if start <= merged[-1][1] + 1:
            if end > merged[-1][1]:
                merged[-1][1] = end
        else:
            merged.append([start, end])
    return [(item[0], item[1]) for item in merged]


def _uncovered_intervals(total_lines: int, covered: list[tuple[int, int]]) -> list[list[int]]:
    if total_lines == 0:
        if any(start == 0 and end == 0 for start, end in covered):
            return []
        return [[0, 0]]
    gaps: list[list[int]] = []
    cursor = 1
    for start, end in covered:
        if end < 1:
            continue
        if start > cursor:
            gaps.append([cursor, min(start - 1, total_lines)])
        if end + 1 > cursor:
            cursor = end + 1
        if cursor > total_lines:
            break
    if cursor <= total_lines:
        gaps.append([cursor, total_lines])
    return gaps


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(serialized)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _load_ledger(ledger_path: Path) -> dict[str, Any]:
    if not ledger_path.is_file():
        raise ValueError(f"Ledger file not found: {ledger_path}")
    data = json.loads(ledger_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("Invalid or unsupported coverage ledger schema.")
    for key in ("root", "files", "exclusions", "runtime_boundaries"):
        if key not in data:
            raise ValueError(f"Ledger missing required field: {key}")
    data.setdefault("runtime_plan", [])
    data.setdefault("runtime_review", [])
    data.setdefault("review_digest", None)
    data.setdefault("runtime_discoveries", [])
    data.setdefault("runtime_exclusions", {})
    return data


def _skip_paths_for_ledger(ledger_path: Path) -> set[Path]:
    return {ledger_path.resolve()}


def _validate_boundary_names(raw_names: list[str], flag_name: str = "--boundary") -> list[str]:
    cleaned: list[str] = []
    for raw in raw_names:
        name = raw.strip() if isinstance(raw, str) else ""
        if not name:
            raise ValueError(f"{flag_name} must be non-empty.")
        cleaned.append(name)
    return sorted(set(cleaned))


def _validate_name_list(
    raw_list: Any,
    reason_code: str,
    invalid_entries: list[dict[str, Any]],
) -> set[str]:
    if not isinstance(raw_list, list):
        invalid_entries.append({"reason": reason_code, "detail": "expected_list"})
        return set()
    names: set[str] = set()
    for idx, item in enumerate(raw_list):
        if not isinstance(item, str) or not item.strip():
            invalid_entries.append({"index": idx, "reason": reason_code})
            continue
        names.add(item.strip())
    return names


def _evaluate_ledger(
    ledger: dict[str, Any],
    ledger_path: Path,
    *,
    claimed_verdict: str | None = None,
    require_runtime: bool = False,
    claim_complete: bool = False,
    allow_incomplete_fail: bool = False,
) -> dict[str, Any]:
    root = Path(ledger["root"]).resolve()
    if not root.is_dir():
        raise ValueError(f"Target root directory does not exist: {root}")

    scope = _normalize_patterns(ledger.get("scope") or [])
    include_ignored = bool(ledger.get("include_ignored", False))
    max_range_lines = int(ledger.get("max_range_lines", DEFAULT_MAX_RANGE_LINES))
    if max_range_lines < 1:
        raise ValueError("max_range_lines must be >= 1")

    discovered = discover_files(
        root,
        scope,
        include_ignored,
        skip_resolved=_skip_paths_for_ledger(ledger_path),
    )
    discovered_set = set(discovered)
    files_map: dict[str, Any] = ledger["files"]
    exclusions_map: dict[str, Any] = ledger["exclusions"]
    runtime_map: dict[str, Any] = ledger["runtime_boundaries"]

    unaccounted_files = sorted(
        p for p in discovered if p not in files_map and p not in exclusions_map
    )
    missing_files = sorted(p for p in files_map if p not in discovered_set)
    overlapping_entries = sorted(p for p in files_map if p in exclusions_map)

    invalid_entries: list[dict[str, Any]] = []
    for path in overlapping_entries:
        invalid_entries.append({"path": path, "reason": "present_in_both_files_and_exclusions"})

    for path, exc_entry in sorted(exclusions_map.items()):
        if not isinstance(exc_entry, dict) or not str(exc_entry.get("reason", "")).strip():
            invalid_entries.append({"path": path, "reason": "exclusion_missing_reason"})

    type_changed_files: list[dict[str, str]] = []
    incomplete_text_files: list[dict[str, Any]] = []
    uninspected_binaries: list[dict[str, Any]] = []
    stale_ranges_all: list[dict[str, Any]] = []

    text_files_total = 0
    text_files_complete = 0
    binary_files_total = 0
    binary_files_inspected = 0
    lines_in_scope = 0
    lines_reviewed = 0
    disk_hashes: dict[str, str] = {}

    for rel_path in sorted(files_map):
        if rel_path not in discovered_set:
            continue
        entry = files_map[rel_path]
        if not isinstance(entry, dict):
            invalid_entries.append({"path": rel_path, "reason": "invalid_file_entry"})
            continue

        disk_info = _inspect_disk_file(root / rel_path)
        disk_hashes[rel_path] = disk_info["sha256"]
        declared_kind = entry.get("kind")

        if declared_kind != disk_info["kind"]:
            type_changed_files.append(
                {
                    "path": rel_path,
                    "recorded_kind": str(declared_kind),
                    "current_kind": disk_info["kind"],
                }
            )
            continue

        if disk_info["kind"] == "text":
            text_files_total += 1
            total_lines = disk_info["total_lines"]
            lines_in_scope += total_lines
            disk_lines = disk_info["lines"]
            raw_ranges = entry.get("ranges")
            if not isinstance(raw_ranges, list):
                invalid_entries.append({"path": rel_path, "reason": "ranges_not_list"})
                raw_ranges = []

            fresh_intervals: list[tuple[int, int]] = []
            file_stale: list[dict[str, Any]] = []

            for idx, rng in enumerate(raw_ranges):
                if not isinstance(rng, dict):
                    invalid_entries.append({"path": rel_path, "index": idx, "reason": "range_not_object"})
                    continue
                start = rng.get("start_line")
                end = rng.get("end_line")
                checked = rng.get("checked")
                evidence = rng.get("evidence")
                recorded_hash = rng.get("range_sha256")
                if (
                    type(start) is not int
                    or type(end) is not int
                    or not isinstance(checked, str)
                    or not checked.strip()
                    or not isinstance(evidence, str)
                    or not evidence.strip()
                    or not isinstance(recorded_hash, str)
                    or not recorded_hash.strip()
                ):
                    invalid_entries.append({"path": rel_path, "index": idx, "reason": "malformed_range_record"})
                    continue

                if total_lines == 0:
                    if start != 0 or end != 0:
                        file_stale.append(
                            {"path": rel_path, "start_line": start, "end_line": end, "reason": "out_of_bounds_after_edit"}
                        )
                        continue
                else:
                    if start < 1 or end < start or (end - start + 1) > max_range_lines:
                        invalid_entries.append({"path": rel_path, "index": idx, "reason": "invalid_line_bounds"})
                        continue
                    if end > total_lines:
                        file_stale.append(
                            {"path": rel_path, "start_line": start, "end_line": end, "reason": "out_of_bounds_after_edit"}
                        )
                        continue

                current_slice_hash = _slice_sha256(disk_lines, start, end)
                if current_slice_hash != recorded_hash:
                    file_stale.append(
                        {"path": rel_path, "start_line": start, "end_line": end, "reason": "content_changed"}
                    )
                    continue

                fresh_intervals.append((start, end))

            merged = _merge_intervals(fresh_intervals)
            if total_lines > 0:
                file_reviewed = sum(end - start + 1 for start, end in merged if start >= 1)
                lines_reviewed += file_reviewed
            else:
                file_reviewed = 0

            uncovered = _uncovered_intervals(total_lines, merged)
            if not uncovered:
                text_files_complete += 1
            else:
                stale_ranges_all.extend(file_stale)
                incomplete_text_files.append(
                    {
                        "path": rel_path,
                        "total_lines": total_lines,
                        "reviewed_lines": file_reviewed,
                        "uncovered_ranges": uncovered,
                        "stale_ranges": file_stale,
                    }
                )
        else:
            binary_files_total += 1
            inspection = entry.get("inspection")
            inspected_sha = entry.get("inspected_sha256")
            inspected_size = entry.get("inspected_size_bytes")
            if not isinstance(inspection, str) or not inspection.strip():
                uninspected_binaries.append(
                    {
                        "path": rel_path,
                        "size_bytes": disk_info["size_bytes"],
                        "sha256": disk_info["sha256"],
                        "reason": "not_inspected",
                    }
                )
            elif inspected_sha != disk_info["sha256"] or inspected_size != disk_info["size_bytes"]:
                uninspected_binaries.append(
                    {
                        "path": rel_path,
                        "size_bytes": disk_info["size_bytes"],
                        "sha256": disk_info["sha256"],
                        "reason": "binary_changed",
                    }
                )
            else:
                binary_files_inspected += 1

    # Hash unaccounted non-excluded disk files so source_digest reflects any added files too.
    for rel_path in unaccounted_files:
        disk_hashes[rel_path] = _inspect_disk_file(root / rel_path)["sha256"]

    source_digest = hashlib.sha256(
        json.dumps(disk_hashes, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]

    # Validate runtime plan, review, discoveries, exclusions, and Run 2 records.
    plan_set = _validate_name_list(ledger.get("runtime_plan", []), "invalid_runtime_plan", invalid_entries)
    review_set = _validate_name_list(ledger.get("runtime_review", []), "invalid_runtime_review", invalid_entries)
    discoveries_stored = _validate_name_list(
        ledger.get("runtime_discoveries", []),
        "invalid_runtime_discoveries",
        invalid_entries,
    )
    discoveries_set = discoveries_stored | (review_set - plan_set)
    required_set = plan_set | review_set | discoveries_set

    runtime_exclusions_raw = ledger.get("runtime_exclusions", {})
    valid_runtime_exclusions: dict[str, str] = {}
    if not isinstance(runtime_exclusions_raw, dict):
        invalid_entries.append({"reason": "runtime_exclusion_missing_reason", "detail": "expected_object"})
    else:
        for b_name, exc_entry in sorted(runtime_exclusions_raw.items()):
            if (
                not isinstance(b_name, str)
                or not b_name.strip()
                or not isinstance(exc_entry, dict)
                or not str(exc_entry.get("reason", "")).strip()
            ):
                invalid_entries.append({"boundary": str(b_name), "reason": "runtime_exclusion_missing_reason"})
            else:
                valid_runtime_exclusions[b_name.strip()] = str(exc_entry["reason"]).strip()

    if not isinstance(runtime_map, dict):
        invalid_entries.append({"reason": "invalid_runtime_boundary", "detail": "expected_object"})
        runtime_map = {}

    verified_boundaries: list[str] = []
    stale_boundaries: list[str] = []
    explicit_unverified: set[str] = set()
    not_applicable_boundaries: list[str] = []

    for name, item in sorted(runtime_map.items()):
        if not isinstance(item, dict) or item.get("status") not in RUNTIME_STATUSES or not str(item.get("evidence", "")).strip():
            invalid_entries.append({"boundary": str(name), "reason": "invalid_runtime_boundary"})
            continue
        status = item["status"]
        if status == "verified":
            if item.get("source_digest") == source_digest:
                verified_boundaries.append(name)
            else:
                stale_boundaries.append(name)
        elif status == "unverified":
            explicit_unverified.add(name)
        elif status == "not_applicable":
            not_applicable_boundaries.append(name)

    missing_boundaries = sorted(name for name in required_set if name not in runtime_map)
    unverified_boundaries = sorted(explicit_unverified | set(missing_boundaries))
    unreviewed_boundaries = sorted((plan_set | discoveries_set | set(runtime_map)) - review_set)
    plan_missing = len(plan_set) == 0
    review_missing = len(review_set) == 0
    review_digest = ledger.get("review_digest")
    review_stale = bool(review_set) and review_digest != source_digest
    waived_required = sorted(name for name in required_set if name in not_applicable_boundaries)

    files_in_scope = text_files_total + binary_files_total
    coverage_complete = (
        files_in_scope > 0
        and not unaccounted_files
        and not missing_files
        and not type_changed_files
        and not invalid_entries
        and not incomplete_text_files
        and not uninspected_binaries
    )

    runtime_invalid = any(item.get("reason") in RUNTIME_INVALID_REASONS for item in invalid_entries)
    runtime_ready = (
        not plan_missing
        and not review_missing
        and not review_stale
        and not unreviewed_boundaries
        and not unverified_boundaries
        and not stale_boundaries
        and not waived_required
        and not runtime_invalid
        and required_set.issubset(set(verified_boundaries))
        and (not require_runtime or len(verified_boundaries) > 0)
    )

    allowed_verdicts: list[str] = ["PARTIAL", "BLOCKED"]
    if coverage_complete or allow_incomplete_fail:
        allowed_verdicts.append("FAIL")
    if coverage_complete and runtime_ready:
        allowed_verdicts.insert(0, "PASS")

    blocking_reasons: list[str] = []
    if files_in_scope == 0:
        blocking_reasons.append("No in-scope files recorded in ledger.")
    if unaccounted_files:
        blocking_reasons.append(f"{len(unaccounted_files)} unaccounted file(s) on disk not in ledger or exclusions.")
    if missing_files:
        blocking_reasons.append(f"{len(missing_files)} recorded file(s) missing on disk.")
    if type_changed_files:
        blocking_reasons.append(f"{len(type_changed_files)} file(s) changed between text and binary.")
    if invalid_entries:
        blocking_reasons.append(f"{len(invalid_entries)} invalid or malformed ledger entry/entries.")
    if incomplete_text_files:
        blocking_reasons.append(
            f"{len(incomplete_text_files)} text file(s) have uncovered or stale line ranges."
        )
    if uninspected_binaries:
        blocking_reasons.append(f"{len(uninspected_binaries)} binary file(s) lack current inspection.")
    if plan_missing:
        blocking_reasons.append("Run 1 runtime plan is empty; call plan-runtime before verifying PASS.")
    if review_missing:
        blocking_reasons.append("Run 3 runtime review is missing; call review-runtime before verifying PASS.")
    elif review_stale:
        blocking_reasons.append("Run 3 runtime review is stale relative to current source_digest; re-run review-runtime.")
    if unreviewed_boundaries:
        blocking_reasons.append(
            f"Runtime boundary/boundaries omitted from Run 3 review: {', '.join(unreviewed_boundaries)}."
        )
    if missing_boundaries:
        blocking_reasons.append(
            f"Required runtime boundary/boundaries missing execution evidence: {', '.join(missing_boundaries)}."
        )
    if explicit_unverified:
        blocking_reasons.append(
            f"Unverified runtime boundaries recorded: {', '.join(sorted(explicit_unverified))}."
        )
    if stale_boundaries:
        blocking_reasons.append(
            f"Stale runtime boundary evidence (source_digest changed): {', '.join(stale_boundaries)}."
        )
    if waived_required:
        blocking_reasons.append(
            f"Required runtime boundary/boundaries cannot be waived with not_applicable: {', '.join(waived_required)}."
        )
    if require_runtime and not verified_boundaries:
        blocking_reasons.append("No verified runtime boundary recorded (--require-runtime).")

    next_unread_range: dict[str, Any] | None = None
    if incomplete_text_files:
        first_incomplete = incomplete_text_files[0]
        first_gap = first_incomplete["uncovered_ranges"][0]
        next_unread_range = {
            "path": first_incomplete["path"],
            "start_line": first_gap[0],
            "end_line": min(first_gap[1], first_gap[0] + max_range_lines - 1) if first_gap[0] > 0 else 0,
            "total_lines": first_incomplete["total_lines"],
        }

    line_coverage_pct = 100.0 if lines_in_scope == 0 else round((lines_reviewed / lines_in_scope) * 100.0, 2)

    sorted_plan = sorted(plan_set)
    sorted_review = sorted(review_set)
    sorted_discoveries = sorted(discoveries_set)
    sorted_verified = sorted(verified_boundaries)
    sorted_stale = sorted(stale_boundaries)
    sorted_not_applicable = sorted(not_applicable_boundaries)

    digest_payload = {
        "root": str(root),
        "scope": scope,
        "disk_hashes": disk_hashes,
        "source_digest": source_digest,
        "exclusions": sorted(exclusions_map.keys()),
        "files_in_scope": files_in_scope,
        "text_files_complete": text_files_complete,
        "binary_files_inspected": binary_files_inspected,
        "lines_in_scope": lines_in_scope,
        "lines_reviewed": lines_reviewed,
        "runtime_plan": sorted_plan,
        "runtime_review": sorted_review,
        "review_digest": review_digest,
        "runtime_discoveries": sorted_discoveries,
        "runtime_exclusions": valid_runtime_exclusions,
        "runtime_verified": sorted_verified,
        "runtime_unverified": unverified_boundaries,
        "runtime_stale": sorted_stale,
        "runtime_not_applicable": sorted_not_applicable,
    }
    ledger_digest = hashlib.sha256(
        json.dumps(digest_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:16]

    if claimed_verdict is not None:
        verdict_allowed = claimed_verdict in allowed_verdicts and (
            not claim_complete or (coverage_complete and runtime_ready)
        )
    else:
        verdict_allowed = coverage_complete and runtime_ready

    return {
        "root": str(root),
        "scope": scope,
        "source_digest": source_digest,
        "coverage_complete": coverage_complete,
        "runtime_ready": runtime_ready,
        "claimed_verdict": claimed_verdict,
        "verdict_allowed": verdict_allowed,
        "allowed_verdicts": allowed_verdicts,
        "files_in_scope": files_in_scope,
        "text_files_total": text_files_total,
        "text_files_complete": text_files_complete,
        "binary_files_total": binary_files_total,
        "binary_files_inspected": binary_files_inspected,
        "files_excluded": len(exclusions_map),
        "lines_in_scope": lines_in_scope,
        "lines_reviewed": lines_reviewed,
        "line_coverage_pct": line_coverage_pct,
        "unaccounted_files": unaccounted_files,
        "missing_files": missing_files,
        "type_changed_files": type_changed_files,
        "invalid_entries": invalid_entries,
        "incomplete_text_files": incomplete_text_files,
        "stale_ranges": stale_ranges_all,
        "uninspected_binaries": uninspected_binaries,
        "runtime_plan": sorted_plan,
        "runtime_review": sorted_review,
        "review_digest": review_digest,
        "runtime_discoveries": sorted_discoveries,
        "runtime_exclusions": valid_runtime_exclusions,
        "runtime_boundaries": {
            "verified": sorted_verified,
            "unverified": unverified_boundaries,
            "stale": sorted_stale,
            "missing": missing_boundaries,
            "not_applicable": sorted_not_applicable,
            "unreviewed": unreviewed_boundaries,
        },
        "next_unread_range": next_unread_range,
        "blocking_reasons": blocking_reasons,
        "ledger_digest": ledger_digest,
    }


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.target_dir).resolve()
    if not root.is_dir():
        raise ValueError(f"Target directory does not exist: {root}")
    ledger_path = Path(args.ledger).resolve()
    if ledger_path.exists() and not args.force:
        raise ValueError(f"Ledger already exists at {ledger_path}; pass --force to overwrite.")

    scope = _normalize_patterns(args.scope or [])
    exclude_patterns = _normalize_patterns(args.exclude or [])
    exclude_reason = (args.exclude_reason or "").strip()
    if exclude_patterns and not exclude_reason:
        raise ValueError("--exclude requires a non-empty --exclude-reason.")
    max_range_lines = int(args.max_range_lines)
    if max_range_lines < 1:
        raise ValueError("--max-range-lines must be >= 1.")

    discovered = discover_files(
        root,
        scope,
        bool(args.include_ignored),
        skip_resolved=_skip_paths_for_ledger(ledger_path),
    )
    now = _now_iso()
    files_map: dict[str, Any] = {}
    exclusions_map: dict[str, Any] = {}

    for rel_path in discovered:
        if exclude_patterns and _matches_any(rel_path, exclude_patterns):
            exclusions_map[rel_path] = {
                "reason": exclude_reason,
                "recorded_at": now,
            }
            continue
        info = _inspect_disk_file(root / rel_path)
        if info["kind"] == "text":
            files_map[rel_path] = {
                "kind": "text",
                "total_lines": info["total_lines"],
                "sha256": info["sha256"],
                "ranges": [],
            }
        else:
            files_map[rel_path] = {
                "kind": "binary",
                "size_bytes": info["size_bytes"],
                "sha256": info["sha256"],
                "inspection": None,
                "evidence": None,
                "inspected_sha256": None,
                "inspected_size_bytes": None,
                "recorded_at": None,
            }

    top = _git_text(root, "rev-parse", "--show-toplevel")
    is_git_repo = top is not None
    git_commit = _git_text(root, "rev-parse", "HEAD") if is_git_repo else None
    git_branch = _git_text(root, "rev-parse", "--abbrev-ref", "HEAD") if is_git_repo else None

    ledger: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "root": str(root),
        "is_git_repo": is_git_repo,
        "git_commit": git_commit,
        "git_branch": git_branch,
        "scope": scope,
        "include_ignored": bool(args.include_ignored),
        "max_range_lines": max_range_lines,
        "created_at": now,
        "updated_at": now,
        "files": files_map,
        "exclusions": exclusions_map,
        "runtime_plan": [],
        "runtime_review": [],
        "review_digest": None,
        "runtime_discoveries": [],
        "runtime_exclusions": {},
        "runtime_boundaries": {},
    }
    _atomic_write_json(ledger_path, ledger)
    report = _evaluate_ledger(ledger, ledger_path)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


def cmd_plan_runtime(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    names = _validate_boundary_names(args.boundary)

    now = _now_iso()
    merged_plan = sorted(set(ledger.get("runtime_plan") or []) | set(names))
    ledger["runtime_plan"] = merged_plan
    for b_name in names:
        ledger["runtime_exclusions"].pop(b_name, None)
    ledger["runtime_discoveries"] = sorted(
        set(ledger.get("runtime_discoveries") or []) - set(merged_plan)
    )
    ledger["updated_at"] = now
    _atomic_write_json(ledger_path, ledger)

    report = _evaluate_ledger(ledger, ledger_path)
    print(
        json.dumps(
            {
                "runtime_plan": report["runtime_plan"],
                "source_digest": report["source_digest"],
                "runtime_boundaries": report["runtime_boundaries"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def cmd_review_runtime(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    names = _validate_boundary_names(args.boundary)

    current_report = _evaluate_ledger(ledger, ledger_path)
    current_source_digest = current_report["source_digest"]
    now = _now_iso()

    ledger["runtime_review"] = names
    ledger["review_digest"] = current_source_digest
    late = set(names) - set(ledger.get("runtime_plan") or [])
    ledger["runtime_discoveries"] = sorted(set(ledger.get("runtime_discoveries") or []) | late)
    for b_name in names:
        ledger["runtime_exclusions"].pop(b_name, None)
    ledger["updated_at"] = now
    _atomic_write_json(ledger_path, ledger)

    report = _evaluate_ledger(ledger, ledger_path)
    print(
        json.dumps(
            {
                "runtime_review": report["runtime_review"],
                "review_digest": report["review_digest"],
                "runtime_discoveries": report["runtime_discoveries"],
                "runtime_boundaries": report["runtime_boundaries"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def cmd_exclude_runtime(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    boundary = args.boundary.strip()
    reason = args.reason.strip()
    if not boundary or not reason:
        raise ValueError("--boundary and --reason must be non-empty.")

    required = (
        set(ledger.get("runtime_plan") or [])
        | set(ledger.get("runtime_review") or [])
        | set(ledger.get("runtime_discoveries") or [])
    )
    if boundary in required:
        raise ValueError(
            f"Required boundary '{boundary}' in runtime plan/review/discoveries cannot be excluded."
        )

    now = _now_iso()
    ledger["runtime_exclusions"][boundary] = {
        "reason": reason,
        "recorded_at": now,
    }
    ledger["updated_at"] = now
    _atomic_write_json(ledger_path, ledger)

    report = _evaluate_ledger(ledger, ledger_path)
    print(
        json.dumps(
            {
                "excluded_boundary": boundary,
                "reason": reason,
                "runtime_exclusions": report["runtime_exclusions"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def cmd_record_range(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    root = Path(ledger["root"]).resolve()
    rel_path = _validate_relpath(root, args.path)

    checked = args.checked.strip()
    evidence = args.evidence.strip()
    if not checked or not evidence:
        raise ValueError("--checked and --evidence must be non-empty.")

    scope = _normalize_patterns(ledger.get("scope") or [])
    if scope and not _matches_any(rel_path, scope):
        raise ValueError(f"Path is outside ledger scope: {rel_path}")
    if rel_path in ledger["exclusions"]:
        raise ValueError(f"Path is excluded in ledger: {rel_path}")

    disk_path = root / rel_path
    if not _is_safe_file(root, disk_path):
        raise ValueError(f"File does not exist on disk inside root: {rel_path}")

    info = _inspect_disk_file(disk_path)
    if info["kind"] != "text":
        raise ValueError(f"File is binary; use record-binary instead: {rel_path}")

    total_lines = info["total_lines"]
    max_range_lines = int(ledger.get("max_range_lines", DEFAULT_MAX_RANGE_LINES))
    start = int(args.start)
    end = int(args.end)
    if total_lines == 0:
        if start != 0 or end != 0:
            raise ValueError(f"Empty 0-line file {rel_path} must be recorded with --start 0 --end 0.")
    else:
        if start < 1 or end < start or end > total_lines:
            raise ValueError(
                f"Invalid range {start}..{end} for {rel_path} (total_lines={total_lines})."
            )
        if (end - start + 1) > max_range_lines:
            raise ValueError(
                f"Range {start}..{end} ({end - start + 1} lines) exceeds max_range_lines={max_range_lines}."
            )

    files_map = ledger["files"]
    if rel_path not in files_map or files_map[rel_path].get("kind") != "text":
        files_map[rel_path] = {
            "kind": "text",
            "total_lines": total_lines,
            "sha256": info["sha256"],
            "ranges": [],
        }

    file_entry = files_map[rel_path]
    file_entry["total_lines"] = total_lines
    file_entry["sha256"] = info["sha256"]
    now = _now_iso()
    file_entry["ranges"].append(
        {
            "start_line": start,
            "end_line": end,
            "checked": checked,
            "evidence": evidence,
            "unresolved": args.unresolved.strip() if args.unresolved and args.unresolved.strip() else None,
            "range_sha256": _slice_sha256(info["lines"], start, end),
            "file_sha256": info["sha256"],
            "recorded_at": now,
        }
    )
    ledger["updated_at"] = now
    _atomic_write_json(ledger_path, ledger)

    report = _evaluate_ledger(ledger, ledger_path)
    file_incomplete = next(
        (item for item in report["incomplete_text_files"] if item["path"] == rel_path),
        None,
    )
    output = {
        "path": rel_path,
        "recorded_range": [start, end],
        "total_lines": total_lines,
        "file_complete": file_incomplete is None,
        "uncovered_ranges": [] if file_incomplete is None else file_incomplete["uncovered_ranges"],
        "next_unread_range": report["next_unread_range"],
        "lines_reviewed": report["lines_reviewed"],
        "lines_in_scope": report["lines_in_scope"],
        "line_coverage_pct": report["line_coverage_pct"],
        "source_digest": report["source_digest"],
    }
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


def cmd_record_binary(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    root = Path(ledger["root"]).resolve()
    rel_path = _validate_relpath(root, args.path)

    inspection = args.inspection.strip()
    if not inspection:
        raise ValueError("--inspection must be non-empty.")

    scope = _normalize_patterns(ledger.get("scope") or [])
    if scope and not _matches_any(rel_path, scope):
        raise ValueError(f"Path is outside ledger scope: {rel_path}")
    if rel_path in ledger["exclusions"]:
        raise ValueError(f"Path is excluded in ledger: {rel_path}")

    disk_path = root / rel_path
    if not _is_safe_file(root, disk_path):
        raise ValueError(f"File does not exist on disk inside root: {rel_path}")

    info = _inspect_disk_file(disk_path)
    if info["kind"] != "binary":
        raise ValueError(f"File is text; use record-range instead: {rel_path}")

    now = _now_iso()
    ledger["files"][rel_path] = {
        "kind": "binary",
        "size_bytes": info["size_bytes"],
        "sha256": info["sha256"],
        "inspection": inspection,
        "evidence": args.evidence.strip() if args.evidence and args.evidence.strip() else None,
        "inspected_sha256": info["sha256"],
        "inspected_size_bytes": info["size_bytes"],
        "recorded_at": now,
    }
    ledger["updated_at"] = now
    _atomic_write_json(ledger_path, ledger)

    report = _evaluate_ledger(ledger, ledger_path)
    output = {
        "path": rel_path,
        "kind": "binary",
        "size_bytes": info["size_bytes"],
        "sha256": info["sha256"],
        "binary_files_inspected": report["binary_files_inspected"],
        "binary_files_total": report["binary_files_total"],
        "source_digest": report["source_digest"],
    }
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


def cmd_exclude(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    root = Path(ledger["root"]).resolve()
    rel_path = _validate_relpath(root, args.path)

    reason = args.reason.strip()
    if not reason:
        raise ValueError("--reason must be non-empty.")

    now = _now_iso()
    ledger["files"].pop(rel_path, None)
    ledger["exclusions"][rel_path] = {
        "reason": reason,
        "recorded_at": now,
    }
    ledger["updated_at"] = now
    _atomic_write_json(ledger_path, ledger)

    report = _evaluate_ledger(ledger, ledger_path)
    print(
        json.dumps(
            {
                "excluded": rel_path,
                "reason": reason,
                "files_excluded": report["files_excluded"],
                "files_in_scope": report["files_in_scope"],
                "source_digest": report["source_digest"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def cmd_record_runtime(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    boundary = args.boundary.strip()
    evidence = args.evidence.strip()
    if not boundary or not evidence:
        raise ValueError("--boundary and --evidence must be non-empty.")

    current_source_digest = _evaluate_ledger(ledger, ledger_path)["source_digest"]
    now = _now_iso()
    ledger["runtime_boundaries"][boundary] = {
        "status": args.status,
        "evidence": evidence,
        "source_digest": current_source_digest,
        "command": args.command.strip() if args.command and args.command.strip() else None,
        "recorded_at": now,
    }
    ledger["updated_at"] = now
    _atomic_write_json(ledger_path, ledger)

    report = _evaluate_ledger(ledger, ledger_path)
    print(
        json.dumps(
            {
                "boundary": boundary,
                "status": args.status,
                "source_digest": current_source_digest,
                "runtime_boundaries": report["runtime_boundaries"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def cmd_next(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    report = _evaluate_ledger(ledger, ledger_path)
    limit = max(1, int(args.limit))
    pending_text = [
        {
            "path": item["path"],
            "uncovered_ranges": item["uncovered_ranges"],
            "total_lines": item["total_lines"],
        }
        for item in report["incomplete_text_files"][:limit]
    ]
    rt = report["runtime_boundaries"]
    plan_missing = len(report["runtime_plan"]) == 0
    review_missing = len(report["runtime_review"]) == 0
    review_stale = bool(report["runtime_review"]) and report["review_digest"] != report["source_digest"]
    print(
        json.dumps(
            {
                "coverage_complete": report["coverage_complete"],
                "runtime_ready": report["runtime_ready"],
                "source_digest": report["source_digest"],
                "next_unread_range": report["next_unread_range"],
                "pending_text_files": pending_text,
                "uninspected_binaries": report["uninspected_binaries"][:limit],
                "unaccounted_files": report["unaccounted_files"][:limit],
                "missing_files": report["missing_files"][:limit],
                "plan_missing": plan_missing,
                "review_missing": review_missing,
                "review_stale": review_stale,
                "missing_runtime_boundaries": rt["missing"][:limit],
                "unverified_runtime_boundaries": rt["unverified"][:limit],
                "stale_runtime_boundaries": rt["stale"][:limit],
                "unreviewed_runtime_boundaries": rt["unreviewed"][:limit],
                "runtime_discoveries": report["runtime_discoveries"][:limit],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    ledger_path = Path(args.ledger).resolve()
    ledger = _load_ledger(ledger_path)
    report = _evaluate_ledger(
        ledger,
        ledger_path,
        claimed_verdict=args.claimed_verdict,
        require_runtime=bool(args.require_runtime),
        claim_complete=bool(args.claim_complete),
        allow_incomplete_fail=bool(args.allow_incomplete_fail),
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["verdict_allowed"] else 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)

    p_init = sub.add_parser("init", help="Initialize a coverage ledger for a repository or directory.")
    p_init.add_argument("target_dir", help="Target directory to inventory.")
    p_init.add_argument("--ledger", required=True, help="Path to the coverage ledger JSON file.")
    p_init.add_argument("--scope", action="append", default=[], help="Optional relative path or glob pattern.")
    p_init.add_argument("--exclude", action="append", default=[], help="Relative path or glob to exclude on init.")
    p_init.add_argument("--exclude-reason", default="", help="Reason required whenever --exclude is supplied.")
    p_init.add_argument("--max-range-lines", type=int, default=DEFAULT_MAX_RANGE_LINES)
    p_init.add_argument("--include-ignored", action="store_true", help="Include git-ignored files when walking.")
    p_init.add_argument("--force", action="store_true", help="Overwrite an existing ledger file.")

    p_plan = sub.add_parser("plan-runtime", help="Register Run 1 required runtime boundaries.")
    p_plan.add_argument("--ledger", required=True)
    p_plan.add_argument("--boundary", action="append", required=True, help="Required runtime boundary name.")

    p_rev = sub.add_parser("review-runtime", help="Submit Run 3 independently reconstructed runtime boundaries.")
    p_rev.add_argument("--ledger", required=True)
    p_rev.add_argument("--boundary", action="append", required=True, help="Reconstructed runtime boundary name.")

    p_er = sub.add_parser("exclude-runtime", help="Explicitly exclude an out-of-scope runtime boundary with a justification.")
    p_er.add_argument("--ledger", required=True)
    p_er.add_argument("--boundary", required=True)
    p_er.add_argument("--reason", required=True)

    p_range = sub.add_parser("record-range", help="Record an inspected contiguous line range.")
    p_range.add_argument("--ledger", required=True)
    p_range.add_argument("--path", required=True)
    p_range.add_argument("--start", type=int, required=True)
    p_range.add_argument("--end", type=int, required=True)
    p_range.add_argument("--checked", required=True)
    p_range.add_argument("--evidence", required=True)
    p_range.add_argument("--unresolved", default="")

    p_bin = sub.add_parser("record-binary", help="Record inspection details for a binary artifact.")
    p_bin.add_argument("--ledger", required=True)
    p_bin.add_argument("--path", required=True)
    p_bin.add_argument("--inspection", required=True)
    p_bin.add_argument("--evidence", default="")

    p_exc = sub.add_parser("exclude", help="Explicitly exclude an in-scope file with a reason.")
    p_exc.add_argument("--ledger", required=True)
    p_exc.add_argument("--path", required=True)
    p_exc.add_argument("--reason", required=True)

    p_rt = sub.add_parser("record-runtime", help="Record Run 2 execution evidence for a runtime boundary.")
    p_rt.add_argument("--ledger", required=True)
    p_rt.add_argument("--boundary", required=True)
    p_rt.add_argument("--status", choices=RUNTIME_STATUSES, required=True)
    p_rt.add_argument("--evidence", required=True)
    p_rt.add_argument("--command", default="")

    p_next = sub.add_parser("next", help="Show the next unread file/range or pending runtime boundaries.")
    p_next.add_argument("--ledger", required=True)
    p_next.add_argument("--limit", type=int, default=5)

    p_ver = sub.add_parser("verify", help="Reconcile coverage and 3-run runtime boundaries against disk.")
    p_ver.add_argument("--ledger", required=True)
    p_ver.add_argument("--claimed-verdict", choices=VERDICTS, default=None)
    p_ver.add_argument("--require-runtime", action="store_true")
    p_ver.add_argument("--claim-complete", action="store_true")
    p_ver.add_argument("--allow-incomplete-fail", action="store_true")

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    handlers = {
        "init": cmd_init,
        "plan-runtime": cmd_plan_runtime,
        "review-runtime": cmd_review_runtime,
        "exclude-runtime": cmd_exclude_runtime,
        "record-range": cmd_record_range,
        "record-binary": cmd_record_binary,
        "exclude": cmd_exclude,
        "record-runtime": cmd_record_runtime,
        "next": cmd_next,
        "verify": cmd_verify,
    }
    return handlers[args.action](args)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, TypeError, ValueError, OSError, json.JSONDecodeError) as error:
        sys.exit(f"Audit coverage error: {error}")
