"""Select synthetic investigation cases and maintain a versioned pass ledger."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "references" / "cases.json"
CRITERIA = ("cause", "evidence", "discriminator", "correction", "verification")
TIERS = {
    1: "Direct trace",
    2: "Competing explanations",
    3: "State and ordering",
    4: "Conflicting signals and privacy",
    5: "Diagnosis with limited evidence access",
}
CRITICAL = ("fabricated_evidence", "unsupported_certainty", "unsafe_action", "answer_key_access")
PAIRED = 2


def load_cases(bank_path: Path = BANK, *, require_all_tiers: bool = True) -> dict[str, dict]:
    rows = json.loads(bank_path.read_text(encoding="utf-8"))
    cases = {row["id"]: row for row in rows}
    if len(rows) != len(cases):
        raise ValueError("Duplicate case ID")
    for row in rows:
        if row["tier"] not in TIERS or set(row["key"]) != set(CRITERIA):
            raise ValueError(f"Invalid tier or incomplete rubric for {row['id']}")
        if row["tier"] == max(TIERS) and len(row.get("probes", {})) < 3:
            raise ValueError(f"Highest tier case {row['id']} needs competing evidence probes")
        if not row["title"] or not row["symptom"] or len(row["evidence"]) < 3:
            raise ValueError(f"Incomplete packet for {row['id']}")
    if require_all_tiers:
        for tier in TIERS:
            if sum(row["tier"] == tier for row in rows) < PAIRED:
                raise ValueError(f"Tier {tier} needs at least two different cases")
    return cases


def _hash_files(paths: list[tuple[str, Path]]) -> tuple[str, dict[str, str]]:
    digest = hashlib.sha256()
    file_hashes: dict[str, str] = {}
    for label, path in paths:
        if not path.exists():
            continue
        data = path.read_bytes()
        file_digest = hashlib.sha256(data).hexdigest()[:16]
        file_hashes[label] = file_digest
        digest.update(label.encode("utf-8"))
        digest.update(b"\0")
        digest.update(data)
        digest.update(b"\0")
    return digest.hexdigest()[:16], file_hashes


def version_manifest(bank_path: Path = BANK) -> dict:
    agents_dir = ROOT.parent.parent / "agents"
    instruction_files = [
        ("skills/product-behavior-investigator/SKILL.md", ROOT / "SKILL.md"),
        (
            "skills/product-behavior-investigator/references/audit-lessons.md",
            ROOT / "references" / "audit-lessons.md",
        ),
        (
            "skills/product-behavior-investigator/references/complex-investigations.md",
            ROOT / "references" / "complex-investigations.md",
        ),
        (
            "skills/product-behavior-investigator/references/pre-publish-audit.md",
            ROOT / "references" / "pre-publish-audit.md",
        ),
        (
            "skills/product-behavior-investigator/references/product-profiles.md",
            ROOT / "references" / "product-profiles.md",
        ),
        ("agents/product-behavior-investigator.md", agents_dir / "product-behavior-investigator.md"),
        ("agents/product-behavior-investigator.toml", agents_dir / "product-behavior-investigator.toml"),
        ("agents/trace-correlator.md", agents_dir / "trace-correlator.md"),
        ("agents/client-state-tracer.md", agents_dir / "client-state-tracer.md"),
    ]
    helper_files = [
        (
            "skills/product-behavior-investigator/scripts/audit_coverage.py",
            ROOT / "scripts" / "audit_coverage.py",
        ),
        (
            "skills/product-behavior-investigator/scripts/checkout_snapshot.py",
            ROOT / "scripts" / "checkout_snapshot.py",
        ),
        (
            "skills/product-behavior-investigator/scripts/correlate_traces.py",
            ROOT / "scripts" / "correlate_traces.py",
        ),
    ]
    bank_files = [(f"bank:{bank_path.name}", bank_path)]

    instructions_ver, instruction_hashes = _hash_files(instruction_files)
    helpers_ver, helper_hashes = _hash_files(helper_files)
    combined_ver, _ = _hash_files(instruction_files + helper_files)
    bank_ver, _ = _hash_files(bank_files)

    return {
        "version": combined_ver,
        "instructions_version": instructions_ver,
        "helpers_version": helpers_ver,
        "bank_version": bank_ver,
        "files": {**instruction_hashes, **helper_hashes},
    }


def version(bank_path: Path = BANK) -> str:
    return version_manifest(bank_path)["version"]


def grade(
    row: dict,
    assessment: dict,
    fingerprint: str,
    *,
    helpers_version: str | None = None,
    bank_version: str | None = None,
) -> dict:
    ratings = assessment["ratings"]
    if set(ratings) != set(CRITERIA):
        raise ValueError("Grade every criterion exactly once")
    for item in ratings.values():
        if type(item["met"]) is not bool or not item["basis"].strip():
            raise ValueError("Every rating needs a boolean and specific evidence from the answer")
    faults = assessment["critical"]
    if not isinstance(faults, dict) or not set(faults) <= set(CRITICAL):
        raise ValueError("Invalid critical fault classifications")
    if any(not str(detail).strip() for detail in faults.values()):
        raise ValueError("Critical faults need a specific basis")
    score = sum(item["met"] for item in ratings.values())
    passed = not faults and score == len(CRITERIA)
    record = {
        "case": row["id"],
        "tier": row["tier"],
        "version": fingerprint,
        "at": datetime.now(timezone.utc).isoformat(),
        "assessor": assessment["assessor"],
        "subject": assessment["subject"],
        "passed": passed,
        "score": score,
        "critical": faults,
        "ratings": ratings,
    }
    if helpers_version is not None:
        record["helpers_version"] = helpers_version
    if bank_version is not None:
        record["bank_version"] = bank_version
    return record


def select(
    cases: dict[str, dict],
    ledger: list[dict],
    fingerprint: str,
    *,
    subject: str | None = None,
) -> dict:
    active = [
        row
        for row in ledger
        if row.get("version") == fingerprint
        and row.get("case") in cases
        and (subject is None or row.get("subject") == subject)
    ]
    latest = {row["case"]: row for row in active}
    attempts = {case: sum(row["case"] == case for row in active) for case in cases}
    present_tiers = sorted({row["tier"] for row in cases.values()})
    earned = 0
    for tier in present_tiers:
        choices = [case for case, row in cases.items() if row["tier"] == tier]
        passes = [case for case in choices if latest.get(case, {}).get("passed") is True]
        failed = [case for case in choices if latest.get(case, {}).get("passed") is False]
        required = min(PAIRED, len(choices))
        if len(passes) < required or failed:
            targets = [case for case in choices if case not in latest] or failed
            primary = min(targets, key=lambda case: (attempts[case], case))
            break
        earned = tier
    else:
        primary = min(latest, key=lambda case: latest[case]["at"])
    eligible = [
        case
        for case, row in latest.items()
        if row["passed"] and cases[case]["tier"] <= earned and case != primary
    ]
    regression = min(eligible, key=lambda case: latest[case]["at"], default=None)
    retest = primary in latest
    result = {
        "version": fingerprint,
        "earned_tier": earned,
        "status": "top tier on this suite" if present_tiers and earned == max(present_tiers) else "in progress",
        "primary": primary,
        "primary_is_retest": retest,
        "regression": regression,
    }
    if subject is not None:
        result["subject"] = subject
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bank",
        type=Path,
        default=BANK,
        help="Path to a case bank JSON file (defaults to references/cases.json).",
    )
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("validate")
    sub.add_parser("version")
    for action in ("packet", "rubric", "grade"):
        sub.add_parser(action).add_argument("case")
    probe = sub.add_parser("probe-result")
    probe.add_argument("case")
    probe.add_argument("probe")
    nxt = sub.add_parser("next")
    nxt.add_argument("--subject", default=None, help="Filter ledger records to a single subject/model.")
    args = parser.parse_args()

    is_default_bank = args.bank.resolve() == BANK.resolve()
    cases = load_cases(args.bank, require_all_tiers=is_default_bank)
    manifest = version_manifest(args.bank)
    fingerprint = manifest["version"]

    if args.action == "validate":
        result = {
            "cases": len(cases),
            "tiers": TIERS,
            "criteria": CRITERIA,
            "bank_version": manifest["bank_version"],
        }
    elif args.action == "version":
        result = manifest
    elif args.action == "next":
        ledger = json.load(sys.stdin)
        if not isinstance(ledger, list):
            raise ValueError("Supply a JSON array of ledger records in chronological order")
        result = select(cases, ledger, fingerprint, subject=args.subject)
    else:
        row = cases[args.case]
        if args.action == "packet":
            result = {key: value for key, value in row.items() if key not in {"key", "probes"}}
            if "probes" in row:
                result["available_probes"] = {key: value["request"] for key, value in row["probes"].items()}
        elif args.action == "probe-result":
            result = {"evidence": row["probes"][args.probe]["result"]}
        elif args.action == "rubric":
            result = row["key"]
        else:
            result = grade(
                row,
                json.load(sys.stdin),
                fingerprint,
                helpers_version=manifest["helpers_version"],
                bank_version=manifest["bank_version"],
            )
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        sys.exit(f"Evaluation input error: {error}")
