# Contributing to dockenv

Thanks for your interest in improving `dockenv`. Bug reports, false-positive reports and focused pull requests are all welcome.

## Development setup

You need Python 3.10 or newer.

```bash
git clone https://github.com/tadilbekov/dockenv-check.git
cd dockenv-check
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Running checks locally

CI runs the same three commands on Python 3.10, 3.11 and 3.12:

```bash
ruff check .
ruff format --check .
pytest
```

Run `ruff format .` to apply formatting automatically.

## Project layout

| Module | Responsibility |
| --- | --- |
| `envfile.py` | `.env` parser (entries, comments, line numbers, syntax errors) |
| `compose.py` | Compose loading, `${VAR}` interpolation parsing, `env_file` references |
| `secretscan.py` | Regex and entropy based secret detection |
| `checks.py` | Runs all rules and returns findings |
| `template.py` | `.env.example` generation for `dockenv init` |
| `report.py` | Text and JSON output |
| `cli.py` | Argument parsing and exit codes |

Parsing and rule functions are pure and take strings or parsed objects, so most tests do not need the file system.

## Pull requests

1. Open an issue first for new features, so we can agree on the scope before you write code.
2. Keep each pull request focused on one change.
3. Add tests for new behavior and for every bug fix (a test that fails before the fix).
4. Make sure `ruff check .`, `ruff format --check .` and `pytest` pass.
5. Update `README.md` if you change user-facing behavior, options or output.

Commit messages should be short and in the imperative mood, for example `Detect .env.sample as an example file`.

## Tests with fake secrets

Never commit strings that look like real credentials. In tests, build fake tokens at runtime from pieces (see `tests/fakes.py`) so that secret scanners and GitHub push protection do not flag the repository.

## Reporting false positives

If `dockenv` flags something that is clearly not a secret, open a bug report with the key name and the *shape* of the value (for example "40 hex characters"), never the real value.
