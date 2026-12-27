# AP Invoice Control Plane

Takes a vendor invoice PDF and returns a reasoned decision: **pay**, **ask a person** or **reject**, with every
step visible. Built for the Zamp AI Solutions Analyst case study, PS-1.

**Live demo:** https://zamp-asa-ps1-production.up.railway.app

## For an AP manager
Clean invoices that match an approved purchase order are approved on their own. Anything uncertain (a scan, a
missing PO number, a small overspend, a possible resend) waits for a person, who can open the invoice and decide.
Anything clearly wrong is rejected with a draft note to the vendor; anything we may have misread goes to a person. Every decision records why.

## Try it
Press **Reset**, then run the scenarios in this order (the duplicate needs the happy path first):

| Scenario | Expected | What it shows |
|---|---|---|
| Clean native PDF | Auto-approved | The straight-through path |
| Split PO with fuel surcharge | Auto-approved | Compares with the *remaining* balance, within tolerance |
| Scanned PDF, no PO number | Needs review | OCR, implied PO match, human confirmation |
| Resent invoice | Rejected | Duplicate found despite a different file |
| Missing fields, bad math | Rejected | Clear reasons and a vendor note |

## How it decides
Reading the document and deciding on payment are separate. A layout parser (or Gemini, if you supply a key) reads;
deterministic rules decide. The rules, assumptions and known limits are in [PROCESS_MAP.md](PROCESS_MAP.md).

## Run it
```bash
cd frontend && npm ci && npm run build
cd ../backend && pip install -r requirements.txt
uvicorn main:app --port 8000      # http://localhost:8000
python test_suite.py              # resets the demo data
```
Scanned PDFs need Tesseract on Linux/macOS (included in the Dockerfile); Windows uses its built-in OCR.

## Demo limits
No login, JSON-file storage on one server, data resets on redeploy. **Do not upload real invoices**: anyone with
the link can see runs and their documents.
