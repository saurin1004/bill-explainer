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

## Run

```bash
.venv/bin/uvicorn bill_explainer.api:app --reload
# or
docker build -t bill-explainer . && docker run -p 8000:8000 bill-explainer
```

Open http://localhost:8000. Endpoints:

- `POST /api/analyze`: multipart form with `bill` and/or `eob` (PDF, PNG, JPEG or
  text file) or `bill_text` / `eob_text`. Returns line items, flags with
  citations, low-confidence fields, and token cost. Returns 503 until an
  extraction model is configured.
- `GET /api/demo/{seed}?errors=duplicate_charge,unbundling`: runs the checks on
  a synthetic bill/EOB pair.
- `GET /healthz`

Uploads are read into memory and never written to disk. Responses are sent
with `Cache-Control: no-store`. The response does not echo the patient name,
member ID, account or claim number. A logging filter redacts names and ID
numbers.

## Checks

Deterministic checks run on the extracted line items before any LLM call. Each
flag cites the lines or totals it is based on.

| Check | What it looks for |
|---|---|
| `duplicate_charge` | Same code, date, modifiers, units and charge more than once, with no repeat modifier (76, 77, 91) |
| `line_arithmetic` | EOB line where billed - adjustment != allowed, allowed != plan paid + patient share, or patient share != deductible + copay + coinsurance |
| `allowed_exceeds_billed` | EOB allowed amount above the charge |
| `totals_mismatch` | Stated total differs from the sum of lines, or the bill's amount due != charges - adjustments - insurance payments |
| `balance_billing` | Bill asks for more than the EOB's patient responsibility. If the gap equals one line's contractual adjustment, that line is cited |
| `unbundling` | A panel code and one of its component codes on the same date (small built-in list for now, CMS NCCI edits later) |

Amounts are compared with a one-cent tolerance.

### Results on synthetic data

```bash
.venv/bin/bill-explainer eval-checks
```

200 clean bill/EOB pairs plus 200 pairs per error kind, each with one planted error:

| Error kind | Planted | Caught |
|---|---|---|
| duplicate_charge | 200 | 200 |
| line_arithmetic | 200 | 200 |
| allowed_exceeds_billed | 200 | 200 |
| totals_mismatch | 200 | 200 |
| balance_billing | 200 | 200 |
| unbundling | 200 | 200 |

Clean pairs with any flag: 0 of 200. The tests also plant every pair of error
kinds together (15 combinations x 15 seeds) and all are caught.

These numbers only show that the checks match the generator's definitions. The
generator and checks were written together, so 100% here is expected. The real
test is extraction from rendered documents, where wrong or missing fields will
cause misses and false flags. That evaluation comes with the extraction step.

All bills and EOBs in this repo are synthetic: made-up patients, member IDs,
providers and prices.
