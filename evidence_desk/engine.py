"""Version-aware SQLite index and bounded, extractive retrieval."""
from __future__ import annotations

import datetime as dt
import difflib
import json
import math
import os
import re
import sqlite3
import tempfile
import unicodedata
from collections import Counter
from pathlib import Path

TOKEN = re.compile(r"[a-z0-9]+")
IDENTIFIER = re.compile(r"[a-z][a-z0-9-]{0,47}\Z")
STOP = set("a an and any are as at be by can could do does for have how i in is it me my of on or our please should tell than that the their this to was we were what when where which will with would you your many much minimum maximum long default".split())
ALIASES = {"expenses": "expense", "refunds": "refund", "retention": "retain", "retained": "retain", "notifications": "notice", "notification": "notice", "notify": "notice", "backups": "backup", "logs": "log", "approvals": "approval", "requests": "request", "reimbursements": "reimbursement", "receipts": "receipt"}
MAX_CORPUS_BYTES = 2_000_000
MAX_SECTIONS = 1_500
MIN_COVERAGE = 0.84
MIN_MEAN_SIMILARITY = 0.82

SCHEMA = """
CREATE TABLE revisions (
  document_id TEXT NOT NULL, effective TEXT NOT NULL, PRIMARY KEY(document_id,effective)
);
CREATE TABLE passages (
  passage_id INTEGER PRIMARY KEY,
  document_id TEXT NOT NULL, effective TEXT NOT NULL,
  section TEXT NOT NULL, body TEXT NOT NULL,
  start_offset INTEGER NOT NULL, end_offset INTEGER NOT NULL,
  UNIQUE(document_id,effective,section),
  FOREIGN KEY(document_id,effective) REFERENCES revisions(document_id,effective)
);
CREATE VIRTUAL TABLE search USING fts5(terms, tokenize='unicode61');
"""


def day(value: str) -> str:
    if not isinstance(value, str) or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("Dates must use YYYY-MM-DD.")
    return dt.date.fromisoformat(value).isoformat()


def words(text: str) -> list[str]:
    return TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())


def terms(text: str) -> list[str]:
    return [ALIASES.get(w, w) for w in words(text) if w not in STOP]


