# Security and data handling

- The default CLI uses only Python's standard library and SQLite. No network calls, secrets or runtime downloads.
- The included policies and evaluation questions are fictional. No user, client or employment materials belong in this repository.
- Treat imported corpora and the generated SQLite index as local data. The Git ignore file is a convenience, not a substitute for reviewing staged files.
- Input lengths and corpus size are bounded; question terms are normalized before the parameterized FTS5 query. Index reads use SQLite read-only mode. Rebuilds validate inputs before replacing the index.
- This project is not a production security boundary or an audited service. Do not expose it to the public internet or run it against SQLite databases from untrusted sources.
