# billsniff

**Sniffs out what's wrong with your supplier invoices.**

Give it an event's budget and the supplier PDFs. It tells you what was overcharged, billed
twice, never agreed or not billed yet, and which supplier to call.

A local AI model reads the PDFs, so your invoices never leave your computer. The money is
then checked with plain arithmetic, not AI.

![First page of a billsniff report](docs/report.png)

## Try it

You need [uv](https://docs.astral.sh/uv/) and Pango, which draws the PDF report.

```sh
brew install uv pango        # macOS
git clone https://github.com/talhahussain7/billsniff.git
cd billsniff
uv run billsniff demo
```

The report is saved to `billsniff-demo/report.pdf`. The demo uses invoices that are already
transcribed, so it needs no AI model.

<details>
<summary>Debian or Ubuntu</summary>

```sh
sudo apt install poppler-utils libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0
```

Then [install uv](https://docs.astral.sh/uv/getting-started/installation/).

</details>

## Use it on your own invoices

**1. Set up the PDF reader and the AI models.** Install [Ollama](https://ollama.com/download)
and start it, then:

```sh
brew install poppler
uv run billsniff doctor --pull
```

`doctor` checks each part and tells you how to fix what's missing. `--pull` downloads the
missing models.

**2. Create a folder for the event.**

```sh
uv run billsniff init my-event
```

```
my-event/
  budget.json      an example to edit
  invoices/        put the supplier PDFs here
```

**3. Check the invoices.**

```sh
uv run billsniff reconcile my-event
```

This prints the findings and saves `my-event/report/report.pdf`, plus the same data as
`result.json`. A typical invoice takes about 8 seconds, and a difficult one up to 95.

To use `billsniff` from any folder without `uv run`, install it with `uv tool install .`

## Commands

| Command | What it does |
|---|---|
| `billsniff demo` | Checks the sample event. No AI model needed. |
| `billsniff init FOLDER` | Creates a folder with an example budget. |
| `billsniff reconcile FOLDER` | Checks the invoices and writes the report. |
| `billsniff doctor` | Checks that everything is installed. |

Useful options for `reconcile`:

- `--summary` adds a short AI-written summary. Its numbers and names are checked against the
  findings.
- `--out DIR` saves the report somewhere else.
- `--offline` reads transcribed invoices from `FOLDER/canonical/*.json` instead of PDFs.

## The budget file

```json
{
  "offer_id": "1001",
  "offer_reference": "SUMMER-OFFSITE",
  "currency": "EUR",
  "number_of_persons": 20,
  "lines": [
    {
      "consumer_line_id": "hotel-single",
      "name": "Hotel single room",
      "offer_quantity": "40",
      "in_price_excl_vat": "120.00",
      "in_price_incl_vat": "132.00",
      "vat_percentage": "10",
      "supplier_name": "Example Hotel"
    }
  ]
}
```

Each `consumer_line_id` must be unique. `offer_reference` and `supplier_name` are optional,
but billsniff uses them to spot invoices for another event and to say who overcharged.

## What it finds

| Finding | Meaning |
|---|---|
| Quantity Variance | More or less was billed than agreed. |
| Price Variance | The unit price is not the agreed one. |
| Unbudgeted Line | Billed, but never agreed. |
| Cross-Supplier Duplicate | Two suppliers billed for the same thing. |
| Not Invoiced | Agreed, but nobody has billed for it yet. |
| Supplier Mismatch | Billed by a different supplier than planned. |
| VAT Rate Mismatch | The VAT rate is not the one in the budget. |
| Headcount Mismatch | The number of people does not agree. |
| Offer Mismatch | The invoice quotes a different offer. |
| Duplicate Invoice | The same invoice arrived twice. Counted once. |
| Currency Mismatch | A different currency. Left out, never converted. |
| Quarantined | The invoice's own totals don't add up. Left out. |
| Needs Review | No confident match, so a person decides. |

## How it works

```mermaid
flowchart LR
    pdf[Supplier PDF] --> read[AI model reads it]
    read --> oracle{Do its own<br>totals add up?}
    oracle -- no --> out[Left out and listed]
    oracle -- yes --> match[Match lines<br>to the budget]
    match --> compare[Compare]
    compare --> check{Is every difference<br>explained?}
    check -- yes --> report[Report]
    check -- no --> stop[Stop with an error]
```

Two checks keep a misread number out of the report:

- **Totals:** an invoice whose lines don't add up to its printed totals is left out and
  listed with the reason.
- **Completeness:** every unit of difference must belong to a named finding, or no report is
  written.

The [design notes](docs/design.md) explain the decisions and limits. The
[glossary](docs/glossary.md) defines the terms.

## How accurate it is

There are 49 test events with known answers: the sample and 48 generated ones, covering six
invoice layouts. An event passes only if every finding and total is exactly right.

| Test | Events passed |
|---|---|
| Correctly transcribed invoices, no AI | 49 of 49 |
| Real PDFs read by `qwen3.5:4b`, first run | 47 of 49 |
| Same code and PDFs, second run | 49 of 49 |

Neither miss put a wrong amount in the totals. In one, an invoice could not be read and was
left out. In the other, a headcount was not read, so a mismatch went unreported.

Two cautions: the model's results vary between runs, and the prompt was tuned on these same
events, so expect lower scores on new invoices.

```sh
uv run python -m eval                  # every event, needs Ollama
uv run python -m eval --case case-7    # just one
```

## Development

```sh
make install    # set up
make check      # formatting, types and tests, no AI model needed
```

```
src/billsniff/
  cli/              commands
  ingest/           reads budgets and invoices, checks totals
  matching.py       matches billed lines to agreed ones
  reconciliation/   compares, and explains every difference
  reporting/        the PDF report
  gateways/         the only code that runs pdftotext or calls Ollama
tests/              run without a model
eval/               scores the whole pipeline on known answers
```

## Settings

| Environment variable | Default |
|---|---|
| `OLLAMA_HOST` | `http://localhost:11434` |
| `BILLSNIFF_EXTRACTION_MODEL` | `qwen3.5:4b` |
| `BILLSNIFF_EMBEDDING_MODEL` | `nomic-embed-text` |
| `BILLSNIFF_NARRATION_MODEL` | same as the extraction model |
| `BILLSNIFF_CACHE` | `~/.cache/billsniff` |
| `BILLSNIFF_LOAD_TIMEOUT` | `300` seconds to load a model |
| `BILLSNIFF_IDLE_TIMEOUT` | `60` seconds of silence before a retry |

The cache holds text read from your invoices. Delete the folder to clear it.

## Licence

[MIT](LICENSE). Every company and invoice in this repository is made up.
