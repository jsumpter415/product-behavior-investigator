"""Automated tests for Product Behavior Investigator plugin manifest and forensic scripts."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "product-behavior-investigator" / "scripts"


def test_plugin_manifest_and_assets() -> None:
    manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "product-behavior-investigator"
    assert manifest["version"] == "1.1.3"
    assert manifest.get("repository") == "https://github.com/jsumpter415/product-behavior-investigator"
    assert len(manifest["suggestedPrompts"]) == 3
    assert (ROOT / manifest["logo"]).is_file()
    for agent_name in ("product-behavior-investigator.md", "trace-correlator.md", "client-state-tracer.md"):
        assert (ROOT / "agents" / agent_name).is_file()
    primary_agent = (ROOT / "agents" / "product-behavior-investigator.md").read_text(encoding="utf-8")
    assert "\ntools:\n" not in primary_agent
    assert "view_file" not in primary_agent
    assert "references/pre-publish-audit.md" in primary_agent
    assert "scripts/audit_coverage.py" in primary_agent
    skill_md = (ROOT / "skills" / "product-behavior-investigator" / "SKILL.md").read_text(encoding="utf-8")
    assert "already-consumed state" in skill_md
    assert "Use the evidence review in the complex investigation workflow." in skill_md
    assert "references/pre-publish-audit.md" in skill_md
    assert "scripts/audit_coverage.py" in skill_md
    assert "Anti-Rubber-Stamp Verdict Rule" in skill_md
    pre_publish_md = (
        ROOT / "skills" / "product-behavior-investigator" / "references" / "pre-publish-audit.md"
    )
    assert pre_publish_md.is_file()
    assert "scripts/audit_coverage.py" in pre_publish_md.read_text(encoding="utf-8")
    audit_lessons_md = (
        ROOT / "skills" / "product-behavior-investigator" / "references" / "audit-lessons.md"
    )
    assert audit_lessons_md.is_file()
    assert "scripts/audit_coverage.py" in audit_lessons_md.read_text(encoding="utf-8")
    assert (SCRIPTS / "audit_coverage.py").is_file()
    complex_md = (
        ROOT / "skills" / "product-behavior-investigator" / "references" / "complex-investigations.md"
    ).read_text(encoding="utf-8")
    assert "trace reachability in both directions" in complex_md
    assert "typed log-join traces" in complex_md


def test_evaluate_validate_and_version_fingerprint() -> None:
    val = json.loads(
        subprocess.check_output([sys.executable, str(SCRIPTS / "evaluate.py"), "validate"], text=True)
    )
    assert val["cases"] >= 11
    ver = json.loads(
        subprocess.check_output([sys.executable, str(SCRIPTS / "evaluate.py"), "version"], text=True)
    )
    assert len(ver["version"]) == 16
    assert len(ver["instructions_version"]) == 16
    assert len(ver["helpers_version"]) == 16
    assert len(ver["bank_version"]) == 16
    assert "skills/product-behavior-investigator/scripts/audit_coverage.py" in ver["files"]
    assert "skills/product-behavior-investigator/scripts/correlate_traces.py" in ver["files"]
    assert "skills/product-behavior-investigator/scripts/checkout_snapshot.py" in ver["files"]
    assert "skills/product-behavior-investigator/references/pre-publish-audit.md" in ver["files"]
    assert "skills/product-behavior-investigator/references/audit-lessons.md" in ver["files"]


def test_evaluate_custom_bank_and_subject_filter(tmp_path: Path) -> None:
    custom_bank = tmp_path / "sealed.json"
    custom_bank.write_text(
        json.dumps(
            [
                {
                    "id": "sealed-01",
                    "tier": 2,
                    "title": "Typed ID collision control",
                    "symptom": "Submit fails with 502; edge request_id matches unrelated api trace_id.",
                    "evidence": [
                        "edge: request_id=abc status=502",
                        "api: trace_id=abc status=200",
                        "client: no retry emitted",
                    ],
                    "key": {
                        "cause": "Edge 502 is unjoined to API 200",
                        "evidence": "Separate request_id vs trace_id",
                        "discriminator": "Request matching API request_id or traceparent",
                        "correction": "Hold fix until exact attempt is joined",
                        "verification": "Correlate by typed ID on next reproduction",
                    },
                }
            ]
        ),
        encoding="utf-8",
    )

    val = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "evaluate.py"), "--bank", str(custom_bank), "validate"],
            text=True,
        )
    )
    assert val["cases"] == 1
    assert len(val["bank_version"]) == 16

    packet = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "evaluate.py"), "--bank", str(custom_bank), "packet", "sealed-01"],
            text=True,
        )
    )
    assert "key" not in packet
    assert packet["id"] == "sealed-01"

    assessment = {
        "assessor": "reviewer",
        "subject": "antigravity-test",
        "ratings": {k: {"met": True, "basis": "verified"} for k in ("cause", "evidence", "discriminator", "correction", "verification")},
        "critical": {},
    }
    graded = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "evaluate.py"), "--bank", str(custom_bank), "grade", "sealed-01"],
            input=json.dumps(assessment),
            text=True,
        )
    )
    assert graded["passed"] is True
    assert graded["helpers_version"]
    assert graded["bank_version"] == val["bank_version"]

    # Subject filter keeps different subjects isolated.
    nxt_other = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                str(SCRIPTS / "evaluate.py"),
                "--bank",
                str(custom_bank),
                "next",
                "--subject",
                "other-model",
            ],
            input=json.dumps([graded]),
            text=True,
        )
    )
    assert nxt_other["earned_tier"] == 0
    assert nxt_other["primary"] == "sealed-01"

    nxt_same = json.loads(
        subprocess.check_output(
            [
                sys.executable,
                str(SCRIPTS / "evaluate.py"),
                "--bank",
                str(custom_bank),
                "next",
                "--subject",
                "antigravity-test",
            ],
            input=json.dumps([graded]),
            text=True,
        )
    )
    assert nxt_same["earned_tier"] == 2
    assert nxt_same["status"] == "top tier on this suite"


def test_checkout_snapshot_and_correlate_traces(tmp_path: Path) -> None:
    snap = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "checkout_snapshot.py"), str(tmp_path)], text=True
        )
    )
    assert snap["is_git_repo"] is False

    edge = tmp_path / "edge.jsonl"
    api = tmp_path / "api.jsonl"
    edge.write_text(
        json.dumps({"x-request-id": "r1", "status": 502, "revision": "P61", "timestamp": "2026-11-28T01:00:02Z"})
        + "\n"
        + json.dumps({"status": 504, "timestamp": "2026-11-28T01:00:03Z"})
        + "\n",
        encoding="utf-8",
    )
    api.write_text(
        json.dumps({"request_id": "r1", "status": 429, "revision": "P61", "timestamp": "2026-11-28T01:00:01Z"}) + "\n",
        encoding="utf-8",
    )

    joined = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "correlate_traces.py"), str(edge), str(api)], text=True
        )
    )
    assert joined["joined_attempts"]["r1"]["cross_layer_correlated"] is True
    assert joined["joined_attempts"]["r1"]["revisions"] == ["P61"]
    assert joined["joined_attempts"]["r1"]["revisions_by_layer"] == {"api": ["P61"], "edge": ["P61"]}
    assert joined["joined_attempts"]["r1"]["id_type"] == "request_id"
    assert joined["unmatched_count"] == 1


def test_checkout_snapshot_preserves_first_character_of_dirty_path(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.check_call(["git", "-C", str(repo), "init", "-q"])
    subprocess.check_call(["git", "-C", str(repo), "config", "user.email", "test@example.com"])
    subprocess.check_call(["git", "-C", str(repo), "config", "user.name", "Test User"])
    tracked = repo / "tracked.txt"
    tracked.write_text("v1\n", encoding="utf-8")
    subprocess.check_call(["git", "-C", str(repo), "add", "tracked.txt"])
    subprocess.check_call(["git", "-C", str(repo), "commit", "-q", "-m", "init"])
    tracked.write_text("v2\n", encoding="utf-8")

    snap = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "checkout_snapshot.py"), str(repo)], text=True
        )
    )
    assert snap["is_git_repo"] is True
    assert snap["is_dirty"] is True
    assert snap["dirty_paths"] == ["tracked.txt"]
    assert snap["dirty_counts"] == {"staged": 0, "unstaged": 1, "untracked": 0}
    assert snap["upstream"] is None
    assert snap["ahead"] is None
    assert snap["behind"] is None
    assert len(snap["publish_sync_warnings"]) == 2


def test_checkout_snapshot_reports_upstream_ahead_behind_and_untracked(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    local = tmp_path / "local"
    subprocess.check_call(["git", "init", "--bare", "-q", str(remote)])
    subprocess.check_call(["git", "clone", "-q", str(remote), str(seed)])
    subprocess.check_call(["git", "-C", str(seed), "config", "user.email", "test@example.com"])
    subprocess.check_call(["git", "-C", str(seed), "config", "user.name", "Test User"])
    (seed / "README.md").write_text("v1\n", encoding="utf-8")
    subprocess.check_call(["git", "-C", str(seed), "add", "README.md"])
    subprocess.check_call(["git", "-C", str(seed), "commit", "-q", "-m", "init"])
    subprocess.check_call(["git", "-C", str(seed), "push", "-q", "origin", "HEAD"])

    subprocess.check_call(["git", "clone", "-q", str(remote), str(local)])
    subprocess.check_call(["git", "-C", str(local), "config", "user.email", "test@example.com"])
    subprocess.check_call(["git", "-C", str(local), "config", "user.name", "Test User"])
    (local / "local.txt").write_text("ahead\n", encoding="utf-8")
    subprocess.check_call(["git", "-C", str(local), "add", "local.txt"])
    subprocess.check_call(["git", "-C", str(local), "commit", "-q", "-m", "local unpushed"])
    (local / "untracked.txt").write_text("scratch\n", encoding="utf-8")

    snap = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "checkout_snapshot.py"), str(local)], text=True
        )
    )
    assert snap["is_git_repo"] is True
    assert snap["is_dirty"] is True
    assert snap["dirty_counts"] == {"staged": 0, "unstaged": 0, "untracked": 1}
    assert snap["upstream"].startswith("origin/")
    assert snap["ahead"] == 1
    assert snap["behind"] == 0
    assert any("ahead of" in w for w in snap["publish_sync_warnings"])
    assert any("uncommitted changes" in w for w in snap["publish_sync_warnings"])


def test_correlate_traces_typed_ids_traceparent_provenance_and_sorting(tmp_path: Path) -> None:
    trace_file = tmp_path / "mixed.json"
    trace_file.write_text(
        json.dumps(
            [
                {"request_id": "same", "layer": "edge", "revision": "edge-r2", "timestamp": "19"},
                {"trace_id": "same", "layer": "api", "revision": "api-r1", "timestamp": "2"},
                {
                    "headers": {
                        "traceparent": "00-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-bbbbbbbbbbbbbbbb-01"
                    },
                    "layer": "worker",
                    "revision": "worker-r3",
                    "timestamp": "19",
                },
                {
                    "headers": {
                        "traceparent": "00-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa-cccccccccccccccc-01"
                    },
                    "layer": "api",
                    "revision": "api-r1",
                    "timestamp": "2",
                },
                {"request_id": "solo", "layer": "web", "_source": "supplied", "_line": 99},
            ]
        ),
        encoding="utf-8",
    )

    joined = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "correlate_traces.py"), str(trace_file)], text=True
        )
    )

    # Same text across request_id and trace_id must never falsely correlate.
    assert "same" not in joined["joined_attempts"]
    assert joined["joined_attempts"]["request_id:same"]["cross_layer_correlated"] is False
    assert joined["joined_attempts"]["trace_id:same"]["cross_layer_correlated"] is False
    assert len(joined["ambiguous_collisions"]) == 1
    assert joined["ambiguous_collisions"][0]["value"] == "same"
    assert joined["ambiguous_collisions"][0]["types"] == ["request_id", "trace_id"]

    # Valid W3C traceparent joins across layers, distinguishes sibling spans, and sorts numerically.
    tp = joined["joined_attempts"]["aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"]
    assert tp["id_type"] == "trace_id"
    assert tp["cross_layer_correlated"] is True
    assert tp["join_status"] == "same_trace_multiple_spans"
    assert tp["spans"] == ["bbbbbbbbbbbbbbbb", "cccccccccccccccc"]
    assert [ev["timestamp"] for ev in tp["events"]] == ["2", "19"]
    assert tp["revisions_by_layer"] == {"api": ["api-r1"], "worker": ["worker-r3"]}
    assert tp["same_layer_revision_conflicts"] == []

    # Parser-owned provenance cannot be spoofed by input _source/_line fields.
    solo_event = joined["joined_attempts"]["solo"]["events"][0]
    assert solo_event["source"] == "mixed.json:5"
    assert joined["unmatched_count"] == 0


def test_correlate_traces_har_header_conflict_and_unsupported_otlp(tmp_path: Path) -> None:
    har_file = tmp_path / "browser.har"
    har_file.write_text(
        json.dumps(
            {
                "log": {
                    "entries": [
                        {
                            "startedDateTime": "2026-12-01T10:00:00Z",
                            "time": 42,
                            "request": {
                                "method": "POST",
                                "url": "https://example.test/api/save",
                                "headers": [{"name": "X-Request-ID", "value": "req-a"}],
                            },
                            "response": {
                                "status": 502,
                                "headers": [{"name": "X-Request-ID", "value": "req-b"}],
                            },
                        }
                    ]
                }
            }
        ),
        encoding="utf-8",
    )
    api_file = tmp_path / "api.jsonl"
    api_file.write_text(
        json.dumps({"request_id": "req-a", "layer": "api", "revision": "r1"})
        + "\n"
        + json.dumps({"request_id": "req-a", "layer": "api", "revision": "r2"})
        + "\n",
        encoding="utf-8",
    )
    otlp_file = tmp_path / "otlp.json"
    otlp_file.write_text(json.dumps({"resourceSpans": [{"scopeSpans": []}]}), encoding="utf-8")

    joined = json.loads(
        subprocess.check_output(
            [sys.executable, str(SCRIPTS / "correlate_traces.py"), str(har_file), str(api_file), str(otlp_file)],
            text=True,
        )
    )
    attempt = joined["joined_attempts"]["req-a"]
    assert attempt["join_status"] == "header_conflict"
    assert attempt["cross_layer_correlated"] is False
    assert attempt["same_layer_revision_conflicts"] == ["api"]
    assert joined["unsupported_record_count"] == 1


def _run_coverage(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPTS / "audit_coverage.py"), *args],
        capture_output=True,
        text=True,
        check=check,
    )


def test_audit_coverage_enforces_complete_files_lines_binaries_and_runtime(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.check_call(["git", "-C", str(repo), "init", "-q"])
    subprocess.check_call(["git", "-C", str(repo), "config", "user.email", "test@example.com"])
    subprocess.check_call(["git", "-C", str(repo), "config", "user.name", "Test User"])

    main_file = repo / "app.py"
    main_file.write_text("\n".join(f"line_{i} = {i}" for i in range(1, 9)) + "\n", encoding="utf-8")
    spaced_file = repo / "docs" / "my notes.md"
    spaced_file.parent.mkdir(parents=True)
    spaced_file.write_text("# Title\nBody\n", encoding="utf-8")
    empty_file = repo / "empty.txt"
    empty_file.write_text("", encoding="utf-8")
    bin_file = repo / "sample.bin"
    bin_file.write_bytes(b"\x00\x01\x02VERNIER\xff")
    skip_file = repo / "vendor.txt"
    skip_file.write_text("generated\n", encoding="utf-8")
    subprocess.check_call(["git", "-C", str(repo), "add", "."])
    subprocess.check_call(["git", "-C", str(repo), "commit", "-q", "-m", "init"])

    ledger = tmp_path / "coverage.json"
    init_res = json.loads(_run_coverage("init", str(repo), "--ledger", str(ledger)).stdout)
    assert init_res["files_in_scope"] == 5
    assert init_res["text_files_total"] == 4
    assert init_res["binary_files_total"] == 1
    assert init_res["lines_in_scope"] == 11
    assert init_res["coverage_complete"] is False

    # PASS is blocked initially; PARTIAL is allowed with next_unread_range.
    pass_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False)
    assert pass_proc.returncode == 2
    pass_report = json.loads(pass_proc.stdout)
    assert pass_report["verdict_allowed"] is False

    partial_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PARTIAL", "--require-runtime", check=False)
    assert partial_proc.returncode == 0
    partial_report = json.loads(partial_proc.stdout)
    assert partial_report["verdict_allowed"] is True
    assert partial_report["next_unread_range"]["path"] == "app.py"

    # Partial ranges leaving a gap 4..5.
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "app.py", "--start", "1", "--end", "3", "--checked", "imports", "--evidence", "ok")
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "app.py", "--start", "6", "--end", "8", "--checked", "footer", "--evidence", "ok")
    gap_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", check=False)
    assert gap_proc.returncode == 2
    gap_report = json.loads(gap_proc.stdout)
    assert gap_report["next_unread_range"]["path"] == "app.py"
    assert gap_report["next_unread_range"]["start_line"] == 4
    assert gap_report["next_unread_range"]["end_line"] == 5

    # Complete app.py with overlapping range (3..6) to verify deduplicated line counting.
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "app.py", "--start", "3", "--end", "6", "--checked", "middle", "--evidence", "ok")
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "docs/my notes.md", "--start", "1", "--end", "2", "--checked", "doc", "--evidence", "matches")
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "empty.txt", "--start", "0", "--end", "0", "--checked", "empty", "--evidence", "0 lines")
    _run_coverage("record-binary", "--ledger", str(ledger), "--path", "sample.bin", "--inspection", "header check", "--evidence", "magic verified")
    _run_coverage("exclude", "--ledger", str(ledger), "--path", "vendor.txt", "--reason", "Generated test fixture outside runtime path")

    # Still blocked when --require-runtime is active and no verified runtime boundary exists.
    no_rt_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False)
    assert no_rt_proc.returncode == 2
    no_rt_report = json.loads(no_rt_proc.stdout)
    assert no_rt_report["coverage_complete"] is True
    assert no_rt_report["runtime_ready"] is False

    _run_coverage("plan-runtime", "--ledger", str(ledger), "--boundary", "unit_tests")
    _run_coverage("record-runtime", "--ledger", str(ledger), "--boundary", "unit_tests", "--status", "verified", "--evidence", "pytest passed")
    _run_coverage("review-runtime", "--ledger", str(ledger), "--boundary", "unit_tests")
    ok_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False)
    assert ok_proc.returncode == 0
    ok_report = json.loads(ok_proc.stdout)
    assert ok_report["coverage_complete"] is True
    assert ok_report["verdict_allowed"] is True
    assert ok_report["lines_in_scope"] == 10
    assert ok_report["lines_reviewed"] == 10
    assert ok_report["line_coverage_pct"] == 100.0
    assert ok_report["files_excluded"] == 1
    assert len(ok_report["ledger_digest"]) == 16


def test_audit_coverage_reopens_stale_edits_new_files_and_binary_drift(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.check_call(["git", "-C", str(repo), "init", "-q"])
    target = repo / "svc.py"
    target.write_text("a = 1\nb = 2\nc = 3\n", encoding="utf-8")
    blob = repo / "artifact.bin"
    blob.write_bytes(b"\x00\x10\x20")

    ledger = tmp_path / "ledger.json"
    _run_coverage("init", str(repo), "--ledger", str(ledger))
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "svc.py", "--start", "1", "--end", "3", "--checked", "all", "--evidence", "verified")
    _run_coverage("record-binary", "--ledger", str(ledger), "--path", "artifact.bin", "--inspection", "sha check", "--evidence", "ok")
    _run_coverage("plan-runtime", "--ledger", str(ledger), "--boundary", "cli")
    _run_coverage("record-runtime", "--ledger", str(ledger), "--boundary", "cli", "--status", "verified", "--evidence", "ran ok")
    _run_coverage("review-runtime", "--ledger", str(ledger), "--boundary", "cli")
    assert _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False).returncode == 0

    # Edit line 2 in place (same total line count) -> reopens stale range.
    target.write_text("a = 1\nb = 999\nc = 3\n", encoding="utf-8")
    stale_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False)
    assert stale_proc.returncode == 2
    stale_report = json.loads(stale_proc.stdout)
    assert stale_report["stale_ranges"]
    assert stale_report["next_unread_range"] == {"path": "svc.py", "start_line": 1, "end_line": 3, "total_lines": 3}

    # Re-record edited range -> heals staleness.
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "svc.py", "--start", "1", "--end", "3", "--checked", "re-read", "--evidence", "updated b=999")
    assert _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", check=False).returncode == 2
    _run_coverage("record-runtime", "--ledger", str(ledger), "--boundary", "cli", "--status", "verified", "--evidence", "reran updated CLI")
    _run_coverage("review-runtime", "--ledger", str(ledger), "--boundary", "cli")
    assert _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False).returncode == 0

    # Append 2 new lines -> only lines 4..5 are uncovered.
    target.write_text("a = 1\nb = 999\nc = 3\nd = 4\ne = 5\n", encoding="utf-8")
    appended_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False)
    assert appended_proc.returncode == 2
    appended_report = json.loads(appended_proc.stdout)
    assert appended_report["next_unread_range"] == {"path": "svc.py", "start_line": 4, "end_line": 5, "total_lines": 5}
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "svc.py", "--start", "4", "--end", "5", "--checked", "tail", "--evidence", "ok")

    # New untracked file on disk -> flagged in unaccounted_files.
    new_file = repo / "extra.py"
    new_file.write_text("x = 1\n", encoding="utf-8")
    untracked_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False)
    assert untracked_proc.returncode == 2
    assert json.loads(untracked_proc.stdout)["unaccounted_files"] == ["extra.py"]
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "extra.py", "--start", "1", "--end", "1", "--checked", "new file", "--evidence", "ok")

    # Binary drift -> flagged in uninspected_binaries.
    blob.write_bytes(b"\x00\x10\x99")
    bin_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False)
    assert bin_proc.returncode == 2
    bin_report = json.loads(bin_proc.stdout)
    assert bin_report["uninspected_binaries"][0]["reason"] == "binary_changed"


def test_audit_coverage_rejects_tampering_oversized_ranges_and_supports_scoped_non_git(tmp_path: Path) -> None:
    proj = tmp_path / "plain_dir"
    (proj / "src").mkdir(parents=True)
    (proj / "other").mkdir(parents=True)
    (proj / "src" / "main.txt").write_text("1\n2\n3\n4\n5\n", encoding="utf-8")
    (proj / "other" / "ignored.txt").write_text("skip\n", encoding="utf-8")

    # Store ledger inside target_dir to ensure self-exclusion works.
    ledger = proj / ".audit-ledger.json"
    init_report = json.loads(
        _run_coverage("init", str(proj), "--ledger", str(ledger), "--scope", "src", "--max-range-lines", "3").stdout
    )
    assert init_report["files_in_scope"] == 1
    assert init_report["unaccounted_files"] == []

    # Reject oversized range (> max_range_lines=3), out-of-bounds, blank evidence, and path traversal.
    assert _run_coverage("record-range", "--ledger", str(ledger), "--path", "src/main.txt", "--start", "1", "--end", "4", "--checked", "c", "--evidence", "e", check=False).returncode != 0
    assert _run_coverage("record-range", "--ledger", str(ledger), "--path", "src/main.txt", "--start", "4", "--end", "6", "--checked", "c", "--evidence", "e", check=False).returncode != 0
    assert _run_coverage("record-range", "--ledger", str(ledger), "--path", "src/main.txt", "--start", "1", "--end", "3", "--checked", "c", "--evidence", "   ", check=False).returncode != 0
    assert _run_coverage("record-range", "--ledger", str(ledger), "--path", "../escape.txt", "--start", "1", "--end", "1", "--checked", "c", "--evidence", "e", check=False).returncode != 0
    assert _run_coverage("exclude", "--ledger", str(ledger), "--path", "src/main.txt", "--reason", "  ", check=False).returncode != 0

    _run_coverage("record-range", "--ledger", str(ledger), "--path", "src/main.txt", "--start", "1", "--end", "3", "--checked", "part1", "--evidence", "ok")
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "src/main.txt", "--start", "4", "--end", "5", "--checked", "part2", "--evidence", "ok")

    # Unverified runtime boundary blocks PASS even when file coverage is 100%.
    _run_coverage("plan-runtime", "--ledger", str(ledger), "--boundary", "ui_mobile")
    _run_coverage("record-runtime", "--ledger", str(ledger), "--boundary", "ui_mobile", "--status", "unverified", "--evidence", "not run")
    rt_block = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", check=False)
    assert rt_block.returncode == 2

    _run_coverage("record-runtime", "--ledger", str(ledger), "--boundary", "ui_mobile", "--status", "verified", "--evidence", "375x812 ok")
    _run_coverage("review-runtime", "--ledger", str(ledger), "--boundary", "ui_mobile")
    assert _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False).returncode == 0

    # Tampering with range_sha256 in the ledger JSON must fail verification.
    tampered = json.loads(ledger.read_text(encoding="utf-8"))
    tampered["files"]["src/main.txt"]["ranges"][0]["range_sha256"] = "0" * 64
    ledger.write_text(json.dumps(tampered), encoding="utf-8")
    tamper_proc = _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False)
    assert tamper_proc.returncode == 2
    assert json.loads(tamper_proc.stdout)["coverage_complete"] is False


def test_runtime_plan_and_late_discoveries(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("def ingest(): pass\ndef export(): pass\n")
    ledger = tmp_path / "audit.json"

    def run(action, *args, expected=0):
        result = _run_coverage(action, "--ledger", str(ledger), *args, check=False)
        assert result.returncode == expected, result.stderr or result.stdout
        return json.loads(result.stdout)

    run("init", str(tmp_path))
    plan = ["--boundary", "ingest", "--boundary", "export"]
    run("plan-runtime", *plan)
    run("record-range", "--path", "app.py", "--start", "1", "--end", "2",
        "--checked", "both functions", "--evidence", "fixture")
    run("record-runtime", "--boundary", "ingest", "--status", "verified", "--evidence", "imported")
    run("review-runtime", "--boundary", "ingest")
    verdict = ["--claimed-verdict", "PASS"]
    assert run("verify", *verdict, expected=2)["runtime_boundaries"]["unverified"] == ["export"]
    run("record-runtime", "--boundary", "export", "--status", "not_applicable", "--evidence", "skipped")
    run("verify", "--claimed-verdict", "PARTIAL", "--claim-complete", expected=2)
    run("record-runtime", "--boundary", "export", "--status", "verified", "--evidence", "downloaded")
    run("verify", *verdict, expected=2)
    run("review-runtime", *plan, "--boundary", "retry")
    run("review-runtime", *plan)
    assert run("verify", *verdict, expected=2)["runtime_discoveries"] == ["retry"]
    run("record-runtime", "--boundary", "retry", "--status", "verified", "--evidence", "recovered")
    run("review-runtime", *plan, "--boundary", "retry")
    assert run("verify", *verdict)["runtime_ready"]


def test_runtime_verdict_matrix(tmp_path: Path, monkeypatch) -> None:
    """Cross plan and review coverage with independent evidence states for three handoffs."""
    from itertools import product

    monkeypatch.syspath_prepend(str(SCRIPTS))
    import audit_coverage as coverage

    ledger_path = tmp_path / "ledger.json"
    (tmp_path / "flow.txt").write_text("ingest -> transform -> export\n")
    _run_coverage("init", str(tmp_path), "--ledger", str(ledger_path))
    _run_coverage("record-range", "--ledger", str(ledger_path), "--path", "flow.txt",
                  "--start", "1", "--end", "1", "--checked", "flow", "--evidence", "fixture")
    ledger = json.loads(ledger_path.read_text())
    # Hold file discovery constant while varying the runtime evidence.
    monkeypatch.setattr(coverage, "discover_files", lambda *args, **kwargs: ["flow.txt"])
    digest = coverage._evaluate_ledger(ledger, ledger_path)["source_digest"]
    names = ["ingest", "transform", "export"]
    states = ["missing", "unverified", "not_applicable", "stale", "verified"]
    reviews = ["missing", "omitted", "stale", "current"]
    for size, review, results in product([0, 2, 3], reviews, product(states, repeat=3)):
        ledger["runtime_plan"] = names[:size]
        ledger["runtime_review"] = names[1:] if review == "omitted" else names
        if review == "missing":
            ledger["runtime_review"] = []
        ledger["review_digest"] = "old" if review == "stale" else digest
        ledger["runtime_boundaries"] = {
            name: {
                "status": "verified" if state == "stale" else state,
                "source_digest": "old" if state == "stale" else digest,
                "evidence": "fixture",
            }
            for name, state in zip(names, results) if state != "missing"
        }
        report = coverage._evaluate_ledger(ledger, ledger_path, claimed_verdict="PASS")
        expected = size > 0 and review == "current" and results == ("verified",) * 3
        assert report["verdict_allowed"] == expected, (size, review, results)


def test_audit_coverage_enforces_exclusion_justifications_and_waiver_blocking(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "app.py").write_text("def run():\n    return 0\n", encoding="utf-8")
    (proj / "scratch.tmp").write_text("temp\n", encoding="utf-8")

    # init --exclude without --exclude-reason must fail.
    bad_ledger = tmp_path / "bad.json"
    assert _run_coverage("init", str(proj), "--ledger", str(bad_ledger), "--exclude", "*.tmp", "--exclude-reason", "   ", check=False).returncode != 0

    ledger = tmp_path / "ledger.json"
    _run_coverage("init", str(proj), "--ledger", str(ledger))
    assert _run_coverage("exclude", "--ledger", str(ledger), "--path", "scratch.tmp", "--reason", "   ", check=False).returncode != 0
    _run_coverage("exclude", "--ledger", str(ledger), "--path", "scratch.tmp", "--reason", "Scratch artifact not shipped")

    # next reports plan_missing and review_missing initially.
    nxt = json.loads(_run_coverage("next", "--ledger", str(ledger)).stdout)
    assert nxt["plan_missing"] is True
    assert nxt["review_missing"] is True

    _run_coverage("plan-runtime", "--ledger", str(ledger), "--boundary", "cli_run")
    _run_coverage("record-range", "--ledger", str(ledger), "--path", "app.py", "--start", "1", "--end", "2", "--checked", "run", "--evidence", "ok")

    # exclude-runtime rejects blank reason and rejects waiving a required planned boundary.
    assert _run_coverage("exclude-runtime", "--ledger", str(ledger), "--boundary", "unused_hook", "--reason", "   ", check=False).returncode != 0
    assert _run_coverage("exclude-runtime", "--ledger", str(ledger), "--boundary", "cli_run", "--reason", "try waive", check=False).returncode != 0
    exc_res = json.loads(_run_coverage("exclude-runtime", "--ledger", str(ledger), "--boundary", "unused_hook", "--reason", "Not shipped in this target").stdout)
    assert exc_res["runtime_exclusions"] == {"unused_hook": "Not shipped in this target"}

    _run_coverage("record-runtime", "--ledger", str(ledger), "--boundary", "cli_run", "--status", "verified", "--evidence", "exited 0", "--command", "python3 app.py")
    _run_coverage("review-runtime", "--ledger", str(ledger), "--boundary", "cli_run")
    ok_report = json.loads(_run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime").stdout)
    assert ok_report["verdict_allowed"] is True
    assert ok_report["runtime_exclusions"] == {"unused_hook": "Not shipped in this target"}

    # Tampering exclusion reason or runtime_exclusion reason to blank blocks PASS.
    tampered = json.loads(ledger.read_text(encoding="utf-8"))
    tampered["exclusions"]["scratch.tmp"]["reason"] = ""
    ledger.write_text(json.dumps(tampered), encoding="utf-8")
    assert _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False).returncode == 2

    tampered["exclusions"]["scratch.tmp"]["reason"] = "Scratch artifact not shipped"
    tampered["runtime_exclusions"]["unused_hook"]["reason"] = ""
    ledger.write_text(json.dumps(tampered), encoding="utf-8")
    assert _run_coverage("verify", "--ledger", str(ledger), "--claimed-verdict", "PASS", "--require-runtime", check=False).returncode == 2
