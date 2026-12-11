"""Console entry point."""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

from .engine import ask, build_index


def evaluate(db: str, path: str) -> dict:
    cases = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("Evaluation needs a nonempty case list.")
    details = []
    for case in cases:
        got = ask(db, case["question"], case["as_of"])
        citation = got["citation"] or {}
        expected = case.get("citation")
        verdict = (got["status"] == "abstained") if expected is None else (
            got["status"] == "answered" and all(citation.get(k) == v for k, v in expected.items())
            and case["contains"].casefold() in citation.get("quote", "").casefold()
        )
        details.append({"id": case["id"], "expected": "abstained" if expected is None else "answered",
                        "actual": got["status"], "correct": verdict, "citation": citation or None})
    answerable = sum(d["expected"] == "answered" for d in details)
    correct = sum(d["correct"] for d in details)
    false_answers = sum(d["expected"] == "abstained" and d["actual"] == "answered" for d in details)
    return {
        "cases": len(details), "answerable": answerable, "unanswerable": len(details) - answerable,
        "answerable_correct": sum(d["correct"] and d["expected"] == "answered" for d in details),
        "abstention_correct": sum(d["correct"] and d["expected"] == "abstained" for d in details),
        "false_answers": false_answers, "accuracy": correct / len(details), "details": details,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m evidence_desk")
    sub = parser.add_subparsers(dest="command", required=True)
    index = sub.add_parser("index", help="Create or atomically replace an evidence index")
    index.add_argument("--corpus", required=True)
    index.add_argument("--db", required=True)
    query = sub.add_parser("ask", help="Ask a question about the active revisions")
    query.add_argument("--db", required=True)
    query.add_argument("--as-of", help="Policy date in YYYY-MM-DD (default: today)")
    query.add_argument("--json", action="store_true", help="Print JSON with citation and retrieval trace")
    query.add_argument("question")
    ev = sub.add_parser("evaluate", help="Run labeled local answerability and citation checks")
    ev.add_argument("--db", required=True)
    ev.add_argument("--cases", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "index":
            print(f"Indexed {build_index(args.corpus, args.db)} passages.")
        elif args.command == "ask":
            result = ask(args.db, args.question, args.as_of)
            if args.json:
                print(json.dumps(result, indent=2, ensure_ascii=False))
            elif result["citation"]:
                c = result["citation"]
                print(f'{c["quote"]}\n\n[{c["document"]}@{c["effective"]}#{c["section"]}, chars {c["start"]}:{c["end"]}]')
            else:
                print("I don't know from the indexed documents. " + result["reason"])
        else:
            result = evaluate(args.db, args.cases)
            print(json.dumps(result, indent=2))
            return 0 if result["accuracy"] == 1.0 else 1
    except (ValueError, OSError, sqlite3.Error, KeyError, TypeError) as exc:
        print(f"Evidence Desk: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
