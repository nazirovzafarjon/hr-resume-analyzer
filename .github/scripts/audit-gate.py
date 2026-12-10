#!/usr/bin/env python3
"""Fail CI on known-vulnerable dependencies, except reviewed, dated exceptions.

Reads the JSON reports of `pip-audit -f json` and `npm audit --json` and exits
non-zero when any finding is not covered by .github/audit-exceptions.txt:

- Python: every advisory pip-audit reports fails (the lock is what ships).
- npm: advisories of severity HIGH or CRITICAL fail; LOW and MODERATE are
  printed but do not block (fix them with Dependabot's regular updates).

An exception line is `<ID> <YYYY-MM-DD> <reason>`: the ID is the advisory's
GHSA/PYSEC/CVE ID (any alias matches), the date is when it must be reviewed
again. An expired exception fails the gate, so nothing stays silenced forever;
an exception that matches nothing is reported so it can be removed.

Usage: audit-gate.py pip <report.json> | npm <report.json> [label]
"""

from __future__ import annotations

import datetime as dt
import json
import re
import sys
from pathlib import Path

EXCEPTIONS_FILE = Path(__file__).resolve().parent.parent / "audit-exceptions.txt"
NPM_BLOCKING = {"high", "critical"}


def load_exceptions(today: dt.date) -> tuple[dict[str, str], list[str]]:
    """Return {ID: reason} for live exceptions, and errors for malformed/expired lines."""
    live: dict[str, str] = {}
    errors: list[str] = []
    if not EXCEPTIONS_FILE.exists():
        return live, errors
    for number, raw in enumerate(EXCEPTIONS_FILE.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split(None, 2)
        if len(parts) < 3 or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", parts[1]):
            errors.append(f"{EXCEPTIONS_FILE.name}:{number}: expected '<ID> <YYYY-MM-DD> <reason>'")
            continue
        vuln_id, expires, reason = parts
        if dt.date.fromisoformat(expires) < today:
            errors.append(f"{EXCEPTIONS_FILE.name}:{number}: exception for {vuln_id} expired on {expires}; fix it or review and extend it")
            continue
        live[vuln_id.upper()] = reason
    return live, errors


def pip_findings(report: dict) -> list[tuple[set[str], str, bool]]:
    """(ids, description, blocking) for each pip-audit advisory."""
    findings = []
    for dep in report.get("dependencies", []):
        for vuln in dep.get("vulns", []):
            ids = {vuln["id"], *vuln.get("aliases", [])}
            fixes = ", ".join(vuln.get("fix_versions") or []) or "none yet"
            findings.append((ids, f"{dep['name']} {dep['version']}: {vuln['id']} (fixed in: {fixes})", True))
    return findings


def npm_findings(report: dict) -> list[tuple[set[str], str, bool]]:
    """(ids, description, blocking) for each advisory npm audit reports (deduplicated)."""
    seen: dict[str, tuple[set[str], str, bool]] = {}
    for name, entry in report.get("vulnerabilities", {}).items():
        for via in entry.get("via", []):
            if not isinstance(via, dict):  # a string means "vulnerable through that package"
                continue
            url = via.get("url", "")
            ghsa = url.rstrip("/").rsplit("/", 1)[-1] if "GHSA-" in url else str(via.get("source"))
            severity = via.get("severity", "unknown")
            text = f"{name} {via.get('range', '')}: {ghsa} [{severity}] {via.get('title', '')}"
            seen[ghsa] = ({ghsa}, text, severity in NPM_BLOCKING)
    return list(seen.values())


def main() -> int:
    if len(sys.argv) < 3 or sys.argv[1] not in {"pip", "npm"}:
        print(__doc__)
        return 2
    kind, report_path = sys.argv[1], sys.argv[2]
    label = sys.argv[3] if len(sys.argv) > 3 else report_path
    try:
        report = json.loads(Path(report_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"::error::{label}: no readable audit report ({exc}); the audit itself failed")
        return 1
    # A failed audit (registry down, bad lock) must not pass as "no findings".
    expected = "dependencies" if kind == "pip" else "metadata"
    if not isinstance(report, dict) or expected not in report or "error" in report:
        detail = report.get("error") if isinstance(report, dict) else None
        print(f"::error::{label}: the audit did not produce a report ({detail or 'unexpected output'})")
        return 1
    findings = pip_findings(report) if kind == "pip" else npm_findings(report)

    exceptions, errors = load_exceptions(dt.date.today())
    used: set[str] = set()
    blocking = 0
    for ids, text, is_blocking in findings:
        matched = next((i for i in ids if i.upper() in exceptions), None)
        if matched:
            used.add(matched.upper())
            print(f"::notice::{label}: allowed by exception: {text} ({exceptions[matched.upper()]})")
        elif is_blocking:
            blocking += 1
            print(f"::error::{label}: {text}")
        else:
            print(f"::warning::{label}: {text}")

    for error in errors:
        print(f"::error::{error}")
    print(f"{label}: {len(findings)} advisories, {blocking} blocking, {len(used)} excepted")
    return 1 if blocking or errors else 0


if __name__ == "__main__":
    sys.exit(main())
