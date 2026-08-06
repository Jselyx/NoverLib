# Contributing

Use Python 3.11 and an isolated virtual environment.

Before committing:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check src tests examples
.\.venv\Scripts\python.exe -m mypy src/noverlib tests
.\.venv\Scripts\python.exe -m build
```

Public API changes need English docstrings, boundary validation, tests and an entry in the relevant
guide. Prefer additive changes. Do not silently emulate missing host features with behavior that has
different semantics.

Android-only fixes should include a desktop contract test where possible and state the tested app
and SDK versions. Never include user tokens, chat data, device identifiers or generated plugin
state in fixtures.
