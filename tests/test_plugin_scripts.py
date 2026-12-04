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
    assert manifest["version"] == "1.1.2"
    assert manifest.get("repository") == "https://github.com/jsumpter415/product-behavior-investigator"
    assert len(manifest["suggestedPrompts"]) == 3
    assert (ROOT / manifest["logo"]).is_file()
    for agent_name in ("product-behavior-investigator.md", "trace-correlator.md", "client-state-tracer.md"):
        assert (ROOT / "agents" / agent_name).is_file()
    primary_agent = (ROOT / "agents" / "product-behavior-investigator.md").read_text(encoding="utf-8")
    assert "\ntools:\n" not in primary_agent
    assert "view_file" not in primary_agent
    skill_md = (ROOT / "skills" / "product-behavior-investigator" / "SKILL.md").read_text(encoding="utf-8")
    assert "already-consumed state" in skill_md
    assert "Use the evidence review in the complex investigation workflow." in skill_md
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
    assert "skills/product-behavior-investigator/scripts/correlate_traces.py" in ver["files"]
    assert "skills/product-behavior-investigator/scripts/checkout_snapshot.py" in ver["files"]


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
