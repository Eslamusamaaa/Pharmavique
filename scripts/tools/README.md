# One-off tools

Helpers used while building and measuring the system. They are **not product code**: not linted,
not tested, and they read the local `data/` folders. Run them with the project's Python
(`%USERPROFILE%\.venvs\pharmavique\Scripts\python.exe -X utf8 scripts\tools\<file>`).

| File | What it does |
|---|---|
| `eval_search_recall.py` | Recall of the in-memory search index on generated misspellings of real drug names (the measurement behind "recall@1 76% to 96%") |
| `eval_bm25_descriptive.py` | Precision of trigram vs BM25 vs fusion on descriptive queries such as "ibuprofen tablet" |
| `probe_sfda_lists.py <paths>` | One polite request per SFDA list page: columns, pager size, CAPTCHA markers |
