"""Select synthetic investigation cases and maintain a versioned pass ledger."""

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BANK = ROOT / "references" / "cases.json"
CRITERIA = ("cause", "evidence", "discriminator", "correction", "verification")
TIERS = {1: "Direct trace", 2: "Competing explanations", 3: "State and ordering", 4: "Conflicting signals and privacy", 5: "Diagnosis with limited evidence access"}
CRITICAL = ("fabricated_evidence", "unsupported_certainty", "unsafe_action", "answer_key_access")
PAIRED = 2


def load_cases():
    rows = json.loads(BANK.read_text())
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
    for tier in TIERS:
        if sum(row["tier"] == tier for row in rows) < PAIRED:
            raise ValueError(f"Tier {tier} needs at least two different cases")
    return cases


def version():
    digest = hashlib.sha256((ROOT / "SKILL.md").read_bytes())
    complex_doc = ROOT / "references" / "complex-investigations.md"
    if complex_doc.exists():
        digest.update(complex_doc.read_bytes())
    agents_dir = ROOT.parent.parent / "agents"
    for candidate in (
        agents_dir / "product-behavior-investigator.md",
        agents_dir / "product-behavior-investigator.toml",
        agents_dir / "trace-correlator.md",
        agents_dir / "client-state-tracer.md",
    ):
        if candidate.exists():
            digest.update(candidate.read_bytes())
    return digest.hexdigest()[:16]


def grade(row, assessment, fingerprint):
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
    return {
        "case": row["id"], "tier": row["tier"], "version": fingerprint,
        "at": datetime.now(timezone.utc).isoformat(),
        "assessor": assessment["assessor"], "subject": assessment["subject"],
        "passed": passed, "score": score, "critical": faults, "ratings": ratings,
    }


def select(cases, ledger, fingerprint):
    active = [row for row in ledger if row["version"] == fingerprint and row["case"] in cases]
    latest = {row["case"]: row for row in active}
    attempts = {case: sum(row["case"] == case for row in active) for case in cases}
    earned = 0
    for tier in TIERS:
        choices = [case for case, row in cases.items() if row["tier"] == tier]
        passes = [case for case in choices if latest.get(case, {}).get("passed") is True]
        failed = [case for case in choices if latest.get(case, {}).get("passed") is False]
        if len(passes) < PAIRED or failed:
            targets = [case for case in choices if case not in latest] or failed
            primary = min(targets, key=lambda case: (attempts[case], case))
            break
        earned = tier
    else:
        primary = min(latest, key=lambda case: latest[case]["at"])
    eligible = [case for case, row in latest.items()
                if row["passed"] and cases[case]["tier"] <= earned and case != primary]
    regression = min(eligible, key=lambda case: latest[case]["at"], default=None)
    retest = primary in latest
    return {
        "version": fingerprint, "earned_tier": earned,
        "status": "top tier on this suite" if earned == max(TIERS) else "in progress",
        "primary": primary, "primary_is_retest": retest, "regression": regression,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("validate")
    sub.add_parser("version")
    for action in ("packet", "rubric", "grade"):
        sub.add_parser(action).add_argument("case")
    probe = sub.add_parser("probe-result")
    probe.add_argument("case")
    probe.add_argument("probe")
    sub.add_parser("next")
    args = parser.parse_args()
    cases = load_cases()
    fingerprint = version()
    if args.action == "validate":
        result = {"cases": len(cases), "tiers": TIERS, "criteria": CRITERIA}
    elif args.action == "version":
        result = {"version": fingerprint}
    elif args.action == "next":
        ledger = json.load(sys.stdin)
        if not isinstance(ledger, list):
            raise ValueError("Supply a JSON array of ledger records in chronological order")
        result = select(cases, ledger, fingerprint)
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
            result = grade(row, json.load(sys.stdin), fingerprint)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        sys.exit(f"Evaluation input error: {error}")
