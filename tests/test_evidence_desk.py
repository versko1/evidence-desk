"""Regression tests against the CLI and the synthetic policy corpus."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from evidence_desk import ask, build_index
from evidence_desk.__main__ import evaluate

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / "data" / "policies.json"
CASES = ROOT / "data" / "eval.json"
QUESTION = "What is the travel expense receipt threshold?"


class EvidenceDeskTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / "evidence.db"
        self.assertEqual(build_index(CORPUS, self.db), 14)

    def test_exact_revision_boundary(self):
        before = ask(self.db, QUESTION, "2025-06-30")
        after = ask(self.db, QUESTION, "2025-07-01")
        self.assertIn("30 credits", before["answer"])
        self.assertIn("50 credits", after["answer"])
        self.assertEqual(after["citation"]["effective"], "2025-07-01")
        self.assertTrue(all(p["effective"] != "2025-01-01"
                            for p in after["trace"] if p["document"] == "travel-expense"))

    def test_exact_quote_reconstructs_from_offsets_at_nonzero_start(self):
        result = ask(self.db, "What is the workshop room capacity?", "2025-10-01")
        c = result["citation"]
        record = next(d for d in json.loads(CORPUS.read_text())["documents"]
                      if (d["id"], d["effective"]) == (c["document"], c["effective"]))
        document = "\n\n".join(s["text"].strip() for s in record["sections"])
        self.assertGreater(c["start"], 0)
        self.assertEqual(document[c["start"]:c["end"]], c["quote"])
        self.assertEqual(result["answer"], c["quote"])

    def test_typo_and_alias(self):
        typo = ask(self.db, "What is the travel expense reciept threshold?", "2025-09-02")
        self.assertIn("50 credits", typo["answer"])
        alias = ask(self.db, "When must severity-one incident notification reach the on-call coordinator?", "2025-09-02")
        self.assertIn("30 minutes", alias["answer"])

    def test_expired_value_prompt_does_not_return_current_passage_as_confirmation(self):
        q = "Is the travel expense receipt threshold 30 credits?"
        self.assertEqual(ask(self.db, q, "2025-10-01")["status"], "abstained")
        self.assertIn("30 credits", ask(self.db, q, "2025-06-30")["answer"])

    def test_early_date_abstains_without_evidence(self):
        result = ask(self.db, QUESTION, "2024-12-31")
        self.assertIsNone(result["citation"])
        self.assertFalse(result["trace"])

    def test_bad_date_rejected(self):
        for value in ("2025-2-01", "2025-02-30", "yesterday", "2025-02-01Z"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                ask(self.db, QUESTION, value)

    def test_invalid_rebuild_preserves_existing_index(self):
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text('{"documents":[{"id":"@@","effective":"2025-01-01"}]}')
        old = self.db.read_bytes()
        with self.assertRaises(ValueError):
            build_index(bad, self.db)
        self.assertEqual(self.db.read_bytes(), old)

    def test_missing_index_is_not_created_by_read(self):
        absent = Path(self.tmp.name) / "missing.db"
        import sqlite3
        with self.assertRaises(sqlite3.OperationalError):
            ask(absent, QUESTION)
        self.assertFalse(absent.exists())

    def test_index_does_not_overwrite_input(self):
        with self.assertRaises(ValueError):
            build_index(CORPUS, CORPUS)

    def test_dataset_regressions(self):
        report = evaluate(str(self.db), str(CASES))
        self.assertEqual(report["answerable_correct"], 9)
        self.assertEqual(report["abstention_correct"], 5)
        self.assertEqual(report["false_answers"], 0)

    def test_cli_end_to_end_with_json_trace(self):
        path = Path(self.tmp.name) / "cli.db"
        cmd = [sys.executable, "-m", "evidence_desk"]
        create = subprocess.run(cmd + ["index", "--corpus", str(CORPUS), "--db", str(path)],
                                cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(create.stdout.strip(), "Indexed 14 passages.")
        read = subprocess.run(cmd + ["ask", "--db", str(path), "--as-of", "2025-07-01", "--json", QUESTION],
                              cwd=ROOT, capture_output=True, text=True, check=True)
        obj = json.loads(read.stdout)
        self.assertEqual(obj["citation"]["section"], "receipt-threshold")
        self.assertTrue(obj["trace"])
        self.assertIn("fuzzy_rank", obj["trace"][0])


if __name__ == "__main__":
    unittest.main()
