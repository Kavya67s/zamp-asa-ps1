# Process map: PS-1, invoice PDF to decision

```
PDF → 1 Profile → 2 Extract → 3 Match → 4 Check → 5 Decide → AUTO_APPROVED | NEEDS_REVIEW | REJECTED
```

| Stage | What happens |
|---|---|
| 1 Ingestion | SHA-256 hash, corrupted-file guard, native text vs scanned image (OCR) |
| 2 Extraction | Rule-based layout parser, or Gemini 2.5 Flash when a key is supplied. Model output is type-checked |
| 3 Matching | Approved vendor (exact name/alias or tax ID). PO cited on the invoice, else implied from vendor + line items |
| 4 Policy | Deterministic rules below |
| 5 Decision | Outcome, plain-English reason, vendor email draft when the system rejects, audit JSON |

## Decision rules

The rule behind all of them: **reject only what was fully read. When unsure, ask a person.**

**Reject** if any of: a field is printed as missing; vendor not approved; tax ID differs from the vendor record;
no matching PO; PO belongs to another vendor; currency differs from the PO; total is zero or negative; duplicate
(same file, or same vendor + invoice number ignoring punctuation); the total does not add up and every line was
understood; overage above the review band (5%).

**Send to a person** (no email goes to the vendor) if any of:
- *We may have misread it:* a field was not found; some amount lines were not understood; the layout could not be
  read; the AI read something that is not on the page; a scan fails any check other than duplicate.
- *It may not be payable:* credit note, pro forma, quote, statement, order confirmation, cancelled or draft; shows
  a deposit or payment already made; holds more than one invoice; dated over a year ago or in the future.
- *It does not quite fit:* another currency or a second PO is mentioned; the goods do not look like the PO; the
  vendor matched by tax ID but not by name; the cited PO does not exist; PO was implied; document is a scan;
  quantity x price differs from the line amount; same vendor and amount as an earlier invoice with a matching number or date;
  no line items could be read; a person previously rejected the same invoice.
- *Policy:* overage between the tolerance (2% and $150) and 5%; amount above the $25,000 auto-approval limit.

Approving a doubtful document needs a written reason, kept in the audit trail. A scan or an implied PO is a
one-click confirmation.

**Auto-approve** otherwise. A person's approval re-checks the PO balance before paying.

## Why rules decide and AI only reads
Reading messy documents is where a model helps. Whether to release money must be repeatable and explainable,
so no model takes part in the decision.

## Assumptions
- One currency per PO; no FX conversion.
- Tax is checked for arithmetic only, not for the correct rate.
- Bank account details are not verified.

## Known limits, and what I would build next
- The rule-based parser is tuned to tabular invoices. It holds some good invoices it cannot fully read (unusual column order, label
  rows above value rows). Next: let the reviewer correct a field and re-run the rules.
- Amounts written in words are not compared with the figures.
- State is a JSON file behind an in-process lock (one server only) and resets on redeploy. Next: Postgres.
- No login: anyone with the link can approve, change policy or reset. Next: auth and roles.
- No email intake or ERP sync yet.
