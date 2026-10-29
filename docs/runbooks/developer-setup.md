# Developer set-up

Symptoms this runbook answers: "tests cannot connect", "import rada fails", "gitleaks did not run on my
commit", "which directory do I run things from".

## First checks

1. Python 3.13 venv at the repo root: `.venv/Scripts/python --version` (Windows) or `.venv/bin/python`.
2. Local Postgres on 54329: `pg_isready -h 127.0.0.1 -p 54329`. Start it only from your own terminal:
   ```
   & "C:\Program Files\PostgreSQL\16\bin\pg_ctl.exe" -D .local\pgdata -o "-p 54329 -c listen_addresses=127.0.0.1" -l .local\pg.log -w start
   ```
   Never `initdb` again, never a second server on that port, never from a tool that pipes its output.
3. The package is installed editable from `apps/api`: `pip install -e "apps/api[dev,ops]"`.

## Daily commands (from `apps/api`)

```
radactl db lint
radactl db test
pytest -q
radactl ops lock          # regenerate requirements.lock after changing dependencies
```

## Pre-commit hook (secret scanning)

`.pre-commit-config.yaml` at the repo root runs `gitleaks protect --staged` with `.gitleaks.toml`. Install
it once per clone:

```
pip install pre-commit
pre-commit install
```

A blocked commit means a string matched a rule; move the value to `RADA_*` environment or `.env` (ignored)
and, if it is a false positive, add an allowlist entry in `.gitleaks.toml` with a comment saying why.

## Fix

- `ModuleNotFoundError: rada`: the editable install points at an old path; re-run the install above.
- `connection refused` on 54329: the server died with a killed tool task; start it from your terminal.
- `permission denied to set parameter`: a procedure uses a function-level `set app.*`; see
  `docs/handoffs/requests-to-db.md` (fixed 2026-10-16).

## Verification

`pytest -q` and `radactl db test` green; `pre-commit run gitleaks --all-files` clean.

## Follow-up

Record anything you had to do by hand here, so the next person does not.
