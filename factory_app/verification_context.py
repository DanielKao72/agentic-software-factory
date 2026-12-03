"""Build a bounded, read-only projection of deterministic verification evidence."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from xml.etree.ElementTree import ParseError

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

from .gates import pytest_counts

REPORT_JUNIT = {"07-verification.txt": "07-junit.xml",
                "12-re-verification.txt": "12-junit.xml"}
COUNTS = ("passed", "failed", "errors", "xfailed")
TEST_LINE = re.compile(r"^(FAILED|ERROR)[ \t]+(.+?)(?:[ \t]+-[ \t]+(.*))?$", re.MULTILINE)
FRAME = re.compile(r"^([\w./\\-]+\.py:\d+: [A-Za-z][\w.]*)$", re.MULTILINE)
THREAD_ID = re.compile(r"(thread id )\d+", re.IGNORECASE)
MIN_CONTEXT_CHARS = 512


def is_archived_report(name: str) -> bool:
    revision = re.fullmatch(r"(.+)\.r[0-9]+\.txt", name)
    return revision is not None and f"{revision[1]}.txt" in REPORT_JUNIT


def _one_line(text: str, limit: int = 350) -> str:
    value = " ".join(text.split())
    return value if len(value) <= limit else value[:limit - 3] + "..."


def _junit_cases(path: Path) -> tuple[Counter, list[tuple[str, str, str]]]:
    counts: Counter = Counter()
    failures = []
    for case in ET.parse(path).getroot().iter("testcase"):
        name = case.get("name", "?")
        file = case.get("file") or case.get("classname", "?").replace(".", "/") + ".py"
        test = f"{file}::{name}"
        node = case.find("failure")
        kind = "failed"
        if node is None:
            node, kind = case.find("error"), "errors"
        if node is not None:
            body = node.text or ""
            message = node.get("message") or body
            if kind == "errors" and " with message " in message:
                message = message.partition(" with message ")[2]
            message = THREAD_ID.sub(r"\1<n>", message)
            frames = FRAME.findall(body)
            cause = " ".join(message.split())
            if frames:
                cause += " | " + frames[-1]
            counts[kind] += 1
            failures.append((kind, test, cause))
        elif (skip := case.find("skipped")) is not None:
            label = skip.get("type", "") + skip.get("message", "")
            counts["xfailed" if "xfail" in label.lower() else "skipped"] += 1
        else:
            counts["passed"] += 1
    if not counts:
        raise ValueError("JUnit contains no test cases")
    return counts, failures


def summarize(report: str, junit: Path, budget: int) -> str:
    """Provide counts, one example per cause, then additional tests within a char cap."""
    if budget < MIN_CONTEXT_CHARS:
        raise ValueError(f"verification context budget must be >= {MIN_CONTEXT_CHARS}")
    counts = pytest_counts(report)
    try:
        junit_counts, failures = _junit_cases(junit)
        if counts and any(counts.get(k, 0) != junit_counts[k] for k in COUNTS):
            raise ValueError("JUnit counts differ from report")
        counts = junit_counts
        source = "JUnit"
    except (OSError, ParseError, DefusedXmlException, ValueError):
        failures = [("failed" if kind == "FAILED" else "errors", test, message)
                    for kind, test, message in TEST_LINE.findall(report)]
        source = "pytest text (JUnit unavailable, invalid or inconsistent)"

    known_counts = (", ".join(f"{key}={counts.get(key, 0)}" for key in COUNTS)
                    if counts else "unavailable")
    header = [f"Verification context from {source}. Pytest: {known_counts}."]
    headers = re.findall(
        r"^## (?:pytest|ruff|contract|integrity): (?:PASS|FAIL)\b.*$"
        r"|^(?:RESULT|RE-VERIFICATION): (?:PASS|FAIL)$|^BLOCKER: .+$",
        report, re.MULTILINE,
    )
    header.extend(_one_line(line, 140) for line in dict.fromkeys(headers))
    groups: dict[tuple[str, str, str], list[str]] = {}
    for kind, test, cause in failures:
        groups.setdefault((kind, cause, "" if cause else test), []).append(test)

    candidates = [
        (f"- group {group_id} {kind}: {_one_line(tests[0], 180)} | "
         f"{_one_line(cause or 'see report', 240)}"
         + (f" (+{len(tests) - 1} with same cause)" if len(tests) > 1 else ""), 1)
        for group_id, ((kind, cause, _), tests) in enumerate(groups.items(), 1)
    ]
    for group_id, tests in enumerate(groups.values(), 1):
        candidates.extend((f"  group {group_id}: {_one_line(test, 240)}", 1)
                          for test in tests[1:])
    if not groups:
        # Short reports and collection/runner failures may have no per-test JUnit records.
        excerpt = report.strip() if len(report) < 1000 else "\n".join(
            _one_line(line, 240) for line in report.splitlines()
            if line.startswith(("ERROR", "E ", "INTERNALERROR", "TIMEOUT", "TOOL_UNAVAILABLE"))
        )
        candidates.extend((line, 0) for line in excerpt.splitlines() if line)

    note = ("Tracebacks and long fields are abbreviated. The original report is preserved. "
            "Use read_repo_file with next_offset for additional pages.")
    def truncation(cases: int, lines: int) -> str:
        return f"Truncated: {cases} case(s) and {lines} line(s) omitted from this projection."

    footer = [note]
    if not failures and not counts:
        footer.insert(0, "No reliable pytest counts or per-test details available.")
    entries = [(line, 0) for line in header[1:]] + candidates
    reserve = sum(len(line) + 1 for line in footer)
    reserve += len(truncation(len(failures), len(entries))) + 1
    lines = [header[0]]
    available = budget - len(header[0]) - reserve
    omitted = shown = 0
    for line, cases in entries:
        if len(line) + 1 <= available:
            lines.append(line)
            shown += cases
            available -= len(line) + 1
        else:
            omitted += 1
    if omitted:
        lines.append(truncation(len(failures) - shown, omitted))
    return "\n".join(lines + footer)
