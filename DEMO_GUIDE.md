# Zamp AI Solutions Analyst — Case Study Submission & Demo Guide
**Candidate:** Kavya Soni  
**Selected Problem Statement:** PS-1 · Finance / AP — Invoice Processing (PDF to Decision)

---

## Day 1 Action (Send Today!)
Reply to your Zamp hiring coordinator with:
- **Subject:** `ASA Case Study — Kavya Soni — PS-1`
- **Body (short & crisp):**
  > Hi [Coordinator Name],  
  > I've reviewed all three problem statements and I'm choosing **PS-1: Invoice processing — from PDF to decision**.  
  > Looking forward to sharing the working build and 5-minute walkthrough on Day 7.  
  > Best,  
  > Kavya Soni

---

## How to Run Locally (For Loom Video & Live Interview)
Run this single command in PowerShell (or run `.\start_app.ps1`):
```powershell
cd C:\Users\kavya\.gemini\antigravity\scratch\zamp-asa-ps1\backend
python -m uvicorn main:app --host 127.0.0.1 --port 8000
```
Then open: **http://127.0.0.1:8000**

> **Optional:** Click **"Local OCR + Rules Mode"** in the top-right header to paste a Gemini API key if you want to demo live Gemini 2.5 Flash Vision extraction on arbitrary uploaded PDFs. Without a key, the system uses **PyMuPDF + Windows Built-in OCR + Layout-Aware Rules**, so it works 100% offline/live with zero API failure risk.

---

## 5-Minute Demo Video Script (Loom)

### 0:00 – 0:45 | Problem Framing & Architecture
- *"Hi, I'm Kavya. For PS-1, I built an AP Invoice Control Plane that takes real vendor PDFs—clean or scanned—and runs them through a 5-stage pipeline against a live procurement PO ledger."*
- *"I deliberately used a hybrid design: deterministic rules for math, duplicate detection, and PO tolerance policies (where 100% precision matters), paired with OCR/LLM extraction for messy PDFs."*

### 0:45 – 1:45 | Run 1: Happy Path (`INV-2026-1042.pdf`)
- Click **Run Live** on **Happy Path · Clean Native PDF**.
- Point out the 5 stages streaming live:
  1. Ingestion classifies it as a native text PDF.
  2. Extraction pulls 3 line items, 8% separated tax, and `$4,320.00` total.
  3. Vendor & PO Matching verifies CloudScale and `PO-2026-0881`.
  4. Policy Engine passes all 4 checks.
  5. Decision: **`AUTO_APPROVED`**.

### 1:45 – 2:45 | Run 2: Edge Case 1 — Split PO + Tolerance (`INV-2026-1099.pdf`)
- *"In real AP, vendors split one PO across multiple invoices. `PO-2026-0912` is $10,000, with $6,000 already paid."*
- Click **Run Live** on **Edge Case 1**.
- Show that the invoice is `$4,075.00` (a `$75` / `1.88%` fuel surcharge over the remaining `$4,000` balance).
- Because it's within the `2% / $150` policy threshold, it **`AUTO_APPROVED`** with a tolerance audit note—without blindly comparing against the original `$10,000` PO!

### 2:45 – 3:45 | Run 3: Edge Case 2 — Scanned PDF + Implied PO (`INV-SCAN-774.pdf`)
- Click **PDF** first to show it's a rasterized image PDF (0 selectable text), then click **Run Live**.
- Show Stage 1 triggers **Windows OCR** (or Gemini Vision), Stage 3 does **Implied PO Matching** (no PO number on the invoice, matched via vendor + "Brand & UX Retainer" keywords to `PO-2026-0904`), and handles **embedded tax**.
- Decision: **`NEEDS_REVIEW`** — click **Approve & Pay** to demonstrate the human-in-the-loop resolution updating the PO ledger.

### 3:45 – 4:30 | Run 4 & 5: Semantic Duplicate + Messy Math (`INV-2026-1042-RESEND.pdf` & `INV-MESSY-003.pdf`)
- Run **Edge Case 3**: *"Same invoice number, different filename and hash—caught by semantic `(vendor, invoice_number)` dedup -> `REJECTED`."*
- Run **Edge Case 4**: *"Missing invoice number & date, plus line items sum to $2,100 vs $2,450 stated total -> `REJECTED` with an auto-generated vendor clarification email."*

### 4:30 – 5:00 | Dashboard & PO Ledger
- Switch to the **Dashboard** tab to show the KPI summary, clickable run history, and live PO remaining balances.

---

## Likely Interview Questions & Talking Points
1. **Why not let an LLM make the final approval decision?**  
   *LLMs are great at unstructured extraction (messy PDFs, implied POs), but terrible at deterministic arithmetic and auditability. Separating extraction (AI/OCR) from policy evaluation (deterministic rules) gives non-technical AP buyers an exact, auditable reason for every decision.*
2. **How would you deploy this to production?**  
   *Swap JSON state for PostgreSQL (with row-level locking on PO balances), add an email ingestion webhook (e.g., SendGrid/Gmail API) to auto-trigger runs, and plug in ERP sync (NetSuite/QuickBooks) on `AUTO_APPROVED`.*
