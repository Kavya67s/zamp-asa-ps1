import os
import fitz  # PyMuPDF

SAMPLES_DIR = os.path.join(os.path.dirname(__file__), "sample_invoices")
os.makedirs(SAMPLES_DIR, exist_ok=True)


def draw_invoice_pdf(
    filename: str,
    header_title: str,
    vendor_lines: list[str],
    meta_lines: list[str],
    items: list[tuple[str, str, str, str]],
    totals_lines: list[str],
    footer_note: str = "",
    as_scanned_image: bool = False,
):
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)  # US Letter

    # Header bar
    page.draw_rect(fitz.Rect(0, 0, 612, 84), color=(0.10, 0.16, 0.28), fill=(0.10, 0.16, 0.28))
    page.insert_text((42, 48), header_title, fontsize=20, fontname="helv", color=(1, 1, 1))
    page.insert_text((42, 68), "BILL TO: Zamp Operations Corp · Accounts Payable", fontsize=9.5, fontname="helv", color=(0.78, 0.85, 0.95))

    # Vendor block (left) & Invoice Meta (right)
    y = 115
    for i, line in enumerate(vendor_lines):
        size = 12 if i == 0 else 9.5
        page.insert_text((42, y), line, fontsize=size, fontname="helv", color=(0.12, 0.14, 0.18))
        y += 16

    y_meta = 115
    for line in meta_lines:
        page.insert_text((350, y_meta), line, fontsize=10, fontname="helv", color=(0.12, 0.14, 0.18))
        y_meta += 16

    # Table header
    table_top = 225
    page.draw_rect(fitz.Rect(42, table_top, 570, table_top + 24), color=(0.93, 0.95, 0.98), fill=(0.93, 0.95, 0.98))
    page.insert_text((50, table_top + 16), "DESCRIPTION", fontsize=9, fontname="helv", color=(0.25, 0.30, 0.38))
    page.insert_text((320, table_top + 16), "QTY", fontsize=9, fontname="helv", color=(0.25, 0.30, 0.38))
    page.insert_text((390, table_top + 16), "UNIT PRICE", fontsize=9, fontname="helv", color=(0.25, 0.30, 0.38))
    page.insert_text((495, table_top + 16), "AMOUNT", fontsize=9, fontname="helv", color=(0.25, 0.30, 0.38))

    y_row = table_top + 42
    for desc, qty, unit_price, amount in items:
        page.insert_text((50, y_row), desc, fontsize=10, fontname="helv", color=(0.10, 0.12, 0.16))
        page.insert_text((325, y_row), qty, fontsize=10, fontname="helv", color=(0.10, 0.12, 0.16))
        page.insert_text((390, y_row), unit_price, fontsize=10, fontname="helv", color=(0.10, 0.12, 0.16))
        page.insert_text((495, y_row), amount, fontsize=10, fontname="helv", color=(0.10, 0.12, 0.16))
        page.draw_line((42, y_row + 8), (570, y_row + 8), color=(0.90, 0.92, 0.95), width=0.6)
        y_row += 28

    # Totals block
    y_tot = y_row + 22
    for i, line in enumerate(totals_lines):
        is_last = i == len(totals_lines) - 1
        page.insert_text(
            (370, y_tot),
            line,
            fontsize=11.5 if is_last else 10,
            fontname="helv",
            color=(0.08, 0.12, 0.22) if is_last else (0.25, 0.30, 0.38),
        )
        y_tot += 18

    if footer_note:
        page.insert_text((42, 720), footer_note, fontsize=9, fontname="helv", color=(0.40, 0.45, 0.52))

    out_path = os.path.join(SAMPLES_DIR, filename)
    if as_scanned_image:
        # Render to raster image and embed into a fresh PDF with 0 selectable text
        pix = page.get_pixmap(dpi=160)
        img_bytes = pix.tobytes("png")
        scanned_doc = fitz.open()
        s_page = scanned_doc.new_page(width=612, height=792)
        s_page.insert_image(fitz.Rect(0, 0, 612, 792), stream=img_bytes)
        scanned_doc.save(out_path)
        scanned_doc.close()
    else:
        doc.save(out_path)

    doc.close()
    return out_path


