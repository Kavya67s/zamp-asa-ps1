import hashlib
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Generator

import pymupdf  # PyMuPDF

from ocr_helper import call_gemini_extract, run_local_ocr

BASE_DIR = os.path.dirname(__file__)
DB_PATH = os.path.join(BASE_DIR, "data", "procurement_db.json")
STATE_PATH = os.path.join(BASE_DIR, "data", "runtime_state.json")


def load_seed_db() -> dict:
    with open(DB_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_state() -> dict:
    if os.path.exists(STATE_PATH):
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return reset_state()


def save_state(state: dict) -> None:
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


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


def deterministic_extract(raw_text: str) -> dict:
    """
    Layout-aware deterministic parser for structured invoice text (native PDF or OCR output).
    Used when no LLM API key is configured, or as a cross-check fallback.
    """
    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

    # Vendor name: typically first non-header line after BILL TO
    vendor_name = None
    for i, ln in enumerate(lines):
        if ln.upper().startswith("BILL TO:"):
            if i + 1 < len(lines):
                vendor_name = lines[i + 1]
            break
    if not vendor_name:
        for ln in lines:
            if not ln.upper().startswith(("INVOICE", "TAX INVOICE", "BILL TO")):
                vendor_name = ln
                break

    tax_id_match = re.search(r"Tax ID:\s*([A-Z0-9\-]+)", raw_text, re.IGNORECASE)
    inv_num_match = re.search(r"Invoice\s*(?:#\s*:|No\.?\s*:?|Number\s*:?)\s*([^\n\r]+)", raw_text, re.IGNORECASE)
    if not inv_num_match:
        inv_num_match = re.search(r"\bInvoice\s+(?!Date\b)([A-Z0-9\-]{4,})\b", raw_text, re.IGNORECASE)
    inv_date_match = re.search(r"Invoice Date:\s*([^\n\r]+)", raw_text, re.IGNORECASE)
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

    # Line items: look for lines between DESCRIPTION/AMOUNT header and Subtotal
    line_items = []
    # Match patterns like: Description \n qty \n $unit \n $amount OR single-line
    money_lines = re.finditer(
        r"([^\n$]+?)\s+(\d+)\s+(\$[\d,]+\.\d{2})\s+(\$[\d,]+\.\d{2})",
        " ".join(lines),
    )
    # Better: parse block between AMOUNT and Subtotal
    in_table = False
    buffer = []
    for ln in lines:
        if ln.upper() == "AMOUNT":
            in_table = True
            continue
        if in_table and ln.lower().startswith("subtotal:"):
            break
        if in_table:
            if ln.upper() in ("DESCRIPTION", "QTY", "UNIT PRICE"):
                continue
            buffer.append(ln)

    # Group buffer into chunks of 4: [desc, qty, unit_price, amount]
    idx = 0
    while idx + 3 < len(buffer):
        desc = buffer[idx]
        qty_s = buffer[idx + 1]
        unit_s = buffer[idx + 2]
        amt_s = buffer[idx + 3]
        if qty_s.isdigit() and "$" in unit_s and "$" in amt_s:
            line_items.append({
                "description": desc,
                "qty": int(qty_s),
                "unit_price": _parse_money(unit_s),
                "amount": _parse_money(amt_s),
            })
            idx += 4
        else:
            idx += 1

    subtotal_m = re.search(r"Subtotal:\s*(\$?[\d,]+\.\d{2})", raw_text, re.IGNORECASE)
    total_m = re.search(r"Total Due:\s*(\$?[\d,]+\.\d{2})", raw_text, re.IGNORECASE)

    tax_mode = "none"
    tax_amount = 0.0
    if re.search(r"Tax:\s*Included", raw_text, re.IGNORECASE):
        tax_mode = "embedded"
        tax_amount = 0.0
    else:
        tax_m = re.search(r"Tax\s*\([^)]*\):\s*(\$?[\d,]+\.\d{2})", raw_text, re.IGNORECASE)
        if tax_m:
            tax_amount = _parse_money(tax_m.group(1)) or 0.0
            tax_mode = "separated" if tax_amount > 0 else "none"

    return {
        "vendor_name": vendor_name,
        "vendor_tax_id": clean_field(tax_id_match),
        "invoice_number": clean_field(inv_num_match),
        "invoice_date": clean_field(inv_date_match),
        "due_date": clean_field(due_date_match),
        "po_reference": clean_field(po_match),
        "currency": "USD",
        "line_items": line_items,
        "subtotal": _parse_money(subtotal_m.group(1)) if subtotal_m else None,
        "tax_amount": tax_amount,
        "tax_mode": tax_mode,
        "total_amount": _parse_money(total_m.group(1)) if total_m else None,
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

    page_count = len(doc)
    raw_text = "\n".join(page.get_text() for page in doc).strip()
    image_count = sum(len(page.get_images()) for page in doc)

    png_bytes = None
    doc_type = "native_pdf"
    ocr_engine_used = None

    if len(raw_text) < 25 and image_count > 0:
        doc_type = "scanned_pdf"
        pix = doc[0].get_pixmap(dpi=160)
        png_bytes = pix.tobytes("png")
        if not gemini_api_key:
            ocr_pages = []
            detected_engine = None
            for pg in doc:
                pg_png = pg.get_pixmap(dpi=160).tobytes("png")
                txt, eng_name = run_local_ocr(pg_png)
                if txt:
                    ocr_pages.append(txt)
                    detected_engine = eng_name
            if ocr_pages:
                raw_text = "\n".join(ocr_pages)
                ocr_engine_used = detected_engine or "Local OCR"
            else:
                ocr_engine_used = "Raster Image (Vision Required)"
    else:
        pix = doc[0].get_pixmap(dpi=120)
        png_bytes = pix.tobytes("png")

    doc.close()
    time.sleep(0.25)  # Subtle pacing for live demo visibility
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
        llm_res = call_gemini_extract(raw_text, png_bytes, gemini_api_key)
        if llm_res:
            extracted = llm_res
            extraction_method = "Gemini 2.5 Flash (Structured JSON)"

    if not extracted:
        extracted = deterministic_extract(raw_text)
        if doc_type == "scanned_pdf" and ocr_engine_used:
            extraction_method = f"{ocr_engine_used} + Layout Parser"

    missing_critical = []
    for req_field in ("invoice_number", "invoice_date", "total_amount", "vendor_name"):
        if not extracted.get(req_field):
            missing_critical.append(req_field)

    time.sleep(0.3)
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
            "confidence": 0.84 if doc_type == "scanned_pdf" else (0.60 if missing_critical else 0.98),
        },
        (
            f"Missing critical fields: {', '.join(missing_critical)}"
            if missing_critical
            else f"Extracted {len(extracted.get('line_items', []))} line item(s), Total ${extracted.get('total_amount', 0):,.2f} via {extraction_method}"
        ),
    )

    # =========================================================================
    # STAGE 3: Vendor Verification & PO Matching
    # =========================================================================
    t0 = time.perf_counter()
    v_name = (extracted.get("vendor_name") or "").lower()
    v_tax = (extracted.get("vendor_tax_id") or "").lower()

    matched_vendor = None
    for v in state["approved_vendors"]:
        names_to_check = [v["name"].lower()] + [a.lower() for a in v.get("aliases", [])]
        if any(n in v_name or v_name in n for n in names_to_check if v_name) or (v_tax and v_tax == v["tax_id"].lower()):
            matched_vendor = v
            break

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

    remaining_po_balance = None
    if matched_po:
        remaining_po_balance = round(matched_po["total_amount"] - matched_po["already_invoiced_amount"], 2)

    time.sleep(0.25)
    d3 = int((time.perf_counter() - t0) * 1000)
    yield emit_stage(
        3,
        "Vendor & PO Matching",
        "failed" if (not matched_vendor or not matched_po) else ("warning" if po_match_type == "implied" else "passed"),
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
            if matched_vendor and matched_po
            else "Failed to match approved vendor or open purchase order"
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
        blockers.append(f"Missing mandatory fields: {', '.join(missing_critical)}")
        checks.append({"rule": "Mandatory Fields", "status": "FAIL", "detail": f"Missing: {', '.join(missing_critical)}"})
    else:
        checks.append({"rule": "Mandatory Fields", "status": "PASS", "detail": "Invoice #, Date, Vendor, and Total present"})

    # Check 2: Duplicate Detection (File hash OR Semantic Vendor+Invoice#)
    dup_run = None
    inv_num = extracted.get("invoice_number")
    for prev in state["runs"]:
        if prev.get("decision") == "REJECTED":
            continue
        if prev.get("file_hash") == file_hash:
            dup_run = prev
            break
        if matched_vendor and inv_num and prev.get("invoice_number") == inv_num and prev.get("vendor_name") == matched_vendor["name"]:
            dup_run = prev
            break

    if dup_run:
        blockers.append(f"Duplicate invoice '{inv_num}' already processed in {dup_run['run_id']}")
        checks.append({"rule": "Duplicate Detection", "status": "FAIL", "detail": f"Matches {dup_run['run_id']} ({dup_run['decision']})"})
    else:
        checks.append({"rule": "Duplicate Detection", "status": "PASS", "detail": "No prior matching invoice found"})

    # Check 3: Line-Item Math Reconciliation
    items = extracted.get("line_items") or []
    inv_total = extracted.get("total_amount")
    subtotal_val = extracted.get("subtotal")
    tax_amt = extracted.get("tax_amount") or 0.0
    if items and inv_total is not None:
        items_sum = round(sum((li.get("amount") or 0.0) for li in items), 2)
        expected_total = round(items_sum + tax_amt, 2)
        math_diff = round(inv_total - expected_total, 2)
        if abs(math_diff) <= policy["math_rounding_tolerance"]:
            checks.append({
                "rule": "Line-Item Math Reconciliation",
                "status": "PASS",
                "detail": f"Items (${items_sum:,.2f}) + Tax (${tax_amt:,.2f}) = ${inv_total:,.2f}",
            })
        else:
            blockers.append(f"Line-item math mismatch: items + tax = ${expected_total:,.2f}, but stated total = ${inv_total:,.2f} (diff ${math_diff:,.2f})")
            checks.append({
                "rule": "Line-Item Math Reconciliation",
                "status": "FAIL",
                "detail": f"Expected ${expected_total:,.2f} vs Stated ${inv_total:,.2f} (Discrepancy ${math_diff:,.2f})",
            })
    elif subtotal_val is not None and inv_total is not None and abs(round(subtotal_val + tax_amt, 2) - inv_total) <= policy["math_rounding_tolerance"]:
        checks.append({
            "rule": "Subtotal & Tax Reconciliation",
            "status": "PASS",
            "detail": f"Subtotal (${subtotal_val:,.2f}) + Tax ({extracted.get('tax_mode', 'none')}) = ${inv_total:,.2f}",
        })
    else:
        checks.append({"rule": "Line-Item Math Reconciliation", "status": "WARN", "detail": "Unable to verify line items against total"})

    # Check 4: PO Tolerance & Split-PO Balance (skip noisy overage if already flagged as duplicate)
    if dup_run:
        checks.append({
            "rule": "PO Balance & Tolerance",
            "status": "SKIPPED",
            "detail": f"Skipped — duplicate of {dup_run['run_id']} (PO balance already updated)",
        })
    elif matched_po and inv_total is not None and remaining_po_balance is not None:
        variance = round(inv_total - remaining_po_balance, 2)
        variance_pct = round((variance / remaining_po_balance) * 100, 2) if remaining_po_balance > 0 else 100.0
        if variance <= 0:
            checks.append({
                "rule": "PO Balance & Tolerance",
                "status": "PASS",
                "detail": f"Invoice ${inv_total:,.2f} within remaining PO balance ${remaining_po_balance:,.2f}",
            })
        elif variance_pct <= policy["po_tolerance_pct"] and variance <= policy["po_tolerance_abs"]:
            warnings.append(f"Minor PO overage of ${variance:,.2f} ({variance_pct}%) within {policy['po_tolerance_pct']}% / ${policy['po_tolerance_abs']} tolerance policy")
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
            blockers.append(f"PO overage of ${variance:,.2f} ({variance_pct}%) exceeds hard cap")
            checks.append({
                "rule": "PO Balance & Tolerance",
                "status": "FAIL",
                "detail": f"+${variance:,.2f} (+{variance_pct}%) exceeds {policy['review_band_pct']}% cap",
            })

    # Check 5: Implied PO / Scanned PDF Confidence Gate
    if po_match_type == "implied":
        warnings.append("PO was matched by implication (no explicit PO # on invoice) — human confirmation recommended")
    if doc_type == "scanned_pdf":
        warnings.append("Source document is a scanned image PDF — verify OCR accuracy before payment")

    time.sleep(0.3)
    d4 = int((time.perf_counter() - t0) * 1000)
    yield emit_stage(
        4,
        "Validation & Policy Engine",
        "failed" if blockers else ("warning" if warnings else "passed"),
        d4,
        {"checks": checks, "blockers": blockers, "warnings": warnings},
        f"{len(checks)} policy rules evaluated · {len(blockers)} blocker(s), {len(warnings)} warning(s)",
    )

    # =========================================================================
    # STAGE 5: Decision & Explainable Audit Output
    # =========================================================================
    t0 = time.perf_counter()
    if blockers:
        decision = "REJECTED"
        if dup_run and len(blockers) == 1:
            action = "Suppress duplicate payment & notify vendor billing team."
            reasoning = f"Rejected: {blockers[0]}."
            vendor_email_draft = (
                f"Subject: Duplicate Invoice Notice — {inv_num} ({filename})\n\n"
                f"Hi {matched_vendor['name'] if matched_vendor else 'Billing Team'},\n\n"
                f"We received {filename} for Invoice {inv_num} ({f'${inv_total:,.2f}' if inv_total else ''}). "
                f"Our records show this invoice was already processed under {dup_run['run_id']} ({dup_run['decision']}).\n\n"
                f"No action is needed if this was a reminder copy; if this represents a separate charge, please issue a new invoice number.\n\n"
                f"Best regards,\nZamp Accounts Payable"
            )
        else:
            action = "Hold payment & send vendor clarification/rejection notice."
            reasoning = "Rejected due to: " + "; ".join(blockers) + "."
            vendor_email_draft = (
                f"Subject: Action Required — Invoice {inv_num or '[Missing #]'} ({filename})\n\n"
                f"Hi {matched_vendor['name'] if matched_vendor else 'Billing Team'},\n\n"
                f"We received your invoice ({filename}), however our automated AP review flagged the following issue(s):\n"
                + "\n".join(f"- {b}" for b in blockers)
                + "\n\nPlease reply with a corrected invoice so we can process payment promptly.\n\nBest regards,\nZamp Accounts Payable"
            )
    elif po_match_type == "implied" or doc_type == "scanned_pdf" or any("requires AP Analyst" in w for w in warnings):
        decision = "NEEDS_REVIEW"
        action = "Route to AP Analyst queue for 1-click confirmation."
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

    time.sleep(0.2)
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

    run_record = {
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
        "vendor_email_draft": vendor_email_draft,
        "extracted": extracted,
        "stages": stages_log,
        "human_resolution": None,
    }
    state["runs"].insert(0, run_record)
    save_state(state)

    yield {"event": "complete", "data": run_record}
