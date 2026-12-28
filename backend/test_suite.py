import os
import sys
import pymupdf

sys.path.insert(0, os.path.dirname(__file__))
import engine  # noqa: E402

SAMPLES_DIR = os.path.join(os.path.dirname(__file__), "sample_invoices")


def make_pdf_bytes(vendor_lines, meta_lines, items, totals_lines):
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((42, 48), "INVOICE", fontsize=18, fontname="helv")
    page.insert_text((42, 68), "BILL TO: Zamp Operations Corp", fontsize=10, fontname="helv")
    y = 110
    for ln in vendor_lines:
        page.insert_text((42, y), ln, fontsize=10, fontname="helv")
        y += 15
    y = 110
    for ln in meta_lines:
        page.insert_text((350, y), ln, fontsize=10, fontname="helv")
        y += 15
    page.insert_text((50, 230), "DESCRIPTION", fontsize=9, fontname="helv")
    page.insert_text((320, 230), "QTY", fontsize=9, fontname="helv")
    page.insert_text((390, 230), "UNIT PRICE", fontsize=9, fontname="helv")
    page.insert_text((495, 230), "AMOUNT", fontsize=9, fontname="helv")
    y = 260
    for desc, qty, unit, amt in items:
        page.insert_text((50, y), desc, fontsize=10, fontname="helv")
        page.insert_text((325, y), qty, fontsize=10, fontname="helv")
        page.insert_text((390, y), unit, fontsize=10, fontname="helv")
        page.insert_text((495, y), amt, fontsize=10, fontname="helv")
        y += 22
    y += 18
    for ln in totals_lines:
        page.insert_text((370, y), ln, fontsize=10, fontname="helv")
        y += 16
    data = doc.tobytes()
    doc.close()
    return data


def run_pipeline(filename, pdf_bytes):
    events = list(engine.process_invoice_stream(filename, pdf_bytes))
    assert events[-1]["event"] == "complete", f"Stream did not complete for {filename}"
    return events[-1]["data"]


