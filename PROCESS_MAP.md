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

**Reject** if any of: missing invoice number/date/vendor/total; vendor not approved; tax ID differs from the
vendor record; no matching PO; PO belongs to another vendor; currency differs from the PO; total is zero or
negative; duplicate (same file, or same vendor + invoice number ignoring punctuation); line items do not add up;
overage above the review band (5%).

**Send to a person** if any of: a field could not be found (and is not printed as missing); a scan fails any
check other than duplicate; some amount lines could not be read; the page is a credit note, pro forma, quote or
statement, or shows it is already paid; another currency is mentioned; more than one PO is cited; the AI read a total or invoice number that is not printed on the page; the vendor matched by tax ID but not by name; the cited PO does not exist but the line items fit another of that vendor's POs; the total cannot be checked; quantity x price differs from the line amount; the invoice date is unreadable or in the future; the layout could not be read; same vendor, amount and date as an earlier invoice; PO was implied; document was scanned; overage is between the tolerance
(2% and $150) and 5%; amount is above the $25,000 auto-approval limit.

**Auto-approve** otherwise. A person's approval re-checks the PO balance before paying.

## Why rules decide and AI only reads
Reading messy documents is where a model helps. Whether to release money must be repeatable and explainable,
so no model takes part in the decision.

## Assumptions
- One currency per PO; no FX conversion.
- Tax is checked for arithmetic only, not for the correct rate.
- Bank account details are not verified.

## Known limits, and what I would build next
- The rule-based parser is tuned to tabular invoices. Layouts it cannot read go to a person; partly read ones may still be rejected;
  a Gemini key handles far more layouts. Next: per-field confidence.
- State is a JSON file behind an in-process lock (one server only) and resets on redeploy. Next: Postgres.
- No login: anyone with the link can approve, change policy or reset. Next: auth and roles.
- No email intake or ERP sync yet.
