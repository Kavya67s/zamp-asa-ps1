import hashlib
import json
import os
import re
import time
import threading
import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Generator

import pymupdf  # PyMuPDF

from ocr_helper import call_gemini_extract, run_local_ocr

BASE_DIR = os.path.dirname(__file__)
DB_PATH = os.path.join(BASE_DIR, "data", "procurement_db.json")
STATE_PATH = os.path.join(BASE_DIR, "data", "runtime_state.json")
# Serialises every read-modify-write of the ledger so two runs cannot spend the same PO balance.
STATE_LOCK = threading.RLock()


def load_seed_db() -> dict:
    with open(DB_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_state() -> dict:
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return reset_state()


def save_state(state: dict) -> None:
    # Write then swap, so a reader never sees a half-written ledger.
    tmp = f"{STATE_PATH}.{uuid.uuid4().hex}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2, allow_nan=False)
    os.replace(tmp, STATE_PATH)


def reset_state() -> dict:
    seed = load_seed_db()
    state = {
        "policy": seed["policy"],
        "approved_vendors": seed["approved_vendors"],
        "purchase_orders": seed["purchase_orders"],
        "runs": [
            {
                "run_id": item["run_id"],
                "filename": f"{item['invoice_number']}.pdf",
                "file_hash": item["file_hash"],
                "processed_at": item["processed_at"],
                "decision": item["decision"],
                "vendor_name": "Apex Logistics Partners",
                "invoice_number": item["invoice_number"],
                "po_number": item["po_number"],
                "total_amount": item["total_amount"],
                "summary": "Seeded prior installment against PO-2026-0912 ($6,000.00 of $10,000.00).",
                "stages": [],
                "extracted": {
                    "vendor_name": "Apex Logistics Partners",
                    "invoice_number": item["invoice_number"],
                    "po_reference": item["po_number"],
                    "total_amount": item["total_amount"],
                },
                "human_resolution": None,
            }
            for item in seed["processed_invoices_seed"]
        ],
    }
    save_state(state)
    return state


def _parse_money(val: str) -> float | None:
    if not val:
        return None
    cleaned = re.sub(r"[^\d.\-]", "", val)
    try:
        return round(float(cleaned), 2)
    except ValueError:
        return None


def _norm(val) -> str:
    return re.sub(r"[^a-z0-9]", "", str(val or "").lower())


def _norm_name(val) -> str:
    text = str(val or "").lower()
    for long, short in (("limited", "ltd"), ("incorporated", "inc"), ("corporation", "corp")):
        text = re.sub(rf"\b{long}\b", short, text)
    return _norm(text)


def _to_number(val) -> float | None:
    if isinstance(val, (int, float)):
        return round(float(val), 2)
    return _parse_money(val) if isinstance(val, str) else None


def parse_invoice_date(val) -> date | None:
    text = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", str(val or "").strip(), flags=re.IGNORECASE)
    for fmt in ("%m/%d/%y", "%d-%b-%y", "%B %d %Y", "%b %d %Y", "%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y",
                "%d %b %Y", "%d %B %Y", "%d-%b-%Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def normalize_currency(val) -> str:
    text = str(val or "").strip().upper().rstrip(".")
    return {"": "USD", "$": "USD", "US$": "USD", "€": "EUR", "£": "GBP", "₹": "INR", "RS": "INR"}.get(
        text, text.rstrip(" $€£₹") or "USD"
    )


def amount_in_text(amount: float, text: str) -> bool:
    flat = text.replace(",", "")
    forms = [f"{amount:.2f}"] + ([f"{int(amount)}"] if float(amount).is_integer() else [])
    return any(re.search(rf"(?<![\d.]){re.escape(f)}(?!\d|\.\d)", flat) for f in forms)


def sanitize_extraction(ex: dict) -> dict:
    """LLM output is untrusted: force numbers to be numbers and text to be text."""
    out = dict(ex)
    for k in ("subtotal", "tax_amount", "total_amount", "adjustments"):
        out[k] = _to_number(out.get(k))
    for k in ("vendor_name", "vendor_tax_id", "invoice_number", "invoice_date", "due_date", "po_reference", "currency"):
        out[k] = str(out[k]).strip() if out.get(k) else None
    items = out.get("line_items") if isinstance(out.get("line_items"), list) else []
    out["line_items"] = [
        {
            "description": str(li.get("description") or ""),
            "qty": li.get("qty"),
            "unit_price": _to_number(li.get("unit_price")),
            "amount": _to_number(li.get("amount")),
        }
        for li in items
        if isinstance(li, dict)
    ]
    return out


def match_vendor(vendors: list, name, tax_id) -> tuple[dict | None, bool]:
    """Exact match on normalised legal name/alias, or on tax ID. Returns (vendor, tax_id_conflict)."""
    n, t = _norm_name(name), re.sub(r"\D", "", str(tax_id or ""))
    by_tax = next((v for v in vendors if t and t == re.sub(r"\D", "", v["tax_id"])), None)
    by_name = next((v for v in vendors if n and n in [_norm_name(x) for x in [v["name"], *v.get("aliases", [])]]), None)
    conflict = bool(t and by_name and re.sub(r"\D", "", by_name["tax_id"]) != t)
    return by_name or by_tax, conflict


def page_rows(page) -> str:
    """Rebuild visual rows from word positions, so a label and its value share a line
    even when the PDF stores them as separate columns."""
    rows: list[list] = []
    for w in sorted(page.get_text("words"), key=lambda w: (w[1] + w[3]) / 2):
        mid = (w[1] + w[3]) / 2
        if rows and abs(mid - rows[-1][0]) <= 3:
            rows[-1][1].append(w)
        else:
            rows.append([mid, [w]])
    return "\n".join(" ".join(w[4] for w in sorted(words, key=lambda w: w[0])) for _, words in rows)


MONEY = r"(?<![\d,.])(?:[$€£₹][ \t]*)?\d[\d,]*\.\d{2}(?![\d,.%])|[$€£₹][ \t]*\d[\d,]*(?![\d,.%])"
TAX_ROW = re.compile(r"^(?:(?:state|sales|local)\s+)?(?:tax|vat|gst|cgst|sgst|igst|hst)\b(?!\s*(?:id\b|reg|no\b|number|invoice|#))", re.IGNORECASE)
CHARGE_ROW = re.compile(
    r"^(?:early[ \-]payment\s+|volume\s+|fuel\s+)?(discount|shipping|freight|handling|delivery|service fee|surcharge)\b",
    re.IGNORECASE,
)
TOTAL_ROW = re.compile(
    r"^(?:sub[ \-]?total|total|grand total|invoice total|amount due|balance due|net payable|amount payable|amount paid|currency)\b",
    re.IGNORECASE,
)
# A row that is only a label and one amount ends the item table ("Total Care plan 1 $5 $5" does not).
TABLE_END = re.compile(
    r"^(?:(?:sub[ \-]?total|grand total|total(?: due| amount| payable)?|amount due)|(?:sales |state )?(?:tax|vat|gst))"
    r"\s*(?:\([^)]*\))?\s*:?\s*(?:[A-Z]{3}\s*)?[$€£₹]?\s*[\d,]+(?:\.\d{2})?(?:\s*[A-Z]{3})?$",
    re.IGNORECASE,
)


def last_amount(row: str) -> float | None:
    found = re.findall(MONEY, row)
    return _parse_money(found[-1]) if found else None


def vendor_wording(problem: str) -> str:
    """The reviewer sees our exact reason; the vendor gets one that reveals nothing internal."""
    for start, message in (
        ("PO overage", "The total is higher than the value remaining on the purchase order."),
        ("Tax ID", "The tax ID on the invoice does not match our records."),
        ("Vendor '", "We could not match this invoice to a registered supplier account."),
        ("No matching", "We could not match this invoice to a purchase order."),
        ("No purchase order", "We could not match this invoice to a purchase order."),
        ("PO ", "The purchase order on this invoice could not be matched to your account."),
        ("Duplicate", "We have already received an invoice with this number."),
    ):
        if problem.startswith(start):
            return message
    return problem


def money(value: float) -> str:
    return f"-${abs(value):,.2f}" if value < 0 else f"${value:,.2f}"


def parse_line_items(rows: str) -> tuple[list, int, set]:
    """Items under the table header. Every other row with an amount must be a known total,
    tax or charge; anything else counts as unread, so it is never silently ignored."""
    items, unread, used, state = [], 0, set(), "before"
    item = re.compile(
        r"^(.+?)\s+(\d[\d,]*(?:\.\d+)?)(?:\s*(?:ea|pcs?|units?|hrs?))?\s+[$€£₹]?\s*([\d,]+\.\d{2})\s+[$€£₹]?\s*([\d,]+\.\d{2})$",
        re.IGNORECASE,
    )
    header = re.compile(r"\b(DESCRIPTION|ITEMS?|SERVICES?|PARTICULARS|PRODUCTS?|DETAILS)\b.*\b(AMOUNT|TOTAL)\b", re.IGNORECASE)
    for ln in (x.strip() for x in rows.splitlines()):
        if state != "totals" and header.search(ln):
            state = "table"
            continue
        if state == "before":
            continue
        if state == "table" and TABLE_END.match(ln):
            state = "totals"
        m = item.match(ln) if state == "table" else None
        if m:
            qty = m.group(2).replace(",", "")
            items.append({
                "description": m.group(1),
                "qty": float(qty) if "." in qty else int(qty),
                "unit_price": _parse_money(m.group(3)),
                "amount": _parse_money(m.group(4)),
            })
            used.add(ln)
        elif (
            # In the table any amount counts; below it only "label ... amount" rows, not sentences.
            re.search(r"\d\.\d{2}\b|[$€£₹]\s?\d", ln) if state == "table"
            else re.search(rf"(?:{MONEY})\)?(?:\s*[A-Z]{{3}})?$", ln)
        ) and not (TAX_ROW.match(ln) or CHARGE_ROW.match(ln) or TOTAL_ROW.match(ln)):
            unread += 1
    return items, unread, used


def deterministic_extract(raw_text: str, rows: str = "") -> dict:
    """
    Layout-aware deterministic parser for structured invoice text (native PDF or OCR output).
    Used when no LLM API key is configured, or as a cross-check fallback.
    """
    rows = rows or raw_text
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

    # Vendor name: typically first non-header line after BILL TO
    def not_a_name(ln: str) -> bool:
        return ln.upper().startswith(("INVOICE", "TAX INVOICE", "BILL TO")) or bool(
            re.match(r"(Page \d|(From|Vendor|Supplier|Sold By)\s*:?$|(Tax ID|EIN|VAT|GSTIN)\b)", ln, re.IGNORECASE)) or bool(re.match(
            r"\W*(credit note|credit memo|debit note|pro[ \-]?forma|statement|receipt|refund|quotation|quote|estimate|"
            r"order confirmation|delivery note|draft|cancelled|void|paid)\W*$", ln, re.IGNORECASE))

    start = 0
    for i, ln in enumerate(lines):
        if ln.upper().startswith("BILL TO:") and ln[8:].strip():
            start = i + 1
            break
    vendor_name = next((ln for ln in lines[start:] if not not_a_name(ln)), None)
    if not vendor_name:
        vendor_name = next((ln for ln in lines if not not_a_name(ln)), None)

    if vendor_name:
        vendor_name = re.sub(r"^(From|Vendor|Supplier|Sold By)\s*:\s*", "", vendor_name, flags=re.IGNORECASE)
        vendor_name = re.split(r"\s+(?=(?:Invoice|Tax ID|Date|Due Date|PO|Reference|Currency)\b)", vendor_name)[0].strip()

    tax_id_pattern = (
        r"\b(?:Tax ID|EIN|VAT|GSTIN)(?:[ \t]*(?:Reg(?:istration)?\.?|No\.?|Number|#))*[ \t]*:?[ \t]*((?=[A-Z0-9\-]*\d{2})[A-Z0-9\-]{7,})"
    )
    tax_ids, buyer_lines = [], 0
    for ln in rows.splitlines():
        if re.match(r"\s*(bill(?:ed)? to|sold to|ship to|customer|buyer)\b", ln, re.IGNORECASE):
            buyer_lines = 5
        elif vendor_name and vendor_name.lower() in ln.lower():
            buyer_lines = 0
        if buyer_lines:
            buyer_lines -= 1
            continue
        for m in re.finditer(tax_id_pattern, ln, re.IGNORECASE):
            if not re.search(r"(customer|buyer|client|your|bill(?:ed)? to)\W*(?:\w+\W*){0,2}$", ln[: m.start()], re.IGNORECASE):
                tax_ids.append(m.group(1))
    value = r"((?:[A-Z]{1,6}[ ])?[A-Z0-9_/\-]*\d[A-Z0-9_/\-]*(?:[ ]\d+\b)*|\[MISSING\])"
    inv_num_match = re.search(r"\b(?:Invoice|Inv)\b\.?[ \t]*(?:#|No\b\.?|Number|ID\b)\s*:?\s*" + value, raw_text, re.IGNORECASE)
    if not inv_num_match:
        inv_num_match = re.search(r"\bInvoice[ \t]+([A-Z0-9_/\-]*\d[A-Z0-9_/\-]{2,})", raw_text, re.IGNORECASE)
    inv_date_match = re.search(r"(?:Invoice Date|Date of Issue|Issue Date|^Date)\b[ \t]*:?\s*((?=[^\n\r]*\d)[^\n\r]+?)(?=\s+Due\b|[\n\r]|$)", raw_text, re.IGNORECASE | re.MULTILINE)
    due_date_match = re.search(r"Due Date:\s*([^\n\r]+)", raw_text, re.IGNORECASE)
    po_match = re.search(r"(?:PO Reference|PO\s*#):\s*(PO-\d{4}-\d+)", raw_text, re.IGNORECASE)
    if not po_match:
        po_match = re.search(r"\b(PO-\d{4}-\d+)\b", raw_text)

    def clean_field(m):
        if not m:
            return None
        val = m.group(1).strip()
        if "[MISSING]" in val.upper() or val in ("-", "N/A", ""):
            return None
        return val

    line_items, unread_rows, item_rows = parse_line_items(rows)

    def money_after(label: str) -> tuple[float | None, str]:
        """Amount following a label, plus whatever sat between them (currency code or symbol)."""
        m = re.search(
            rf"(?:{label})(?:[ \t]*\([A-Z]{{3}}\))?[ \t]*:?[ \t]*(\(|-)?[ \t]*((?:USD|EUR|GBP|INR|Rs\.?)?[ \t]*[$€£₹]?)[ \t]*(-)?"
            r"(\d[\d,]*\.\d{2}(?![\d,.])|(?<=[$€£₹])\d[\d,]*(?![\d,.]))",
            rows,
            re.IGNORECASE | re.MULTILINE,
        )
        if not m:
            return None, ""
        amount = _parse_money(m.group(4))
        return (-amount if (m.group(1) or m.group(3)) else amount), m.group(2).strip().upper()

    subtotal, _ = money_after(r"Sub[ \-]?total")
    total, total_marker = None, ""
    # Most specific label first; a bare "Total" only counts at the start of a line.
    for label in (r"Total Due", r"Amount Due", r"Grand Total", r"Invoice Total", r"Total Amount", r"Total Payable",
                  r"Net Payable", r"Amount Payable", r"Total (?:incl|inc)\.? (?:of )?(?:VAT|GST|tax)", r"Total \((?:incl|inc)[^)\n]*\)", r"Balance Due", r"^Total"):
        total, total_marker = money_after(label)
        if total is not None:
            break

    adjustments, tax_amount, tax_included = 0.0, 0.0, False
    for ln in (x.strip() for x in rows.splitlines()):
        charge, tax = CHARGE_ROW.match(ln), TAX_ROW.match(ln)
        if not (charge or tax):
            continue
        if tax and re.search(r"\bincl(?:uded|\.|usive)?\b", ln, re.IGNORECASE):
            tax_included = True
            continue
        amount = last_amount(ln)
        if amount is None or ln in item_rows:
            continue
        if tax:
            tax_amount += amount
        else:
            negative = charge.group(1).lower() == "discount" or re.search(r"-\s*[$€£₹]?\s*\d|\([$€£₹]?\s*\d[\d,.]*\)", ln)
            adjustments += -amount if negative else amount

    currency_m = re.search(r"Currency:\s*([A-Z]{3})\b", raw_text, re.IGNORECASE)
    currency = currency_m.group(1).upper() if currency_m else normalize_currency(total_marker or ("€" if "€" in raw_text else "£" if "£" in raw_text else "₹" if "₹" in raw_text else ""))

    tax_amount = 0.0 if tax_included else round(tax_amount, 2)
    tax_mode = "embedded" if tax_included else ("separated" if tax_amount > 0 else "none")

    return {
        "vendor_name": vendor_name,
        "vendor_tax_id": tax_ids[0] if tax_ids else None,
        "all_tax_ids": tax_ids,
        "invoice_number": clean_field(inv_num_match),
        "invoice_date": clean_field(inv_date_match),
        "due_date": clean_field(due_date_match),
        "po_reference": clean_field(po_match),
        "currency": currency,
        "line_items": line_items,
        "unread_rows": unread_rows,
        "subtotal": subtotal,
        "adjustments": round(adjustments, 2),
        "tax_amount": tax_amount,
        "tax_mode": tax_mode,
        "total_amount": total,
    }


def process_invoice_stream(
    filename: str,
    pdf_bytes: bytes,
    gemini_api_key: str = "",
) -> Generator[dict, None, None]:
    """
    Executes the 5-stage invoice processing pipeline and yields live stage events.
    """
    state = load_state()
    policy = state["policy"]
    run_id = f"RUN-{uuid.uuid4().hex[:8].upper()}"
    file_hash = hashlib.sha256(pdf_bytes).hexdigest()
    stages_log = []

    def emit_stage(stage_num: int, name: str, status: str, duration_ms: int, details: dict, summary: str):
        entry = {
            "stage": stage_num,
            "name": name,
            "status": status,  # passed | warning | failed
            "duration_ms": duration_ms,
            "summary": summary,
            "details": details,
        }
        stages_log.append(entry)
        return {"event": "stage", "data": entry}

    # =========================================================================
    # STAGE 1: Ingestion & Document Profiling
    # =========================================================================
    t0 = time.perf_counter()
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        if len(doc) == 0:
            raise ValueError("PDF contains 0 pages.")
        if doc.needs_pass:
            raise ValueError("PDF is password protected")
        if len(doc) > 20:
            raise ValueError("PDF has more than 20 pages")
    except Exception as exc:
        d1 = int((time.perf_counter() - t0) * 1000)
        yield emit_stage(
            1,
            "Ingestion & Document Profiling",
            "failed",
            d1,
            {"filename": filename, "error": str(exc)},
            f"Invalid or corrupted PDF: {exc}",
        )
        run_record = {
            "run_id": run_id,
            "filename": filename,
            "file_hash": file_hash,
            "processed_at": datetime.now(timezone.utc).isoformat(),
            "decision": "REJECTED",
            "vendor_name": "Unknown Vendor",
            "invoice_number": "UNREADABLE",
            "po_number": "UNMATCHED",
            "total_amount": None,
            "summary": f"Rejected: Uploaded file '{filename}' could not be parsed as a valid PDF ({exc}).",
            "vendor_email_draft": None,
            "extracted": {},
            "stages": stages_log,
            "human_resolution": None,
        }
        state["runs"].insert(0, run_record)
        save_state(state)
        yield {"event": "complete", "data": run_record}
        return

    def render(page, dpi):
        # Cap the longest side so an oversized page cannot exhaust memory or crash the run.
        longest = max(page.rect.width, page.rect.height) or 1
        return page.get_pixmap(dpi=max(1, min(dpi, int(2500 * 72 / longest))))

    page_count = len(doc)
    raw_text = "\n".join(page.get_text() for page in doc).strip()
    image_count = sum(len(page.get_images()) for page in doc)

    png_bytes = None
    doc_type = "native_pdf"
    ocr_engine_used = None

    rows = "\n".join(page_rows(page) for page in doc)
    # A page picture with only a stamp or footer of text is still a scan.
    picture_page = any(
        abs(pymupdf.Rect(info["bbox"]) & page.rect) > 0.6 * abs(page.rect)
        for page in doc for info in page.get_image_info()
    )
    if picture_page or (image_count > 0 and len(raw_text) < 200 and not re.search(r"\d\.\d{2}", raw_text)):
        doc_type = "scanned_pdf"
        pix = render(doc[0], 160)
        png_bytes = pix.tobytes("png")
        if True:  # local OCR also serves as the fallback if the AI call fails
            ocr_pages = []
            detected_engine = None
            for pg in doc:
                pg_png = render(pg, 160).tobytes("png")
                txt, eng_name = run_local_ocr(pg_png)
                if txt:
                    ocr_pages.append(txt)
                    detected_engine = eng_name
            if ocr_pages:
                raw_text = "\n".join(ocr_pages)
                rows = raw_text
                ocr_engine_used = detected_engine or "Local OCR"
            else:
                ocr_engine_used = "Raster Image (Vision Required)"
    else:
        pix = render(doc[0], 120)
        png_bytes = pix.tobytes("png")

    doc.close()
    d1 = int((time.perf_counter() - t0) * 1000)

    yield emit_stage(
        1,
        "Ingestion & Document Profiling",
        "warning" if doc_type == "scanned_pdf" else "passed",
        d1,
        {
            "filename": filename,
            "file_hash": file_hash[:16] + "...",
            "page_count": page_count,
            "doc_type": doc_type,
            "text_chars": len(raw_text),
            "embedded_images": image_count,
            "ocr_engine": ocr_engine_used or ("Gemini Vision" if doc_type == "scanned_pdf" and gemini_api_key else "Native PDF Layer"),
        },
        f"Classified as {'Scanned Image PDF (OCR applied)' if doc_type == 'scanned_pdf' else 'Native Text PDF'} · {page_count} page(s)",
    )

    # =========================================================================
    # STAGE 2: Structured Field Extraction
    # =========================================================================
    t0 = time.perf_counter()
    extraction_method = "Deterministic Layout Parser"
    extracted = None

    if gemini_api_key:
        llm_res = call_gemini_extract("" if doc_type == "scanned_pdf" else raw_text, png_bytes, gemini_api_key)
        if llm_res:
            extracted = sanitize_extraction(llm_res)
            extraction_method = "Gemini 2.5 Flash (Structured JSON)"

    if not extracted:
        extracted = deterministic_extract(raw_text, rows)
        if doc_type == "scanned_pdf" and ocr_engine_used:
            extraction_method = f"{ocr_engine_used} + Layout Parser"
        if gemini_api_key:
            extraction_method += " (AI unavailable, used local reader)"

    missing_critical = []
    for req_field in ("invoice_number", "invoice_date", "total_amount", "vendor_name"):
        if extracted.get(req_field) in (None, ""):
            missing_critical.append(req_field)

    d2 = int((time.perf_counter() - t0) * 1000)
    yield emit_stage(
        2,
        "Structured Field Extraction",
        "failed" if missing_critical else ("warning" if doc_type == "scanned_pdf" else "passed"),
        d2,
        {
            "extraction_method": extraction_method,
            "extracted": extracted,
            "missing_critical_fields": missing_critical,
            "mandatory_fields_found": f"{4 - len(missing_critical)} of 4",
        },
        (
            f"Could not find: {', '.join(f.replace('_', ' ') for f in missing_critical)}"
            if missing_critical
            else f"Extracted {len(extracted.get('line_items', []))} line item(s), Total {money(extracted.get('total_amount') or 0)} via {extraction_method}"
        ),
    )

    # =========================================================================
    # STAGE 3: Vendor Verification & PO Matching
    # =========================================================================
    t0 = time.perf_counter()
    # Any of the printed tax IDs may be the vendor's (VAT invoices often print both parties').
    tax_id = extracted.get("vendor_tax_id")
    registered = {re.sub(r"\D", "", v["tax_id"]) for v in state["approved_vendors"]}
    tax_id = next((t for t in extracted.get("all_tax_ids") or [] if re.sub(r"\D", "", t) in registered), tax_id)
    matched_vendor, tax_conflict = match_vendor(state["approved_vendors"], extracted.get("vendor_name"), tax_id)
    found_elsewhere = None
    if not matched_vendor:
        # The first line may be a page number or the buyer's block: look for an approved legal name.
        name_lines = {
            _norm_name(re.sub(r"^\s*(from|vendor|supplier|sold by)\s*:", "", part, flags=re.IGNORECASE))
            for ln in raw_text.splitlines() for part in ln.split("|")
        }
        found_elsewhere = next((v for v in state["approved_vendors"] if _norm_name(v["name"]) in name_lines), None)
        matched_vendor = found_elsewhere
        tax_conflict = bool(found_elsewhere and tax_id and re.sub(r"\D", "", tax_id) not in registered)

    matched_po = None
    po_match_type = "none"
    explicit_po = extracted.get("po_reference")

    if explicit_po:
        for po in state["purchase_orders"]:
            if po["po_number"].upper() == explicit_po.upper():
                matched_po = po
                po_match_type = "explicit"
                break

    if not matched_po and matched_vendor:
        # Implied PO matching: look for open POs for this vendor and score item keyword overlap
        vendor_pos = [po for po in state["purchase_orders"] if po["vendor_id"] == matched_vendor["vendor_id"] and po["status"] != "closed"]
        item_text = " ".join(li["description"].lower() for li in extracted.get("line_items", [])) + " " + raw_text.lower()
        best_score = 0
        for po in vendor_pos:
            score = sum(1 for kw in po.get("expected_items", []) if kw.lower() in item_text)
            if score > best_score:
                best_score = score
                matched_po = po
                po_match_type = "implied"

    po_vendor_mismatch = bool(
        matched_po and matched_vendor and matched_po["vendor_id"] != matched_vendor["vendor_id"]
    )

    remaining_po_balance = None
    if matched_po:
        remaining_po_balance = round(matched_po["total_amount"] - matched_po["already_invoiced_amount"], 2)

    d3 = int((time.perf_counter() - t0) * 1000)
    yield emit_stage(
        3,
        "Vendor & PO Matching",
        "failed" if (not matched_vendor or not matched_po or po_vendor_mismatch) else ("warning" if po_match_type == "implied" else "passed"),
        d3,
        {
            "vendor_verified": bool(matched_vendor),
            "matched_vendor": matched_vendor,
            "po_match_type": po_match_type,
            "matched_po": matched_po,
            "remaining_po_balance": remaining_po_balance,
        },
        (
            f"Vendor '{matched_vendor['name']}' verified · {po_match_type.upper()} match to {matched_po['po_number']} (Remaining balance: ${remaining_po_balance:,.2f})"
            if matched_vendor and matched_po and not po_vendor_mismatch
            else "Vendor is not on the approved list"
            if not matched_vendor
            else f"{matched_po['po_number']} belongs to a different vendor"
            if po_vendor_mismatch
            else f"Vendor '{matched_vendor['name']}' verified, but no open purchase order matches"
        ),
    )

    # =========================================================================
    # STAGE 4: Validation & Policy Engine
    # =========================================================================
    t0 = time.perf_counter()
    checks = []
    blockers = []
    warnings = []

    # Check 1: Completeness
    if missing_critical:
        blockers.append(f"Missing mandatory fields: {', '.join(f.replace('_', ' ') for f in missing_critical)}")
        checks.append({"rule": "Mandatory Fields", "status": "FAIL", "detail": f"Missing: {', '.join(f.replace('_', ' ') for f in missing_critical)}"})
    else:
        checks.append({"rule": "Mandatory Fields", "status": "PASS", "detail": "Invoice #, Date, Vendor, and Total present"})

    # Check: Approved vendor + PO ownership. Nothing is payable without both.
    if not matched_vendor:
        blockers.append(f"Vendor '{extracted.get('vendor_name') or 'unknown'}' is not on the approved vendor list")
        checks.append({"rule": "Approved Vendor", "status": "FAIL", "detail": "No approved vendor matches this name or tax ID"})
    elif tax_conflict:
        blockers.append("Tax ID on the invoice does not match the approved vendor record (possible impersonation)")
        checks.append({"rule": "Approved Vendor", "status": "FAIL", "detail": "Name is approved but the tax ID is different"})
    else:
        checks.append({"rule": "Approved Vendor", "status": "PASS", "detail": f"{matched_vendor['name']} is approved"})

    if not matched_po:
        blockers.append("No open purchase order could be matched to this invoice")
        checks.append({"rule": "Purchase Order", "status": "FAIL", "detail": "No matching PO"})
    elif po_vendor_mismatch:
        blockers.append(f"{matched_po['po_number']} was issued to {matched_po['vendor_name']}, not to this vendor")
        checks.append({"rule": "Purchase Order", "status": "FAIL", "detail": "PO belongs to a different vendor"})
    else:
        checks.append({"rule": "Purchase Order", "status": "PASS", "detail": f"{matched_po['po_number']} belongs to this vendor"})

    total_val = extracted.get("total_amount")
    currency = normalize_currency(extracted.get("currency"))
    if matched_po and currency != matched_po.get("currency", "USD"):
        blockers.append(f"Invoice is in {currency} but the PO is in {matched_po.get('currency', 'USD')}")
        checks.append({"rule": "Currency", "status": "FAIL", "detail": f"{currency} vs PO {matched_po.get('currency', 'USD')}"})
    if total_val is not None and total_val <= 0:
        blockers.append("Total is zero or negative (credit notes are handled manually)")
        checks.append({"rule": "Positive Amount", "status": "FAIL", "detail": f"Total {money(total_val)}"})

    if matched_vendor and _norm_name(extracted.get("vendor_name")) not in [
        _norm_name(x) for x in [matched_vendor["name"], *matched_vendor.get("aliases", [])]
    ]:
        how = "" if found_elsewhere else " by tax ID only"
        warnings.append(f"Matched {matched_vendor['name']}{how}; the name on the invoice is '{extracted.get('vendor_name')}'")
        checks.append({"rule": "Vendor Name", "status": "WARN", "detail": "Confirm this is the same company before paying"})

    if explicit_po and matched_po and matched_po["po_number"].upper() != explicit_po.upper():
        warnings.append(f"Invoice cites {explicit_po}, which does not exist; {matched_po['po_number']} is our best guess")
        checks.append({"rule": "Cited PO", "status": "WARN", "detail": f"{explicit_po} is not in procurement"})

    if extraction_method.startswith("Gemini") and len(raw_text) >= 25:
        ai_total, ai_number = extracted.get("total_amount"), extracted.get("invoice_number")
        unseen = []
        if ai_total is not None and not amount_in_text(ai_total, raw_text):
            unseen.append(f"total {money(ai_total)}")
        if ai_number and _norm(ai_number) not in _norm(raw_text):
            unseen.append(f"invoice number {ai_number}")
        if unseen:
            warnings.append(f"AI read a value that is not printed on the invoice: {', '.join(unseen)}")
            checks.append({"rule": "AI Read Verification", "status": "WARN", "detail": "; ".join(unseen)})

    def doubt(rule: str, message: str):
        warnings.append(message)
        checks.append({"rule": rule, "status": "WARN", "detail": message})

    if not extracted.get("line_items"):
        doubt("Line Items", "No line items could be read, so the goods and the amounts are unchecked")
    if extracted.get("unread_rows"):
        doubt("Unread Lines", f"{extracted['unread_rows']} line(s) with amounts could not be read")
    titles = f"{raw_text}\n{rows}"
    kind = re.search(
        r"\b(CREDIT NOTE|CREDIT MEMO|PRO[ \-]?FORMA|STATEMENT OF ACCOUNT|ORDER CONFIRMATION|DELIVERY NOTE|PAYMENT RECEIPT|"
        r"SALES QUOTATION|QUOTATION(?!\s*(?:ref|no\b|number|#))|DO NOT PAY|NOT AN INVOICE)\b", titles, re.IGNORECASE,
    ) or re.search(r"^\W*(STATEMENT(?!\s+of\s+work)|QUOTE|ESTIMATE|DRAFT|CANCELLED|VOID)\b", titles, re.IGNORECASE | re.MULTILINE)
    kind = kind or re.search(
        r"^\W*((?:status\s*:\s*)?paid(?:\s+on\b[^\n]*)?|(?:sales )?receipt|refund|remittance(?: advice)?|purchase order|invoice\W+draft)\W*$",
        titles, re.IGNORECASE | re.MULTILINE,
    )
    if kind:
        doubt("Document Type", f"The document is marked '{kind.group(1).strip().lower()}', so it may not be payable")
    paid = re.search(r"(?:Balance Due\s*:?\s*[$€£₹]?\s*0\.00|Amount Paid\s*:?\s*[$€£₹]?\s*[1-9])", rows, re.IGNORECASE)
    paid = paid or re.search(
        r"paid in full|amount outstanding|(?<!if )already paid|\bless\b[^\n]*\b(?:deposit|retainer|prepayment|paid)\b|"
        r"(?:deposit|retainer|payments?) (?:received|applied|paid)|^(?:deposit(?!\s+to\b)|prepayment)\b",
        rows, re.IGNORECASE | re.MULTILINE,
    )
    due = [last_amount(ln) for ln in rows.splitlines() if re.match(r"\s*(balance|amount) due\b", ln, re.IGNORECASE)]
    due = [d for d in due if d is not None and extracted.get("total_amount") is not None and abs(d - extracted["total_amount"]) > 0.05]
    if paid or due:
        doubt("Already Paid", "The document shows a payment already made or nothing left to pay")
    po_currency = matched_po.get("currency", "USD") if matched_po else "USD"
    other = sorted({c for c in re.findall(r"\b(USD|EUR|GBP|INR|CAD|AUD|NZD|SGD|HKD|JPY|CNY|CHF|AED|MXN|BRL|ZAR|SEK|NOK|DKK)\b", rows)} - {po_currency})
    named = re.search(r"\b(canadian|australian|singapore|hong kong) dollars?\b|\b(pesos?|euros|rupees|pounds sterling)\b", rows, re.IGNORECASE)
    if named:
        other = other + [named.group(0)]
    if other:
        doubt("Currency Mention", f"The document mentions {', '.join(other)} but the PO is in {po_currency}")
    if re.search(r"\d\.\d{3},\d{2}\b", rows):
        doubt("Number Format", "Amounts use a European number format that we do not read")
    cited = sorted({c.upper() for c in re.findall(r"\bPO-\d{4}-\d+\b", rows, re.IGNORECASE)})
    if len(cited) > 1:
        doubt("Multiple POs", f"More than one PO is cited: {', '.join(cited)}")
    if extraction_method.startswith("Gemini") and len(raw_text) >= 25:
        local = deterministic_extract(raw_text, rows)
        if local.get("total_amount") is not None and local["total_amount"] != extracted.get("total_amount"):
            doubt("AI Cross-Check", f"AI read a total of {extracted.get('total_amount')}, the local reader read {local['total_amount']}")
        page = _norm(raw_text)
        absent = [x for x in (extracted.get("vendor_name"), extracted.get("po_reference")) if x and _norm(x) not in page]
        if absent:
            doubt("AI Cross-Check", f"AI returned text that is not on the page: {', '.join(absent)}")

    numbers = {
        _norm(n) for n in re.findall(
            r"\bInv(?:oice)?\b\.?[ \t]*(?:#|No\b\.?|Number)[ \t]*:?[ \t]*([A-Z0-9_/\-]*\d[A-Z0-9_/\-]*)", raw_text, re.IGNORECASE)
    }
    if len(numbers) > 1:
        doubt("Multiple Invoices", "This file contains more than one invoice number; only one can be processed")
    expected = [w.lower() for w in (matched_po or {}).get("expected_items", [])]
    described = " ".join(str(li.get("description", "")) for li in extracted.get("line_items") or []).lower()
    if expected and described and not any(w in described for w in expected):
        doubt("Goods vs PO", "None of the billed items look like what this PO was raised for")

    if found_elsewhere:
        doubt("Vendor Position", f"'{found_elsewhere['name']}' appears on the page but not as the sender; confirm who is billing")

    # Check 2: Duplicate Detection (File hash OR Semantic Vendor+Invoice#)
    dup_run = None
    inv_num = extracted.get("invoice_number")
    for prev in state["runs"]:
        if prev.get("decision") == "REJECTED":
            continue
        if prev.get("file_hash") == file_hash:
            dup_run = prev
            break
        if matched_vendor and inv_num and _norm(prev.get("invoice_number")) == _norm(inv_num) and prev.get("vendor_name") == matched_vendor["name"]:
            dup_run = prev
            break

    if dup_run:
        state_word = "already received (awaiting review)" if dup_run["decision"] == "NEEDS_REVIEW" else "already processed"
        blockers.append(f"Duplicate invoice '{inv_num or filename}' {state_word} in {dup_run['run_id']}")
        checks.append({"rule": "Duplicate Detection", "status": "FAIL", "detail": f"Matches {dup_run['run_id']} ({dup_run['decision']})"})
    else:
        checks.append({"rule": "Duplicate Detection", "status": "PASS", "detail": "No prior matching invoice found"})

    # Same vendor, amount and invoice date under a new number: could be a re-billed invoice.
    def number_key(value) -> str:
        text = re.sub(r"(?<=\d)O|O(?=\d)", "0", str(value or "").upper())
        text = re.sub(r"[-_/ ](?:R|REV|V)\.?\d+$", "", text)  # revision suffix on a resend
        return re.sub(r"\D", "", text).lstrip("0")

    refused = next((
        p for p in state["runs"]
        if (p.get("human_resolution") or {}).get("action") == "REJECTED_BY_ANALYST"
        and matched_vendor and p.get("vendor_name") == matched_vendor["name"]
        and inv_num and _norm(p.get("invoice_number")) == _norm(inv_num)
    ), None)
    if refused:
        doubt("Previously Rejected", f"A person already rejected invoice {inv_num} ({refused['run_id']})")

    lookalike = None
    if not dup_run and matched_vendor:
        lookalike = next((
            p for p in state["runs"]
            if p.get("decision") != "REJECTED"
            and p.get("vendor_name") == matched_vendor["name"]
            and extracted.get("total_amount") is not None
            and p.get("total_amount") == extracted.get("total_amount")
            and (
                (number_key(inv_num) and number_key(p.get("invoice_number")) == number_key(inv_num))
                or (
                    parse_invoice_date((p.get("extracted") or {}).get("invoice_date")) is not None
                    and parse_invoice_date((p.get("extracted") or {}).get("invoice_date")) == parse_invoice_date(extracted.get("invoice_date"))
                )
            )
        ), None)
    if lookalike:
        warnings.append(f"Possible duplicate: same vendor and amount, with a matching number or date, as {lookalike['invoice_number']} ({lookalike['run_id']})")
        checks.append({"rule": "Look-alike Invoice", "status": "WARN", "detail": f"Compare with {lookalike['run_id']} before paying"})

    # Check 3: Line-Item Math Reconciliation
    items = extracted.get("line_items") or []
    inv_total = extracted.get("total_amount")
    subtotal_val = extracted.get("subtotal")
    tax_amt = extracted.get("tax_amount") or 0.0
    adjust = extracted.get("adjustments") or 0.0
    charges = f" + Charges/discounts ({'-' if adjust < 0 else ''}${abs(adjust):,.2f})" if adjust else ""
    if items and inv_total is not None:
        items_sum = round(sum((li.get("amount") or 0.0) for li in items), 2)
        expected_total = round(items_sum + tax_amt + adjust, 2)
        math_diff = round(inv_total - expected_total, 2)
        if abs(math_diff) <= policy["math_rounding_tolerance"]:
            checks.append({
                "rule": "Line-Item Math Reconciliation",
                "status": "PASS",
                "detail": f"Items ({money(items_sum)}) + Tax ({money(tax_amt)}){charges} = {money(inv_total)}",
            })
        else:
            blockers.append(f"Line-item math mismatch: items + tax{' and charges' if adjust else ''} = {money(expected_total)}, but stated total = {money(inv_total)} (diff {money(math_diff)})")
            checks.append({
                "rule": "Line-Item Math Reconciliation",
                "status": "FAIL",
                "detail": f"Expected {money(expected_total)} vs Stated {money(inv_total)} (Discrepancy {money(math_diff)})",
            })
    elif inv_total is not None and subtotal_val is not None:
        gap = round(inv_total - (subtotal_val + tax_amt + adjust), 2)
        if abs(gap) <= policy["math_rounding_tolerance"]:
            checks.append({
                "rule": "Subtotal & Tax Reconciliation",
                "status": "PASS",
                "detail": f"Subtotal ({money(subtotal_val)}) + Tax ({money(tax_amt)}){charges} = {money(inv_total)}",
            })
        else:
            blockers.append(f"Total does not add up: subtotal + tax and charges = {money(subtotal_val + tax_amt + adjust)}, but stated total = {money(inv_total)}")
            checks.append({"rule": "Subtotal & Tax Reconciliation", "status": "FAIL", "detail": f"Discrepancy ${gap:,.2f}"})
    elif inv_total is not None:
        warnings.append("The total could not be checked against line items or a subtotal")
        checks.append({"rule": "Line-Item Math Reconciliation", "status": "WARN", "detail": "Nothing to verify the total against"})

    bad_lines = [
        li for li in items
        if isinstance(li.get("qty"), (int, float)) and li.get("unit_price") is not None and li.get("amount") is not None
        and abs(li["qty"] * li["unit_price"] - li["amount"]) > policy["math_rounding_tolerance"]
    ]
    if bad_lines:
        warnings.append(f"Quantity x unit price does not equal the line amount on {len(bad_lines)} line(s)")
        checks.append({"rule": "Line Arithmetic", "status": "WARN", "detail": bad_lines[0]["description"]})

    inv_date = extracted.get("invoice_date")
    parsed_date = parse_invoice_date(inv_date)
    if inv_date and (parsed_date is None or parsed_date > date.today() + timedelta(days=1)):
        problem = "is not a recognisable date" if parsed_date is None else "is in the future"
        warnings.append(f"Invoice date '{inv_date}' {problem}")
        checks.append({"rule": "Invoice Date", "status": "WARN", "detail": f"{inv_date} {problem}"})

    if parsed_date and parsed_date < date.today() - timedelta(days=365):
        doubt("Old Invoice", f"The invoice is dated {inv_date}, more than a year ago")

    # Check 4: PO Tolerance & Split-PO Balance (skip noisy overage if already flagged as duplicate)
    if dup_run:
        checks.append({
            "rule": "PO Balance & Tolerance",
            "status": "SKIPPED",
            "detail": f"Skipped — duplicate of {dup_run['run_id']} (PO balance already updated)",
        })
    elif inv_total is not None and inv_total <= 0:
        checks.append({"rule": "PO Balance & Tolerance", "status": "SKIPPED", "detail": "Skipped: nothing is being billed"})
    elif matched_po and not po_vendor_mismatch and inv_total is not None and remaining_po_balance is not None:
        variance = round(inv_total - remaining_po_balance, 2)
        variance_pct = round((variance / remaining_po_balance) * 100, 2) if remaining_po_balance > 0 else 100.0
        if variance <= 0:
            checks.append({
                "rule": "PO Balance & Tolerance",
                "status": "PASS",
                "detail": f"Invoice {money(inv_total)} within remaining PO balance ${remaining_po_balance:,.2f}",
            })
        elif variance_pct <= policy["po_tolerance_pct"] and variance <= policy["po_tolerance_abs"]:
            warnings.append(f"Minor PO overage of ${variance:,.2f} ({variance_pct}%) within {policy['po_tolerance_pct']:g}% / ${policy['po_tolerance_abs']:,.2f} tolerance policy")
            checks.append({
                "rule": "PO Balance & Tolerance",
                "status": "PASS (TOLERANCE)",
                "detail": f"+${variance:,.2f} (+{variance_pct}%) over remaining ${remaining_po_balance:,.2f} — within policy threshold",
            })
        elif variance_pct <= policy["review_band_pct"]:
            warnings.append(f"PO variance of ${variance:,.2f} ({variance_pct}%) requires AP Analyst approval")
            checks.append({
                "rule": "PO Balance & Tolerance",
                "status": "WARN",
                "detail": f"+${variance:,.2f} (+{variance_pct}%) exceeds auto-approve tolerance",
            })
        else:
            blockers.append(f"PO overage of ${variance:,.2f} ({variance_pct}%) is more than the {policy['review_band_pct']:g}% we allow")
            checks.append({
                "rule": "PO Balance & Tolerance",
                "status": "FAIL",
                "detail": f"+${variance:,.2f} (+{variance_pct}%) exceeds {policy['review_band_pct']}% cap",
            })

    needs_signoff = inv_total is not None and inv_total > policy["auto_approve_max_amount"]
    def confirm(rule: str, message: str):
        warnings.append(message)
        checks.append({"rule": rule, "status": "CONFIRM", "detail": message})

    if needs_signoff:
        confirm("Approval Limit", f"Amount is above the ${policy['auto_approve_max_amount']:,.0f} auto-approval limit")

    # Check 5: Implied PO / Scanned PDF Confidence Gate
    if po_match_type == "implied" and not explicit_po:
        confirm("PO Not Written On Invoice", "PO was matched by implication (no explicit PO # on invoice) — human confirmation recommended")
    if doc_type == "scanned_pdf":
        confirm("Scanned Document", "Source document is a scanned image PDF — verify OCR accuracy before payment")

    # Reject only what was fully read. If we may have misread the page, a problem that depends
    # on our reading becomes a question for a person (who must say why if they approve).
    printed_missing = "[MISSING]" in raw_text.upper()
    not_understood = bool(extracted.get("unread_rows")) or any(
        c["status"] == "WARN" and c["rule"] in ("Document Type", "Already Paid", "Multiple Invoices", "Number Format",
                                                  "AI Read Verification", "AI Cross-Check") for c in checks
    )
    softened = []
    for b in list(blockers):
        missing_read = b.startswith("Missing mandatory") and not printed_missing
        math_read = b.startswith(("Line-item math", "Total does not")) and (not_understood or doc_type == "scanned_pdf") and not printed_missing
        if missing_read or math_read:
            blockers.remove(b)
            rules = ("Mandatory Fields",) if missing_read else ("Line-Item Math Reconciliation", "Subtotal & Tax Reconciliation")
            softened.append((rules, f"Please confirm on the document: {b}"))
    for rules, message in softened:
        warnings.append(message)
        card = next(c for c in checks if c["rule"] in rules and c["status"] == "FAIL")
        card.update(status="WARN", detail=message)

    d4 = int((time.perf_counter() - t0) * 1000)
    yield emit_stage(
        4,
        "Safety Checks",
        "failed" if blockers else ("warning" if warnings else "passed"),
        d4,
        {"checks": checks, "blockers": blockers, "warnings": warnings},
        f"{len(checks)} policy rules evaluated · {len(blockers)} blocker(s), {len(warnings)} warning(s)",
    )

    # =========================================================================
    # STAGE 5: Decision & Explainable Audit Output
    # =========================================================================
    t0 = time.perf_counter()
    # No total and no line items means we failed to read it; don't blame the vendor.
    unreadable = extracted.get("total_amount") is None and not extracted.get("line_items")
    not_a_bill = [c["detail"] for c in checks if c["rule"] in ("Document Type", "Already Paid") and c["status"] == "WARN"]
    uncertain = not dup_run and bool(blockers) and (doc_type == "scanned_pdf" or bool(not_a_bill))
    if unreadable:
        decision = "NEEDS_REVIEW"
        action = "Open the invoice and handle it outside this tool, or reject it and ask for a readable copy. No email has been drafted."
        reasoning = "Routed for review: we could not read an amount or line items from this document's layout."
        vendor_email_draft = None
    elif uncertain:
        decision = "NEEDS_REVIEW"
        action = "Check by hand. No email has been drafted to the vendor."
        why = "this may not be a bill to pay" if not_a_bill else "we may have misread it"
        reasoning = f"Routed for review, because {why}: " + "; ".join(not_a_bill + blockers) + "."
        vendor_email_draft = None
    elif blockers:
        decision = "REJECTED"
        if dup_run and len(blockers) == 1:
            action = "Suppress duplicate payment & notify vendor billing team."
            reasoning = f"Rejected: {blockers[0]}."
            vendor_email_draft = (
                f"Subject: Duplicate Invoice Notice — {inv_num} ({filename})\n\n"
                f"Hi {matched_vendor['name'] if matched_vendor else 'Billing Team'},\n\n"
                f"We received {filename} for Invoice {inv_num} ({f'{money(inv_total)}' if inv_total else ''}). "
                f"Our records show we have already received this invoice.\n\n"
                f"No action is needed if this was a reminder copy; if this represents a separate charge, please issue a new invoice number.\n\n"
                f"Best regards,\nAccounts Payable"
            )
        else:
            action = "Hold payment & send vendor clarification/rejection notice."
            reasoning = "Rejected due to: " + "; ".join(blockers) + "."
            vendor_email_draft = (
                f"Subject: Action Required — Invoice {inv_num or '[Missing #]'} ({filename})\n\n"
                f"Hi {matched_vendor['name'] if matched_vendor else 'Billing Team'},\n\n"
                f"We received your invoice ({filename}), however our automated AP review flagged the following issue(s):\n"
                + "\n".join(f"- {vendor_wording(b)}" for b in blockers)
                + "\n\nPlease reply with a corrected invoice so we can process payment promptly.\n\nBest regards,\nAccounts Payable"
            )
    elif needs_signoff or doc_type == "scanned_pdf" or po_match_type == "implied" or any(c["status"] == "WARN" for c in checks):
        decision = "NEEDS_REVIEW"
        action = (
            "Route to AP Analyst queue; a written reason is required to approve."
            if any(c["status"] == "WARN" for c in checks) else "Route to AP Analyst queue for 1-click confirmation."
        )
        reasoning = "Routed for review: " + "; ".join(warnings) + "."
        vendor_email_draft = None
    else:
        decision = "AUTO_APPROVED"
        action = "Queue for ERP payment & update PO invoiced balance."
        if warnings:
            reasoning = f"Auto-approved ({'; '.join(warnings)})."
        else:
            reasoning = f"All {len(checks)} policy checks passed cleanly against {matched_po['po_number']}."
        vendor_email_draft = None

        # Update PO balance in runtime state
        for po in state["purchase_orders"]:
            if matched_po and po["po_number"] == matched_po["po_number"] and inv_total is not None:
                po["already_invoiced_amount"] = round(po["already_invoiced_amount"] + inv_total, 2)
                po["status"] = "closed" if po["already_invoiced_amount"] >= po["total_amount"] else "partially_invoiced"

    d5 = int((time.perf_counter() - t0) * 1000)
    yield emit_stage(
        5,
        "Decision & Audit Output",
        "failed" if decision == "REJECTED" else ("warning" if decision == "NEEDS_REVIEW" else "passed"),
        d5,
        {
            "decision": decision,
            "recommended_action": action,
            "reasoning": reasoning,
            "vendor_email_draft": vendor_email_draft,
        },
        f"Final Decision: {decision} — {action}",
    )

    po_math = None
    if matched_po and not po_vendor_mismatch and not dup_run and inv_total is not None and inv_total > 0:
        po_math = {
            "po_total": matched_po["total_amount"],
            "previously_invoiced": round(matched_po["total_amount"] - remaining_po_balance, 2),
            "remaining": remaining_po_balance,
            "this_invoice": inv_total,
            "over_by": round(max(0.0, inv_total - remaining_po_balance), 2),
        }

    run_record = {
        "po_math": po_math,
        "run_id": run_id,
        "filename": filename,
        "file_hash": file_hash,
        "processed_at": datetime.now(timezone.utc).isoformat(),
        "decision": decision,
        "vendor_name": matched_vendor["name"] if matched_vendor else (extracted.get("vendor_name") or "Unknown Vendor"),
        "invoice_number": inv_num or "MISSING",
        "po_number": matched_po["po_number"] if matched_po else "UNMATCHED",
        "total_amount": inv_total,
        "summary": reasoning,
        "original_decision": decision,
        "original_summary": reasoning,
        "vendor_email_draft": vendor_email_draft,
        "extracted": extracted,
        "stages": stages_log,
        "human_resolution": None,
        # Approving past one of these needs a written reason.
        "note_required": any(c["status"] == "WARN" for c in checks),
    }
    state["runs"].insert(0, run_record)
    save_state(state)

    yield {"event": "complete", "data": run_record}
