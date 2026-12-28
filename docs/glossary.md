# Glossary

The words this project uses, each with one meaning. The code uses the same names.

## The event and what was agreed

**Event**:
A single trip or gathering run for a client, with one Budget and many Invoices. The unit of
reconciliation — never reconcile one Invoice in isolation.

**Offer**:
The priced proposal agreed with the client, identified by an offer reference that Invoices
quote back. The origin of the Budget.

**Budget**:
The set of Budget Lines derived from the Offer, representing what the Event is expected to
cost.

**Budget Line**:
One agreed item: a named service, a quantity, a unit price, a VAT rate, and the Supplier
expected to provide it.

**Supplier**:
An organisation providing a service for the Event. A Supplier may invoice for services the
Budget attributed to someone else, or may not appear in the Budget at all.

**Involved Supplier**:
A Supplier whose Invoice Lines appear on a Finding. Involvement is presence, not fault: a
Supplier that billed exactly what was agreed is involved in the Finding covering that
Budget Line.

**Implicated Supplier**:
A Supplier that billed more than was agreed with it on a Budget Line. Implication is decided
by arithmetic, never presumed: the Supplier the Budget named is implicated only if it
overbilled, and a Supplier the Budget never named is implicated for everything it billed.
Only an Implicated Supplier is a Supplier to call.

**Unattributed**:
The state of a Finding whose Budget Line named no Supplier, so no Supplier can be shown to
have departed from an expectation and no Implicated Supplier can be named. Distinct from
having no Implicated Supplier because every Supplier billed within its agreement: there is
nobody to call either way, but only one of the two means the Offer could not answer the
question. Reported plainly rather than apportioned by a heuristic the Budget never supports.

**Supplier Excess**:
What one Supplier billed on a Budget Line, against what was agreed with it: the whole
agreed amount if the Budget named that Supplier, nothing if it did not. Signed — a
Supplier that billed under the agreement carries a negative one. The Supplier Excesses
on a Budget Line sum to that line's own net difference, so a Cross-Supplier Duplicate
can be attributed per Supplier without its impact being split or counted twice.

**Implicated Excess**:
A positive Supplier Excess: the amount one Supplier billed over what was agreed with it.
It is what makes that Supplier an Implicated Supplier. Never added into the Variance —
the Finding already carries that whole, and only the signed Supplier Excesses sum to it.

**Participant Count**:
The number of people the Event is priced for. May differ between the Budget and what
Suppliers state.

## What was billed

**Invoice**:
One document from one Supplier requesting payment for an Event, stating its own line items
and its own totals.

**Invoice Line**:
One billed item: a description, a quantity, a unit price, a VAT rate, and a net amount.

**Quarantined**:
The state of a document excluded from the reconciliation: an Invoice whose stated totals
do not agree with its own line items, or a document that never became an Invoice at all
(unreadable PDF, malformed payload). Quarantined billing contributes to no figure, and is
always shown to the project manager with the reason it was excluded.

**Excluded**:
The state of an Invoice that reads correctly but must not be counted: a Duplicate Invoice or
a Currency Mismatch. Like Quarantined billing it contributes to no figure and is always shown
with the reason. Distinct from Quarantined because nothing is wrong with the reading.

## Relating the two

**Reconciled Budget Line**:
One Budget Line together with everything billed against it: the Invoice Lines bound to it,
the Supplier that billed each, and each Supplier's Supplier Excess. One exists for every
Budget Line — a line nothing was billed against is a Reconciled Budget Line carrying no
billing, never an absent entry. The unit the report reads.

**Match**:
Internal to matching: a binding of one Budget Line to the Invoice Lines that pay for it,
of which a Reconciled Budget Line is the richer form. A Match may span several
Invoices and several Suppliers.

**Needs Review**:
The state of an Invoice Line that could not be bound to a Budget Line with confidence. Always
shown to the project manager rather than resolved silently.

**Variance**:
The monetary difference between what was invoiced and what was budgeted for an Event,
measured net of VAT. Counts only Invoices that passed the Totals Oracle — a Quarantined
Invoice contributes nothing to the Variance.

## What the project manager is told

**Finding**:
One reported difference between the Budget and the Invoices, belonging to exactly one class.
The unit the project manager reads and acts on.

**Money Finding**:
A Finding carrying a signed monetary impact, which contributes to the Variance.

**Integrity Finding**:
A Finding meaning the Budget and reality disagree about a fact rather than an amount. Never
carries a signed monetary impact and never enters the sum of Money Findings. It may carry an
amount for context — Not Invoiced carries the outstanding exposure — but that amount is
never presented as an overspend or a saving.

## Classes of Finding

**Quantity Variance** (Money):
More or less was billed than budgeted, counting every Supplier's billing for that Budget Line
together.

**Price Variance** (Money):
A Supplier charged a different unit price than the Offer agreed.

**Unbudgeted Line** (Money):
An Invoice Line with no corresponding Budget Line.

**Cross-Supplier Duplicate** (Money):
One Budget Line billed by more than one Supplier — each Invoice looking correct on its own.
When it fires, its impact is that Budget Line's entire net excess: it subsumes Quantity
Variance and Price Variance for that line, so exactly one Money Finding attributes it. Where
the Implicated Excesses single out one Supplier, the Finding says so; where the Budget named
no Supplier for the line, the excess is reported as unattributed rather than apportioned.

**Not Invoiced** (Integrity):
A Budget Line no Supplier has billed for yet. Outstanding exposure, never a saving.

**VAT Rate Mismatch** (Integrity):
A Supplier applied a different VAT rate than the Budget assumed. Reported once for the Event,
never per line.

**Headcount Mismatch** (Integrity):
The sources disagree about how many people the Event was for. The Budget's Participant Count
is one source, each Invoice is another, and the Budget's own Line quantities are a third —
which may contradict its Participant Count. The Finding states the disagreement and names no
culprit.

**Supplier Mismatch** (Integrity):
A service the Budget attributed to one Supplier was invoiced by another. Distinguishes
substitution, where the budgeted Supplier billed nothing, from addition, where it billed too
— the project manager acts on these differently.

**Unmatched Needs Review** (Integrity):
An Invoice Line in the Needs Review state, reported as a Finding so the project manager sees
it. Carries the line's net amount as unattributed billing, never as an impact.

**Extraction Quarantined** (Integrity):
A Quarantined Invoice, reported as a Finding so the project manager knows the reconciliation
excludes it.

**Duplicate Invoice** (Integrity):
The same Supplier and invoice number received more than once. The first copy that passes the
Totals Oracle counts and the rest are Excluded. Two Suppliers sharing a number is not one.
Distinct from Cross-Supplier Duplicate, which is one service billed by two Suppliers.

**Currency Mismatch** (Integrity):
An Invoice stating a currency the Budget does not use. Excluded, because adding unconverted
amounts would corrupt every figure.

**Offer Mismatch** (Integrity):
An Invoice quoting an offer reference other than this Event's. Flagged but still counted: a
mistyped reference is common, and dropping real billing over one would hide cost.
