"""Command line: python -m termsense.cli <file | -> [--json]"""

from __future__ import annotations

import argparse
import sys

from .extractors import extract_path
from .llm import LLMError
from .models import CATEGORY_LABELS, Report
from .pipeline import Pipeline, PipelineError

ICON = {"red": "[RED]   ", "yellow": "[YELLOW]", "green": "[GREEN] "}


def render(report: Report) -> str:
    lines = [
        f"{report.service_name} - {report.document_type}",
        f"Overall: {report.overall_risk.value.upper()}",
        "",
        f"TL;DR: {report.tldr}",
        "",
    ]
    for b in report.bullets:
        lines.append(f"{ICON[b.severity.value]} {b.text}")
        lines.append(f"          ({CATEGORY_LABELS[b.category]}; {', '.join(b.clause_ids)}) \"{b.quote}\"")
    s = report.stats
    lines += ["", f"{s['clauses']} clauses, {s['bullets']} bullets, "
                  f"{s['dropped_no_quote'] + s['dropped_unsupported']} dropped by verifier, {s['seconds']}s"]
    return "\n".join(lines)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Explain a Terms & Conditions document in plain language.")
    ap.add_argument("path", help="PDF / DOCX / HTML / TXT file, or - for stdin")
    ap.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = ap.parse_args(argv)

    if args.path == "-":
        text, title = sys.stdin.read(), "stdin"
    else:
        text, title = extract_path(args.path), args.path

    def progress(stage: str, pct: float) -> None:
        print(f"[{int(pct * 100):3d}%] {stage}", file=sys.stderr)

    try:
        report = Pipeline().run(text, title=title, source="cli", progress=progress)
    except (PipelineError, LLMError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(report.model_dump_json(indent=2) if args.json else render(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