def generate_all():
    # 1. Happy Path: Clean Native PDF
    draw_invoice_pdf(
        filename="INV-2026-1042.pdf",
        header_title="INVOICE",
        vendor_lines=[
            "CloudScale Infrastructure Inc.",
            "Tax ID: US-EIN-84-2910442",
            "548 Market St, San Francisco, CA 94104",
            "billing@cloudscale.io",
        ],
        meta_lines=[
            "Invoice #: INV-2026-1042",
            "Invoice Date: 2026-12-18",
            "Due Date: 2027-01-17",
            "PO Reference: PO-2026-0881",
            "Currency: USD",
        ],
        items=[
            ("Production Kubernetes Cluster (Q4)", "1", "$2,500.00", "$2,500.00"),
            ("Managed PostgreSQL HA Instance", "1", "$1,200.00", "$1,200.00"),
            ("Network Egress & Backups", "1", "$300.00", "$300.00"),
        ],
        totals_lines=[
            "Subtotal: $4,000.00",
            "Tax (8.0%): $320.00",
            "Total Due: $4,320.00",
        ],
        footer_note="Payment Terms: Net 30. Thank you for your business.",
    )

    # 2. Edge Case 1: Split PO + Minor Fuel Surcharge Variance (within 2% / $150 tolerance)
    draw_invoice_pdf(
        filename="INV-2026-1099.pdf",
        header_title="INVOICE (FINAL INSTALLMENT)",
        vendor_lines=[
            "Apex Logistics Partners",
            "Tax ID: US-EIN-47-8831209",
            "900 Logistics Way, Chicago, IL 60607",
            "ar@apexlogistics.com",
        ],
        meta_lines=[
            "Invoice #: INV-2026-1099",
            "Invoice Date: 2026-12-20",
            "Due Date: 2027-02-03",
            "PO Reference: PO-2026-0912",
            "Currency: USD",
        ],
        items=[
            ("Regional Cold-Chain Freight (Phase 2)", "1", "$3,200.00", "$3,200.00"),
            ("Cold Storage Warehousing (Dec)", "1", "$800.00", "$800.00"),
            ("Winter Diesel Fuel Surcharge", "1", "$75.00", "$75.00"),
        ],
        totals_lines=[
            "Subtotal: $4,075.00",
            "Tax (0.0% Exempt): $0.00",
            "Total Due: $4,075.00",
        ],
        footer_note="Note: Installment 2 of 2 against PO-2026-0912 (Prior Invoice: INV-2026-0980 for $6,000.00).",
    )

    # 3. Edge Case 2: Scanned Image-Only PDF + Implied PO + Embedded Tax
    draw_invoice_pdf(
        filename="INV-SCAN-774.pdf",
        header_title="TAX INVOICE (SCANNED)",
        vendor_lines=[
            "Meridian Design Studio",
            "Tax ID: US-EIN-91-5520183",
            "214 Crosby St, New York, NY 10012",
            "accounts@meridiandesign.co",
        ],
        meta_lines=[
            "Invoice #: INV-SCAN-774",
            "Invoice Date: 2026-12-19",
            "Due Date: 2027-01-18",
            "Reference: Q4 Brand Retainer",
            "Currency: USD",
        ],
        items=[
            ("Q4 Brand & UX Retainer (Bundled, Tax Included)", "1", "$5,500.00", "$5,500.00"),
        ],
        totals_lines=[
            "Subtotal: $5,500.00",
            "Tax: Included (Embedded)",
            "Total Due: $5,500.00",
        ],
        footer_note="All applicable taxes included in bundled retainer fee.",
        as_scanned_image=True,
    )

    # 4. Edge Case 3: Semantic Duplicate Invoice (same Invoice # & Vendor, different file)
    draw_invoice_pdf(
        filename="INV-2026-1042-RESEND.pdf",
        header_title="INVOICE - REMINDER COPY",
        vendor_lines=[
            "CloudScale Infrastructure Inc.",
            "Tax ID: US-EIN-84-2910442",
            "548 Market St, San Francisco, CA 94104",
            "billing@cloudscale.io",
        ],
        meta_lines=[
            "Invoice #: INV-2026-1042",
            "Invoice Date: 2026-12-18",
            "Due Date: 2027-01-17",
            "PO Reference: PO-2026-0881",
            "Currency: USD",
        ],
        items=[
            ("Production Kubernetes Cluster (Q4)", "1", "$2,500.00", "$2,500.00"),
            ("Managed PostgreSQL HA Instance", "1", "$1,200.00", "$1,200.00"),
            ("Network Egress & Backups", "1", "$300.00", "$300.00"),
        ],
        totals_lines=[
            "Subtotal: $4,000.00",
            "Tax (8.0%): $320.00",
            "Total Due: $4,320.00",
        ],
        footer_note="Re-sent copy on 2026-12-26 for AP records.",
    )

    # 5. Edge Case 4: Missing Critical Fields + Line-Item Math Mismatch
    draw_invoice_pdf(
        filename="INV-MESSY-003.pdf",
        header_title="INVOICE",
        vendor_lines=[
            "VoltEdge Supplies Ltd.",
            "Tax ID: US-EIN-33-7194022",
            "410 Industrial Pkwy, Austin, TX 78701",
            "sales@voltedge.com",
        ],
        meta_lines=[
            "Invoice #: [MISSING]",
            "Invoice Date: [MISSING]",
            "PO Reference: PO-2026-0930",
            "Currency: USD",
        ],
        items=[
            ("APC Smart-UPS 1500VA Units", "3", "$500.00", "$1,500.00"),
            ("Heavy-Duty Rack Surge Protectors", "6", "$100.00", "$600.00"),
        ],
        totals_lines=[
            "Subtotal: $2,100.00",
            "Tax (0.0%): $0.00",
            "Total Due: $2,450.00",
        ],
        footer_note="Please remit payment immediately.",
    )

    print(f"Generated 5 sample PDFs in {SAMPLES_DIR}")


if __name__ == "__main__":
    generate_all()