def nonempty_text(value, limit: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or "\x00" in value:
        raise ValueError(f"Expected nonempty text no longer than {limit} characters.")
    return value.strip()


def read_corpus(path: Path) -> list[tuple[str, str, list[tuple[str, str]]]]:
    with path.open("rb") as f:
        raw = f.read(MAX_CORPUS_BYTES + 1)
    if len(raw) > MAX_CORPUS_BYTES:
        raise ValueError("Corpus exceeds the 2 MB limit.")
    root = json.loads(raw)
    if not isinstance(root, dict) or not isinstance(root.get("documents"), list):
        raise ValueError("Expected a JSON object with a documents list.")
    seen = set()
    total = 0
    records = []
    for row in root["documents"]:
        if not isinstance(row, dict):
            raise ValueError("Each document must be an object.")
        ident = row.get("id")
        if not isinstance(ident, str) or IDENTIFIER.fullmatch(ident) is None:
            raise ValueError("Document IDs must be lowercase slug identifiers.")
        effective = day(row.get("effective"))
        if (ident, effective) in seen:
            raise ValueError("Duplicate document revision.")
        seen.add((ident, effective))
        sections = row.get("sections")
        if not isinstance(sections, list) or not sections:
            raise ValueError("Each document needs at least one section.")
        if total + len(sections) > MAX_SECTIONS:
            raise ValueError("Corpus contains too many sections.")
        total += len(sections)
        result = []
        section_ids = set()
        for s in sections:
            if not isinstance(s, dict):
                raise ValueError("Each section must be an object.")
            sid = s.get("id")
            if not isinstance(sid, str) or IDENTIFIER.fullmatch(sid) is None or sid in section_ids:
                raise ValueError("Section IDs must be unique lowercase slugs per revision.")
            section_ids.add(sid)
            result.append((sid, nonempty_text(s.get("text"), 2400)))
        records.append((ident, effective, result))
    if not records:
        raise ValueError("Corpus has no documents.")
    return sorted(records)


def build_index(corpus: str | Path, db: str | Path) -> int:
    """Build a new index atomically; malformed source cannot replace a prior index."""
    src, dest = Path(corpus), Path(db)
    if src.resolve() == dest.resolve():
        raise ValueError("Corpus and index must be different files.")
    records = read_corpus(src)
    fd, temp = tempfile.mkstemp(prefix=".evidence-index-", dir=dest.parent)
    os.close(fd)
    count = 0
    try:
        con = sqlite3.connect(temp)
        try:
            con.execute("PRAGMA foreign_keys=ON")
            con.executescript(SCHEMA)
            with con:
                for ident, effective, sections in records:
                    con.execute("INSERT INTO revisions VALUES (?,?)", (ident, effective))
                    offset = 0
                    for sid, body in sections:
                        end = offset + len(body)
                        row = con.execute(
                            "INSERT INTO passages (document_id,effective,section,body,start_offset,end_offset) VALUES (?,?,?,?,?,?)",
                            (ident, effective, sid, body, offset, end),
                        )
                        normalized = " ".join(terms(" ".join((ident.replace("-", " "), sid.replace("-", " "), body))))
                        con.execute("INSERT INTO search (rowid,terms) VALUES (?,?)", (row.lastrowid, normalized))
                        count += 1
                        offset = end + 2  # Canonical document is stripped sections joined by two newlines.
        finally:
            con.close()
        os.replace(temp, dest)
    finally:
        Path(temp).unlink(missing_ok=True)
    return count


def grams(value: str) -> Counter:
    padded = "  " + value + "  "
    return Counter(padded[i:i + 3] for i in range(len(padded) - 2))


def cosine(a: Counter, b: Counter) -> float:
    norm = math.sqrt(sum(x*x for x in a.values()) * sum(x*x for x in b.values()))
    return sum(x * b.get(k, 0) for k, x in a.items()) / norm if norm else 0.0


def match_word(token: str, vocab: set[str]) -> float:
    if token in vocab:
        return 1.0
    if len(token) < 4 or token.isdigit():
        return 0.0
    best = 0.0
    for candidate in vocab:
        if candidate.isdigit() or abs(len(token) - len(candidate)) > 2:
            continue
        sim = difflib.SequenceMatcher(a=token, b=candidate, autojunk=False).ratio()
        if sim >= 0.82:
            best = max(best, sim)
    return best


def active_passages(con: sqlite3.Connection, date: str) -> list[sqlite3.Row]:
    return con.execute("""
        WITH active AS (
          SELECT document_id, MAX(effective) AS effective
          FROM revisions WHERE effective <= ? GROUP BY document_id
        )
        SELECT p.* FROM passages p JOIN active a USING(document_id,effective)
        ORDER BY passage_id
    """, (date,)).fetchall()


def ask(db: str | Path, question: str, as_of: str | None = None) -> dict:
    """Return one exact citation or an abstention with a compact top-candidate trace."""
    when = day(as_of) if as_of is not None else dt.date.today().isoformat()
    question = nonempty_text(question, 400)
    query = list(dict.fromkeys(terms(question)))
    base = {"question": question, "as_of": when}
    if not query or len(query) > 30:
        return {**base, "status": "abstained", "reason": "The question needs 1–30 distinct content words.", "citation": None, "trace": []}
    file = Path(db).resolve()
    con = sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)
    try:
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA query_only=ON")
        con.execute("PRAGMA trusted_schema=OFF")
        rows = active_passages(con, when)
        eligible = {r["passage_id"] for r in rows}
        expr = " OR ".join(f'"{w}"' for w in query)
        lexical = [
            r["rowid"] for r in con.execute("SELECT rowid FROM search WHERE search MATCH ? ORDER BY bm25(search), rowid", (expr,))
            if r["rowid"] in eligible
        ]
    finally:
        con.close()
    qgrams = grams(" ".join(query))
    scores = {}
    section_terms = {}
    for r in rows:
        pid = r["passage_id"]
        candidate = terms(" ".join((r["document_id"].replace("-", " "), r["section"].replace("-", " "), r["body"])))
        section_terms[pid] = set(candidate)
        scores[pid] = cosine(qgrams, grams(" ".join(candidate)))
    fuzzy = sorted((p for p in scores if scores[p] > 0), key=lambda p: (-scores[p], p))
    lr, fr = ({p: i for i, p in enumerate(order[:20], 1)} for order in (lexical, fuzzy))
    merged = sorted(lr.keys() | fr.keys(), key=lambda p: (-(1/(20+lr[p]) if p in lr else 0) - (1/(20+fr[p]) if p in fr else 0), p))
    by_id = {r["passage_id"]: r for r in rows}
    checked = []
    for p in merged[:10]:
        row = by_id[p]
        matches = [match_word(token, section_terms[p]) for token in query]
        ratio = sum(v > 0 for v in matches) / len(matches)
        sim = sum(matches) / len(matches)
        entry = {
            "document": row["document_id"], "effective": row["effective"],
            "section": row["section"], "coverage": round(ratio, 3),
            "mean_token_similarity": round(sim, 3), "char_similarity": round(scores[p], 3),
            "bm25_rank": lr.get(p), "fuzzy_rank": fr.get(p),
            "unmatched_terms": [t for t, s in zip(query, matches) if s == 0],
        }
        checked.append((row, entry, ratio, sim))
    trace = [entry for _, entry, _, _ in checked[:5]]
    qualifying = [(r, e, c, s) for r, e, c, s in checked if
                  c >= MIN_COVERAGE and s >= MIN_MEAN_SIMILARITY
                  and (len(query) != 1 or c == s == 1.0)
                  and all(not t.isdigit() for t in e["unmatched_terms"])]
    if not qualifying:
        return {**base, "status": "abstained", "reason": "No current passage has enough token evidence.", "citation": None, "trace": trace}
    qualifying.sort(key=lambda item: (-item[2], -item[3]))
    row, entry, _, _ = qualifying[0]
    quote = row["body"]
    return {
        **base, "status": "answered", "answer": quote,
        "citation": {"document": row["document_id"], "effective": row["effective"], "section": row["section"],
                     "start": row["start_offset"], "end": row["end_offset"], "quote": quote},
        "trace": trace,
    }
