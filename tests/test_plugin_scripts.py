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
    assert manifest["version"] == "1.1.0"
    assert len(manifest["suggestedPrompts"]) == 3
    assert (ROOT / manifest["logo"]).is_file()
    for agent_name in ("product-behavior-investigator.md", "trace-correlator.md", "client-state-tracer.md"):
        assert (ROOT / "agents" / agent_name).is_file()


def test_evaluate_validate_and_version_fingerprint() -> None:
    val = json.loads(
        subprocess.check_output([sys.executable, str(SCRIPTS / "evaluate.py"), "validate"], text=True)
    )
    assert val["cases"] >= 11
    ver = json.loads(
        subprocess.check_output([sys.executable, str(SCRIPTS / "evaluate.py"), "version"], text=True)
    )
    assert len(ver["version"]) == 16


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
    assert joined["unmatched_count"] == 1
