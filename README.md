# bill-explainer

Web app that reads a hospital bill or insurance Explanation of Benefits (EOB),
explains it in plain language, flags likely billing errors, and drafts questions
to ask the provider or insurer.

This is an explanation tool. It is not legal or medical advice.

Work in progress. See [docs/spec.md](docs/spec.md) for the plan.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp .env.example .env
```

## Tests

```bash
.venv/bin/pytest
.venv/bin/ruff check .
```
