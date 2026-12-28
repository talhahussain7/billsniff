# Design

Words in Capitals are defined in the [glossary](glossary.md).

## The main idea

An AI model can read almost any invoice layout, but it can also misread a number. So the
model only reads. Everything that affects money is plain arithmetic that a person can check.

| Step | Code | Uses AI? |
|---|---|---|
| Get the text out of the PDF | `gateways/pdf_text.py` | No |
| Turn the text into an Invoice | `ingest/extract.py` | Yes |
| Check the Invoice against its own totals | `ingest/oracle.py` | No |
| Decide which Invoices count | `reconciliation/intake.py` | No |
| Match Invoice Lines to Budget Lines | `matching.py` | Embeddings suggest, rules decide |
| Compare and explain the differences | `reconciliation/` | No |
| Check that nothing was missed | `reconciliation/invariant.py` | No |
| Write the report | `reporting/` | No |
| Add a short summary, if asked | `narration.py` | Yes, and then checked |

`reconciliation/` never loads the code that talks to a model. A test enforces this.

## Two safety checks

**The Totals Oracle.** An Invoice states its own subtotal, VAT and total. billsniff adds up
the lines the model read and compares. If they disagree, the Invoice is Quarantined: listed
in the report with the reason, and left out of every figure.

**The Attribution Invariant.** Every unit of the Variance must belong to a named Finding:

```
Money Findings + Needs Review − Not Invoiced = invoiced − budgeted
```

This runs every time. If it does not hold, billsniff stops and writes no report.

## Decisions

**Models run locally.** Invoices are private financial data, so nothing leaves the machine.
There is no option for a hosted model.

**`pdftotext -layout` extracts the text.** It keeps each table row on one line. The
alternative tried first, markitdown, separated amounts from their descriptions.

**A failed reading gets one retry.** The model writes JSON to a fixed schema. Sometimes it
stalls under that constraint, so 60 seconds of silence ends the attempt and billsniff asks
again without the constraint. The retry counts only if it passes the Totals Oracle and every
amount in it is printed on the page. It cannot "correct" an Invoice that is wrong on paper.

**Similar wording is not enough to match.** "Hotel single room" and "Hotel double room" look
almost identical to an embedding. When two lines differ by a word that is rare in this Event,
the unit price has to settle it. Otherwise the line goes to Needs Review. Rare words are
found from the Event's own text, so there is no word list to maintain.

**A vague line goes to a person.** If a billed line resembles nothing closely but all its
words appear in a Budget Line ("Transfer" against "Airport transfer, coach"), it goes to Needs
Review instead of being called Unbudgeted.

**A Supplier is named only on evidence.** When two Suppliers bill the same Budget Line, the
report names whoever billed more than was agreed with them. If the Budget named no Supplier,
the report says so and blames nobody.

**Some Invoices must not count.** Repeats and other currencies are left out and listed. An
Invoice quoting another Offer is flagged but still counted, because mistyped references are
common and hiding real costs would be worse.

**The AI summary is checked.** Every number and company name in it must appear in the
Findings. If not, billsniff asks once more, then leaves the summary out.

## Matching settings

These are in `config.py`. A score is half embedding similarity and half shared words.

| Setting | Value | Meaning |
|---|---|---|
| `MATCH_AUTO_THRESHOLD` | 0.65 | At or above this, a match may be accepted |
| `MATCH_CANDIDATE_THRESHOLD` | 0.60 | Below this, there is no match |
| `DISCRIMINATIVE_IDF_THRESHOLD` | 0.5 | How rare a word must be to separate two lines |

The thresholds were set on the sample event, where the hardest correct match scores 0.69 and
the closest wrong one 0.56.

## Limits

- Scanned invoices are not supported, because there is no text to read.
- The Totals Oracle checks arithmetic. A wrong supplier name or headcount can pass it.
- Amounts in different currencies are never converted.
- One folder is one Event. There is no view across Events.
