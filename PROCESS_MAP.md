# Zamp AI Solutions Analyst — Case Study (PS-1: Invoice Processing)
**Candidate:** Kavya Soni  
**Email Subject (Day 1):** `ASA Case Study — Kavya Soni — PS-1`

---

## 1. Why PS-1 is the Optimal Choice
1. **Core Zamp Domain:** Finance & Accounts Payable (AP) automation is Zamp's flagship operational problem—easy for interviewers to evaluate deeply.
2. **Leverages Your Exact Background:**
   - **AlphaSense (Internal Tools Admin Portal / Control Plane):** The UI is designed like an enterprise AP Operations Control Plane—clear live stage execution, audit trail, policy configuration, and run history dashboard.
   - **BITS TEC & MERN:** Clean React + Tailwind CSS frontend paired with a fast Python/FastAPI backend.
   - **AI/RAG Experience:** Hybrid architecture—deterministic rules for math, tolerances, duplicate detection, and PO state, paired with AI/LLM structured extraction (Gemini/OpenAI optional, with a zero-dependency local PDF/OCR fallback so it *never* fails during a live demo).

---

## 2. Process Map (Paper Design Before Code)

### Input
- **Vendor Invoice PDF** (uploaded via UI or selected from pre-loaded demo scenarios)
- **Procurement System State** (`purchase_orders.json` + `approved_vendors.json` + `invoice_history.json`)

### 5-Stage Pipeline
1. **Stage 1 — Ingestion & Document Profiling**
   - Compute SHA-256 file hash (exact file duplicate check).
   - Inspect PDF pages: extract embedded text (`pypdf`/`pdfplumber`) vs. detect scanned/image-only PDF (fallback to OCR/image text extraction).
   - Output: `doc_type` (`native_pdf` | `scanned_pdf`), raw text, page count, ingestion latency.

2. **Stage 2 — Structured Field Extraction**
   - Extract: `vendor_name`, `vendor_tax_id`, `invoice_number`, `invoice_date`, `due_date`, `po_reference` (explicit or implied), `currency`, `line_items[]` (description, qty, unit_price, amount), `subtotal`, `tax_amount`, `total_amount`, `tax_mode` (`separated` | `embedded` | `none`).
   - Uses **LLM Structured Extraction** (if `GEMINI_API_KEY` or `OPENAI_API_KEY` is provided in UI/env) OR **Deterministic Layout-Aware Parser** (always works offline/live with zero API failure risk).
   - Tracks per-field confidence scores & flags missing critical fields (`invoice_number`, `invoice_date`, `total_amount`).

3. **Stage 3 — Vendor & PO Matching**
   - **Vendor Verification:** Normalize vendor name/tax ID against `approved_vendors.json`. Flag unapproved/unknown vendors.
   - **PO Resolution:**
     - *Explicit Match:* Invoice cites `PO-2026-XXXX` -> lookup in `purchase_orders.json`.
     - *Implied Match:* No PO number on invoice -> fuzzy match by `vendor_id` + line item descriptions / open PO balance.
     - *Split / Partial PO Tracking:* Check `already_invoiced_amount` on that PO to compute `remaining_po_balance`.

4. **Stage 4 — Validation & Policy Engine**
   - **Rule 1 (Completeness):** Are `invoice_number`, `invoice_date`, and `total_amount` present?
   - **Rule 2 (Duplicate Detection):** Has `(vendor_id, invoice_number)` or exact file hash already been processed?
   - **Rule 3 (Line-Item Math Reconciliation):** Does `sum(line_items) + tax == total_amount` (within $0.02 rounding)? Handles both itemized and bundled/embedded-tax invoices.
   - **Rule 4 (PO Tolerance Threshold):**
     - `variance = invoice_total - remaining_po_balance`
     - Within policy tolerance (`<= 2%` AND `<= $150` overage, or `<= remaining_po_balance` for split invoices) -> `PASS`
     - Minor overage (`2%–5%`) -> `FLAG_REVIEW`
     - Major overage (`> 5%` or `> $500`) -> `REJECT / HOLD`

5. **Stage 5 — Decision & Explainable Audit Output**
   - **Outcomes:**
     - `AUTO_APPROVED` — Clean match, within tolerance, all checks pass. Ready for ERP payment queue.
     - `NEEDS_REVIEW` — Ambiguous/implied PO match, minor variance within escalation band, or low-confidence scanned extraction. Routed to AP Analyst with exact questions/diff.
     - `REJECTED` — Duplicate invoice, unapproved vendor, missing critical fields, or exceeds hard PO cap. Includes ready-to-send vendor rejection/clarification draft.

---

## 3. Designed Scenarios (1 Happy Path + 4 Non-Trivial Edge Cases)

1. **Happy Path — Clean Native PDF (`INV-2026-1042.pdf`)**
   - **Vendor:** CloudScale Infrastructure Inc. (Approved)
   - **Scenario:** Explicit `PO-2026-0881`, itemized lines, separated 8% tax, exact match to PO ($4,320.00).
   - **Decision:** `AUTO_APPROVED`

2. **Edge Case 1 — Split PO / Partial Invoicing + Minor Price Variance (`INV-2026-1099.pdf`)**
   - **Vendor:** Apex Logistics Partners (Approved)
   - **Scenario:** `PO-2026-0912` is for $10,000.00. Invoice #1 ($6,000.00) was already paid. Now Invoice #2 arrives for $4,075.00 ($75 / 1.875% over remaining $4,000.00 balance due to fuel surcharge).
   - **Why non-trivial:** Naive systems compare $4,075 against $10,000 and auto-approve without tracking cumulative PO burn, OR reject any overage. Our system tracks cumulative PO spend ($6,000 + $4,075 = $10,075), sees it's within the 2% / $150 tolerance policy, and `AUTO_APPROVED` with a **Tolerance Applied** note.

3. **Edge Case 2 — Implied PO + Embedded Tax + Scanned Image PDF (`INV-SCAN-774.pdf`)**
   - **Vendor:** Meridian Design Studio (Approved)
   - **Scenario:** Scanned image-based PDF (no selectable text layer), no explicit PO number written, bundled services ("Q4 Brand & UX Retainer - Tax Included").
   - **Why non-trivial:** Tests OCR/image extraction, implied PO matching (matches open `PO-2026-0904` for Meridian Design Studio by vendor + Q4 Retainer description + amount), and embedded tax handling. Because it's a scanned PDF with an *implied* PO match, policy routes it to `NEEDS_REVIEW` for 1-click human confirmation rather than blind auto-approval.

4. **Edge Case 3 — Duplicate Invoice Detection (`INV-2026-1042-RESEND.pdf`)**
   - **Vendor:** CloudScale Infrastructure Inc.
   - **Scenario:** Vendor re-sends the same invoice number `INV-2026-1042` with a slightly different PDF filename/timestamp (so simple file-hash dedup wouldn't catch it!).
   - **Why non-trivial:** Catches semantic duplicate on `(vendor_id, invoice_number)` + amount, immediately `REJECTED` as `DUPLICATE_INVOICE` and links to the original processed run ID.

5. **Edge Case 4 — Missing Critical Fields & Math Mismatch (`INV-MESSY-003.pdf`)**
   - **Vendor:** VoltEdge Supplies Ltd.
   - **Scenario:** Missing `invoice_number` and `invoice_date`, plus line items sum to $2,100.00 while stated total is $2,450.00 (unexplained $350 discrepancy).
   - **Why non-trivial:** Instead of crashing or hallucinating a number, the pipeline halts auto-approval, marks `REJECTED`, lists exact missing/mismatched fields, and auto-generates a clear vendor clarification email.