def main():
    engine.reset_state()

    # 1. Happy Path
    with open(os.path.join(SAMPLES_DIR, "INV-2026-1042.pdf"), "rb") as f:
        r1 = run_pipeline("INV-2026-1042.pdf", f.read())
    assert r1["decision"] == "AUTO_APPROVED", f"Expected AUTO_APPROVED, got {r1['decision']}"

    # 2. Split PO + Minor Fuel Surcharge (within 2% / $150)
    with open(os.path.join(SAMPLES_DIR, "INV-2026-1099.pdf"), "rb") as f:
        r2 = run_pipeline("INV-2026-1099.pdf", f.read())
    assert r2["decision"] == "AUTO_APPROVED", f"Expected AUTO_APPROVED, got {r2['decision']}"

    # 3. Scanned Image PDF + Implied PO + Embedded Tax
    with open(os.path.join(SAMPLES_DIR, "INV-SCAN-774.pdf"), "rb") as f:
        r3 = run_pipeline("INV-SCAN-774.pdf", f.read())
    assert r3["decision"] == "NEEDS_REVIEW", f"Expected NEEDS_REVIEW, got {r3['decision']}"

    # 4. Semantic Duplicate Invoice (different filename/hash, same vendor+invoice#)
    with open(os.path.join(SAMPLES_DIR, "INV-2026-1042-RESEND.pdf"), "rb") as f:
        r4 = run_pipeline("INV-2026-1042-RESEND.pdf", f.read())
    assert r4["decision"] == "REJECTED", f"Expected REJECTED, got {r4['decision']}"
    assert "Duplicate" in r4["summary"], f"Expected duplicate reason, got {r4['summary']}"

    # 5. Missing Critical Fields + Math Mismatch
    with open(os.path.join(SAMPLES_DIR, "INV-MESSY-003.pdf"), "rb") as f:
        r5 = run_pipeline("INV-MESSY-003.pdf", f.read())
    assert r5["decision"] == "REJECTED", f"Expected REJECTED, got {r5['decision']}"

    # 6. Unseen Valid Upload (VoltEdge PO-2026-0930 for $2,100.00)
    unseen_valid = make_pdf_bytes(
        ["VoltEdge Supplies Ltd.", "Tax ID: US-EIN-33-7194022"],
        ["Invoice #: INV-UNSEEN-901", "Invoice Date: 2026-12-27", "PO Reference: PO-2026-0930"],
        [("APC Smart-UPS 1500VA Units", "3", "$500.00", "$1,500.00"), ("Rack Surge Protectors", "6", "$100.00", "$600.00")],
        ["Subtotal: $2,100.00", "Tax (0.0%): $0.00", "Total Due: $2,100.00"],
    )
    r6 = run_pipeline("unseen-valid.pdf", unseen_valid)
    assert r6["decision"] == "AUTO_APPROVED", f"Expected AUTO_APPROVED, got {r6['decision']}"

    # 7. Unapproved Vendor
    unapproved = make_pdf_bytes(
        ["Rogue Shell Consulting LLC", "Tax ID: US-EIN-00-0000000"],
        ["Invoice #: INV-ROGUE-1", "Invoice Date: 2026-12-27", "PO Reference: PO-2026-0881"],
        [("Advisory Retainer", "1", "$1,000.00", "$1,000.00")],
        ["Subtotal: $1,000.00", "Tax (0.0%): $0.00", "Total Due: $1,000.00"],
    )
    r7 = run_pipeline("rogue-vendor.pdf", unapproved)
    assert r7["decision"] == "REJECTED", f"Expected REJECTED, got {r7['decision']}"

    # 8. Corrupted PDF
    r8 = run_pipeline("corrupted.pdf", b"not-a-pdf-stream")
    assert r8["decision"] == "REJECTED", f"Expected REJECTED, got {r8['decision']}"

    # Regression tests for payment-control gaps
    import main as api

    def simple(vendor, num, po, amount, currency="USD"):
        meta = [f"Invoice #: {num}", "Invoice Date: 2026-12-27", f"Currency: {currency}"]
        meta += [f"PO Reference: {po}"] if po else []
        return make_pdf_bytes([vendor], meta, [("Services", "1", amount, amount)],
                              [f"Subtotal: {amount}", "Tax (0.0%): $0.00", f"Total Due: {amount}"])

    must_reject = {
        "unapproved vendor citing open PO": simple("Rogue Shell LLC", "R-1", "PO-2026-0881", "$4,000.00"),
        "another vendor's PO": simple("VoltEdge Supplies Ltd.", "X-1", "PO-2026-0881", "$4,000.00"),
        "unapproved vendor, no PO": simple("Rogue Shell LLC", "R-2", None, "$900.00"),
        "currency mismatch": simple("VoltEdge Supplies Ltd.", "E-1", "PO-2026-0930", "$2,100.00", "EUR"),
        "negative total": simple("VoltEdge Supplies Ltd.", "N-1", "PO-2026-0930", "-$500.00"),
    }
    for label, pdf in must_reject.items():
        engine.reset_state()
        assert run_pipeline("t.pdf", pdf)["decision"] == "REJECTED", label

    engine.reset_state()
    run_pipeline("a.pdf", simple("CloudScale Infrastructure Inc.", "INV-500", "PO-2026-0881", "$1,000.00"))
    dup = run_pipeline("b.pdf", simple("CloudScale Infrastructure Inc.", "inv 500", "PO-2026-0881", "$1,000.00"))
    assert dup["decision"] == "REJECTED", "reformatted duplicate"

    engine.reset_state()
    queued = run_pipeline("q.pdf", make_pdf_bytes(
        ["CloudScale Infrastructure Inc."],
        ["Invoice #: INV-900", "Invoice Date: 2026-12-18", "PO Reference: PO-2026-9999"],
        [("Kubernetes cluster", "1", "$1,000.00", "$1,000.00")], ["Total Due: $1,000.00"]))
    assert queued["decision"] == "NEEDS_REVIEW", queued["summary"]
    done = api.resolve_run(queued["run_id"], api.ResolveRequest(action="APPROVE", note="Checked the PO with procurement"))["run"]
    assert done["original_decision"] == "NEEDS_REVIEW" and done["human_resolution"]["reviewed_at"], "audit fields"
    try:
        api.resolve_run(queued["run_id"], api.ResolveRequest(action="APPROVE"))
        raise AssertionError("double approval was allowed")
    except api.HTTPException as exc:
        assert exc.status_code == 409

    engine.reset_state()
    run_pipeline("a.pdf", simple("CloudScale Infrastructure Inc.", "INV-700", "PO-2026-0881", "$1,000.00"))
    again = run_pipeline("b.pdf", simple("CloudScale Infrastructure Inc.", "INV-701", "PO-2026-0881", "$1,000.00"))
    assert again["decision"] == "NEEDS_REVIEW", "renumbered resend"

    engine.reset_state()
    blank = pymupdf.open()
    blank.new_page().insert_text((50, 50), "A layout the parser does not understand at all")
    odd = run_pipeline("odd.pdf", blank.tobytes())
    assert odd["decision"] == "NEEDS_REVIEW" and odd["vendor_email_draft"] is None, "unreadable layout"
    try:
        api.resolve_run(odd["run_id"], api.ResolveRequest(action="APPROVE"))
        raise AssertionError("unreadable invoice was payable")
    except api.HTTPException as exc:
        assert exc.status_code == 409

    def voltedge(items, total, sub_total=None, day="2026-12-27"):
        meta = ["Invoice #: V-1", f"Invoice Date: {day}", "PO Reference: PO-2026-0930"]
        return make_pdf_bytes(["VoltEdge Supplies Ltd."], meta, items,
                              [f"Subtotal: {sub_total or total}", "Tax (0.0%): $0.00", f"Total Due: {total}"])

    ups = [("UPS", "1", "$2,100.00", "$2,100.00")]
    cases = {
        "decimal qty, wrong total": (voltedge([("Cable", "1.5", "$100.00", "$150.00")], "$2,000.00", "$150.00"), "REJECTED"),
        "thousands qty, wrong total": (voltedge([("Cable", "1,000", "$0.15", "$150.00")], "$2,000.00", "$150.00"), "REJECTED"),
        "line arithmetic": (voltedge([("UPS", "3", "$100.00", "$2,100.00")], "$2,100.00"), "NEEDS_REVIEW"),
        "future date": (voltedge(ups, "$2,100.00", day="2031-01-01"), "NEEDS_REVIEW"),
        "garbage date": (voltedge(ups, "$2,100.00", day="banana"), "NEEDS_REVIEW"),
    }
    for label, (pdf, expected) in cases.items():
        engine.reset_state()
        got = run_pipeline("t.pdf", pdf)["decision"]
        assert got == expected, f"{label}: {got}"

    locked = pymupdf.open()
    locked.new_page().insert_text((50, 50), "secret")
    data = locked.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x", owner_pw="y")
    assert run_pipeline("locked.pdf", data)["decision"] == "REJECTED", "password-protected PDF"

    for bad in (float("nan"), float("inf"), -1.0):
        try:
            api.PolicyUpdateRequest(po_tolerance_pct=2, po_tolerance_abs=bad, review_band_pct=5)
            raise AssertionError(f"policy accepted {bad}")
        except ValueError:
            pass

    def vat(label, vendor=("VoltEdge Supplies Ltd.", "Tax ID: US-EIN-33-7194022"), po="PO-2026-0930", total="$2,100.00", tax=True):
        meta = ["Invoice #: T-1", "Invoice Date: 2026-12-27", f"PO Reference: {po}"]
        lines = ["Subtotal: $2,000.00"] + ([label] if tax else []) + [f"Total Due: {total}"]
        return make_pdf_bytes(list(vendor), meta, [("UPS", "1", "$2,000.00", "$2,000.00")], lines)

    for label in ("Tax: $100.00", "VAT (5%): $100.00", "Sales Tax: $100.00", "GST 5%: $100.00"):
        engine.reset_state()
        assert run_pipeline("t.pdf", vat(label))["decision"] == "AUTO_APPROVED", label

    plain = dict(total="$2,000.00", tax=False)
    for label, pdf, expected in (
        ("stolen tax ID", vat("", vendor=("Shadow Holdings LLC", "Tax ID: US-EIN-33-7194022"), **plain), "NEEDS_REVIEW"),
        ("Limited vs Ltd", vat("", vendor=("VoltEdge Supplies Limited",), **plain), "AUTO_APPROVED"),
        ("PO that does not exist", vat("", po="PO-2026-9999", **plain), "NEEDS_REVIEW"),
    ):
        engine.reset_state()
        got = run_pipeline("t.pdf", pdf)
        assert got["decision"] == expected, f"{label}: {got['decision']}"

    huge = pymupdf.open()
    sheet = huge.new_page(width=14400, height=14400)
    dot = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 10, 10), 0)
    dot.clear_with(255)
    sheet.insert_image(sheet.rect, pixmap=dot)
    assert run_pipeline("huge.pdf", huge.tobytes())["decision"] == "NEEDS_REVIEW", "oversized page"

    def one(number_line="Invoice #: A-1", total_line="Total Due: $2,000.00", extra=()):
        return make_pdf_bytes(["VoltEdge Supplies Ltd."], [number_line, "Invoice Date: 2026-12-27", "PO Reference: PO-2026-0930"],
                              [("UPS", "1", "$2,000.00", "$2,000.00")], ["Subtotal: $2,000.00", *extra, total_line])

    for number_line in ("Invoice # A-1", "Invoice ID: A-1", "Inv No: A-1", "Invoice Number A-1"):
        engine.reset_state()
        got = run_pipeline("t.pdf", one(number_line=number_line))
        assert got["invoice_number"] == "A-1", f"{number_line}: {got['invoice_number']}"
    for total_line in ("Total Due: USD 2,000.00", "Total Due: $2,000", "Invoice Total: $2,000.00",
                       "Balance Due: $2,000.00", "TOTAL (USD): $2,000.00"):
        engine.reset_state()
        assert run_pipeline("t.pdf", one(total_line=total_line))["decision"] == "AUTO_APPROVED", total_line
    for extra, total_line in ((("Discount: -$100.00",), "Total Due: $1,900.00"), (("Shipping: $50.00",), "Total Due: $2,050.00")):
        engine.reset_state()
        assert run_pipeline("t.pdf", one(total_line=total_line, extra=extra))["decision"] == "AUTO_APPROVED", extra

    real_model = engine.call_gemini_extract
    fake = dict(vendor_name="VoltEdge Supplies Ltd.", invoice_number="A-1", invoice_date="2026-12-27",
                po_reference="PO-2026-0930", tax_amount=0, currency="$")
    ups = {"description": "UPS", "qty": 1, "unit_price": 2000, "amount": 2000}
    try:
        for amount, expected in ((900, "NEEDS_REVIEW"), (2000, "AUTO_APPROVED")):
            engine.reset_state()
            engine.call_gemini_extract = lambda *a, _v=amount, **k: {**fake, "line_items": [ups], "subtotal": _v, "total_amount": _v}
            got = list(engine.process_invoice_stream("ai.pdf", one(), "fake-key"))[-1]["data"]["decision"]
            assert got == expected, f"AI total {amount}: {got}"
        # The AI returning no line items means the goods were never checked.
        engine.reset_state()
        engine.call_gemini_extract = lambda *a, **k: {**fake, "line_items": [], "subtotal": 2000, "total_amount": 2000}
        assert list(engine.process_invoice_stream("ai.pdf", one(), "fake-key"))[-1]["data"]["decision"] == "NEEDS_REVIEW"
    finally:
        engine.call_gemini_extract = real_model

    # Found by independent review: each of these was once paid or wrongly rejected.
    head = ["Invoice #: Z-1", "Invoice Date: 2026-12-27", "PO Reference: PO-2026-0930"]
    goods = [("UPS", "1", "$2,000.00", "$2,000.00")]

    def doc(total="$2,000.00", items=goods, vendor=(), meta=(), extra=()):
        return make_pdf_bytes(["VoltEdge Supplies Ltd.", *vendor], head + list(meta), items,
                              ["Subtotal: $2,000.00", *extra, f"Total Due: {total}"])

    for label, pdf, expected in (
        ("european number", doc("$2.000,00", [("UPS", "1", "$2.000,00", "$2.000,00")]), "NEEDS_REVIEW"),
        ("CAD total", doc("$2,000.00 CAD"), "NEEDS_REVIEW"),
        ("credit note", doc(meta=["CREDIT NOTE"]), "NEEDS_REVIEW"),
        ("pro forma", doc(meta=["PRO FORMA INVOICE"]), "NEEDS_REVIEW"),
        ("already paid", doc(extra=("Amount Paid: $2,000.00", "Balance Due: $0.00")), "NEEDS_REVIEW"),
        ("two POs", doc(meta=["Also PO-2026-0881"]), "NEEDS_REVIEW"),
        ("impostor EIN", doc(vendor=["EIN: 99-9999999"]), "REJECTED"),
        ("real tax id format", doc(vendor=["Tax ID: 33-7194022"]), "AUTO_APPROVED"),
        ("unknown total label", make_pdf_bytes(["VoltEdge Supplies Ltd."], head, goods, ["Sum to settle $2,000.00"]), "NEEDS_REVIEW"),
        ("rows without $", doc(items=[("Cable", "1", "900.00", "900.00"), ("Plug", "1", "100.00", "100.00")]), "REJECTED"),
    ):
        engine.reset_state()
        got = run_pipeline("t.pdf", pdf)["decision"]
        assert got == expected, f"{label}: {got}"

    engine.reset_state()
    spaced = run_pipeline("t.pdf", make_pdf_bytes(["VoltEdge Supplies Ltd."], ["Invoice #: INV 2026 1043", *head[1:]], goods, ["Total Due: $2,000.00"]))
    assert spaced["invoice_number"] == "INV 2026 1043", spaced["invoice_number"]

    engine.reset_state()
    beside = make_pdf_bytes(["VoltEdge Supplies Ltd."], ["CREDIT NOTE", *head], goods, ["Total Due: $2,000.00"])
    assert run_pipeline("t.pdf", beside)["decision"] == "NEEDS_REVIEW", "title sharing a row with the vendor"

    # Second review: (label, pdf, decision). Never pay when unsure, never blame a vendor for our misread.
    cs = ["CloudScale Infrastructure Inc."]
    cs_meta = ["Invoice #: CS-1", "Invoice Date: 2026-12-18", "PO Reference: PO-2026-0881"]
    k8s = [("Kubernetes cluster", "1", "$4,000.00", "$4,000.00")]

    def cloud(total_lines, items=k8s, vendor=cs, meta=cs_meta):
        return make_pdf_bytes(vendor, meta, items, total_lines)

    std_tail = ["Subtotal: $4,000.00", "Tax (8%): $320.00", "Total Due: $4,320.00"]

    def tail(*middle, total="$4,320.00"):
        return ["Subtotal: $4,000.00", *middle, f"Total Due: {total}"]

    for label, pdf, expected in (
        ("baseline", cloud(std_tail), "AUTO_APPROVED"),
        ("tax without $ or colon", cloud(tail("Tax (8%) 320.00")), "AUTO_APPROVED"),
        ("tax with base amount", cloud(tail("Tax 8% on $4,000.00 $320.00")), "AUTO_APPROVED"),
        ("embedded tax", cloud(["VAT included (8%) $320.00", "Total Due: $4,000.00"]), "AUTO_APPROVED"),
        ("discount, no colon", cloud(tail("Tax: $320.00", "Discount -$200.00", total="$4,120.00")), "AUTO_APPROVED"),
        ("fuel surcharge", cloud(tail("Fuel surcharge: $75.00", total="$4,075.00")), "AUTO_APPROVED"),
        ("'Total Care' item", cloud(std_tail, [("Total Care for Kubernetes", "1", "$4,000.00", "$4,000.00")]), "AUTO_APPROVED"),
        ("buyer tax id first", cloud(std_tail, vendor=cs + ["Customer Tax ID: 12-3456789", "Tax ID: 84-2910442"]), "AUTO_APPROVED"),
        ("page number first", cloud(std_tail, vendor=["Page 1 of 1", *cs]), "AUTO_APPROVED"),
        ("From: prefix", cloud(std_tail, vendor=["From: " + cs[0]]), "AUTO_APPROVED"),
        ("deposit", cloud(std_tail + ["Less deposit received: -$2,000.00", "Balance Due: $2,320.00"]), "NEEDS_REVIEW"),
        ("paid in full", cloud(std_tail + ["PAID IN FULL"]), "NEEDS_REVIEW"),
        ("cancelled", cloud(std_tail, meta=cs_meta + ["CANCELLED"]), "NEEDS_REVIEW"),
        ("order confirmation", cloud(std_tail, meta=cs_meta + ["ORDER CONFIRMATION"]), "NEEDS_REVIEW"),
        ("two invoices", cloud(std_tail, meta=cs_meta + ["Invoice #: CS-2"]), "NEEDS_REVIEW"),
        ("wrong goods", cloud(std_tail, [("Cruise tickets", "1", "$4,000.00", "$4,000.00")]), "NEEDS_REVIEW"),
    ):
        engine.reset_state()
        got = run_pipeline("t.pdf", pdf)
        assert got["decision"] == expected, f"{label}: {got['decision']} - {got['summary']}"

    engine.reset_state()
    run_pipeline("a.pdf", cloud(std_tail, meta=["Invoice #: CS-7", "Invoice Date: 12/18/2026", cs_meta[2]]))
    again = run_pipeline("b.pdf", cloud(std_tail, meta=["Invoice #: CS-8", "Invoice Date: 18 Dec 2026", cs_meta[2]]))
    assert again["decision"] != "AUTO_APPROVED", "same bill, date written differently"

    # A flagged document cannot be approved without a written reason.
    engine.reset_state()
    held = run_pipeline("t.pdf", cloud(std_tail, meta=cs_meta + ["CANCELLED"]))
    try:
        api.resolve_run(held["run_id"], api.ResolveRequest(action="APPROVE", note="  "))
        raise AssertionError("approved without a reason")
    except api.HTTPException as e:
        assert e.status_code == 422
    assert api.resolve_run(held["run_id"], api.ResolveRequest(action="APPROVE", note="Vendor confirmed"))["run"]["decision"] == "APPROVED"

    engine.reset_state()
    prose = run_pipeline("t.pdf", make_pdf_bytes(["Shadow Holdings LLC"], cs_meta, k8s, std_tail + ["Reseller for CloudScale Infrastructure Inc."]))
    assert prose["decision"] == "REJECTED", f"a mention in a sentence is not the sender: {prose['decision']}"

    engine.reset_state()
    less = run_pipeline("t.pdf", cloud(tail("Tax: $320.00", "Discount: -$200.00", total="$4,120.00")))
    math = next(c for c in less["stages"][3]["details"]["checks"] if "Math" in c["rule"])
    assert "-$200.00" in math["detail"], math["detail"]

    def custom(rows, header="Description"):
        pdf = pymupdf.open()
        page = pdf.new_page()
        for i, line in enumerate(cs + cs_meta):
            page.insert_text((40, 50 + 15 * i), line)
        for x, word in zip((40, 300, 380, 470), (header, "Qty", "Rate", "Amount")):
            page.insert_text((x, 160), word)
        y = 180
        for row in rows:
            for x, cell_text in zip((40, 300, 380, 470), row):
                page.insert_text((x, y), cell_text)
            y += 18
        return pdf.tobytes()

    line = ("Kubernetes cluster", "1", "$4,000.00", "$4,000.00")
    short = ("Kubernetes cluster", "1", "$1,000.00", "$1,000.00")
    foot = [("Subtotal: $4,000.00",), ("Tax: $320.00",), ("Total Due: $4,320.00",)]
    for label, pdf, expected in (
        ("'Item' header, lines short of total", custom([short, *foot], "Item"), "REJECTED"),
        ("'Service' header", custom([line, *foot], "Service"), "AUTO_APPROVED"),
        ("unknown header", custom([short, *foot], "Widgets"), "NEEDS_REVIEW"),
        ("unknown fee row", custom([line, foot[0], foot[1], ("Environmental fee: $40.00",), ("Total Due: $4,360.00",)]), "NEEDS_REVIEW"),
        ("buyer tax id block", cloud(std_tail, vendor=["Bill To: Zamp Ops", "EIN: 12-3456789", *cs]), "NEEDS_REVIEW|AUTO_APPROVED"),
        ("PAID stamp", cloud(std_tail, meta=cs_meta + ["PAID"]), "NEEDS_REVIEW"),
        ("receipt", cloud(std_tail, meta=cs_meta + ["RECEIPT"]), "NEEDS_REVIEW"),
        ("draft after title", cloud(std_tail, meta=cs_meta + ["INVOICE - DRAFT"]), "NEEDS_REVIEW"),
        ("peso total", cloud(tail("Tax: $320.00", total="$4,320.00 MXN")), "NEEDS_REVIEW"),
        ("currency in words", cloud(std_tail + ["All amounts in Canadian dollars"]), "NEEDS_REVIEW"),
        ("quotation reference", cloud(std_tail, meta=cs_meta + ["Quotation ref: Q-552"]), "AUTO_APPROVED"),
        ("statement of work", cloud(std_tail, meta=cs_meta + ["Statement of Work: SOW-12"]), "AUTO_APPROVED"),
    ):
        engine.reset_state()
        got = run_pipeline("t.pdf", pdf)
        assert got["decision"] in expected.split("|"), f"{label}: {got['decision']} - {got['summary']}"

    for number in ("INV-01042", "1042", "INV-1O42", "INV-1042-A", "INV-1042-R1"):
        engine.reset_state()
        run_pipeline("a.pdf", cloud(["Total Due: $1,000.00"], [short], meta=["Invoice #: INV-1042", cs_meta[1], cs_meta[2]]))
        copy = run_pipeline("b.pdf", cloud(["Total Due: $1,000.00"], [short], meta=[f"Invoice #: {number}", "Invoice Date: 2026-12-19", cs_meta[2]]))
        assert copy["decision"] != "AUTO_APPROVED", f"renumbered copy {number}"

    engine.reset_state()
    held = run_pipeline("a.pdf", cloud(std_tail, meta=cs_meta + ["CANCELLED"]))
    api.resolve_run(held["run_id"], api.ResolveRequest(action="REJECT", note="Looks fraudulent"))
    assert run_pipeline("b.pdf", cloud(std_tail))["decision"] == "NEEDS_REVIEW", "clean copy of a refused invoice"

    # Vendor emails carry nothing internal, and every warning is visible as a check card.
    engine.reset_state()
    run_pipeline("a.pdf", cloud(std_tail))
    for bad in (cloud(std_tail), cloud(["Total Due: $9,000.00"], [("Kubernetes", "1", "$9,000.00", "$9,000.00")], meta=["Invoice #: CS-9", *cs_meta[1:]])):
        draft = run_pipeline("b.pdf", bad)["vendor_email_draft"]
        assert not any(w in draft for w in ("RUN-", "AUTO_APPROVED", "5%", "impersonation")), draft

    # Cards and counts agree; a credit note on a used-up PO gets no vendor email.
    engine.reset_state()
    blank = pymupdf.open()
    blank.new_page().insert_text((50, 80), "Meeting notes about the roadmap")
    stage = run_pipeline("n.pdf", blank.tobytes())["stages"][3]["details"]
    assert len(stage["blockers"]) == sum(c["status"] == "FAIL" for c in stage["checks"]), stage
    engine.reset_state()
    run_pipeline("a.pdf", cloud(std_tail))
    note = run_pipeline("b.pdf", cloud(["Total Due: $500.00"], [("Kubernetes", "1", "$500.00", "$500.00")], meta=["CREDIT NOTE", "Invoice #: CN-1", *cs_meta[1:]]))
    assert note["decision"] == "NEEDS_REVIEW" and not note["vendor_email_draft"], note["summary"]

    for bad in ({"po_tolerance_pct": 10, "po_tolerance_abs": 150, "review_band_pct": 5},):
        try:
            api.update_policy(api.PolicyUpdateRequest(**bad))
            raise AssertionError("review cap below tolerance was accepted")
        except api.HTTPException as e:
            assert e.status_code == 422
    try:
        api.process_upload_stream(api.ProcessUploadRequest(filename="x.pdf", content_base64=""))
        raise AssertionError("empty upload was accepted")
    except api.HTTPException as e:
        assert e.status_code == 400

    # Credit notes in either notation, and unreadable totals.
    for name, amount in (("minus", "-$500.00"), ("brackets", "($500.00)")):
        engine.reset_state()
        credit = run_pipeline(name, make_pdf_bytes(
            ["CREDIT NOTE", "CloudScale Infrastructure Inc."], cs_meta, [("Kubernetes", "1", amount, amount)], [f"Total Due: {amount}"]))
        assert credit["total_amount"] == -500.0, f"{name}: {credit['total_amount']}"
        assert credit["extracted"]["vendor_name"] == "CloudScale Infrastructure Inc.", credit["extracted"]["vendor_name"]
        assert credit["po_math"] is None and "$-" not in str(credit["stages"]), name
    engine.reset_state()
    for number in ("CN-99", "INV-BIG-1"):
        unread = run_pipeline(number, cloud(["Sum to settle $100.00"], [("Kubernetes", "1", "$100.00", "$100.00")], meta=[f"Invoice #: {number}", *cs_meta[1:]]))
    assert "Possible duplicate" not in unread["summary"], unread["summary"]

    columns = pymupdf.open()
    page = columns.new_page()
    for i, line in enumerate(["VoltEdge Supplies Ltd.", *head]):
        page.insert_text((40, 60 + 15 * i), line)
    for i, (label, value) in enumerate([("Subtotal", "$1,900.00"), ("Tax (10%)", "$190.00"), ("Total", "$2,090.00")]):
        page.insert_text((350, 300 + 18 * i), label)
    for i, value in enumerate(["$1,900.00", "$190.00", "$2,090.00"]):
        page.insert_text((500, 300 + 18 * i), value)
    engine.reset_state()
    assert run_pipeline("t.pdf", columns.tobytes())["total_amount"] == 2090.0, "two-column totals"

    engine.reset_state()
    with open(os.path.join(SAMPLES_DIR, "INV-SCAN-774.pdf"), "rb") as f:
        scan = run_pipeline("s.pdf", f.read())
    if "Tesseract" in scan["stages"][1]["summary"]:
        assert scan["extracted"]["vendor_name"] == "Meridian Design Studio", scan["extracted"]["vendor_name"]
    # Line rows depend on word positions, which only the Tesseract path provides.
    rows_read = len(scan["extracted"]["line_items"])
    assert rows_read == 1 if "Tesseract" in scan["stages"][1]["summary"] else rows_read <= 1, "scan line item"

    engine.reset_state()
    print("ALL 8 SCENARIOS + PAYMENT-CONTROL TESTS PASSED!")


if __name__ == "__main__":
    main()
