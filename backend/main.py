import base64
import json
import logging
import os
from datetime import datetime, timezone
import queue
import threading
import shutil
import time
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from engine import STATE_LOCK, load_state, process_invoice_stream, reset_state, save_state

app = FastAPI(title="Zamp AP Invoice Control Plane", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_STORED_PDFS = 50
UPLOADS_DIR = os.path.join(os.path.dirname(__file__), "data", "uploads")

SAMPLES_DIR = os.path.join(os.path.dirname(__file__), "sample_invoices")

SAMPLE_METADATA = [
    {
        "filename": "INV-2026-1042.pdf",
        "label": "Happy Path · Clean Native PDF",
        "tag": "HAPPY PATH",
        "expected": "AUTO_APPROVED",
        "description": "CloudScale Infrastructure Inc. · Explicit PO-2026-0881 · Separated 8% tax · Exact $4,320.00 match.",
    },
    {
        "filename": "INV-2026-1099.pdf",
        "label": "Edge Case 1 · Split PO + Fuel Surcharge",
        "tag": "EDGE CASE 1",
        "expected": "AUTO_APPROVED",
        "description": "Apex Logistics · Installment 2 of PO-2026-0912 ($6k prior paid) · $4,075 vs $4,000 remaining (+1.88% tolerance).",
    },
    {
        "filename": "INV-SCAN-774.pdf",
        "label": "Edge Case 2 · Scanned PDF + Implied PO",
        "tag": "EDGE CASE 2",
        "expected": "NEEDS_REVIEW",
        "description": "Meridian Design · Image-only PDF (0 text layer) · No PO # written · Embedded tax · Implied match to PO-2026-0904.",
    },
    {
        "filename": "INV-2026-1042-RESEND.pdf",
        "label": "Edge Case 3 · Same Invoice Sent Twice",
        "tag": "EDGE CASE 3",
        "expected": "REJECTED",
        "description": "CloudScale · Re-sent INV-2026-1042 with different filename/hash · Run Happy Path first, then run this!",
    },
    {
        "filename": "INV-MESSY-003.pdf",
        "label": "Edge Case 4 · Missing Fields & Math Mismatch",
        "tag": "EDGE CASE 4",
        "expected": "REJECTED",
        "description": "VoltEdge Supplies · Missing Invoice # & Date · Line items sum to $2,100 vs stated total $2,450.",
    },
]


def store_pdf(run_id: str, pdf_bytes: bytes) -> None:
    """Keep the source document so a reviewer can read it before approving."""
    os.makedirs(UPLOADS_DIR, exist_ok=True)
    with open(os.path.join(UPLOADS_DIR, f"{run_id}.pdf"), "wb") as f:
        f.write(pdf_bytes)
    stored = sorted(os.scandir(UPLOADS_DIR), key=lambda e: e.stat().st_mtime, reverse=True)
    for old in stored[MAX_STORED_PDFS:]:
        os.remove(old.path)


def sse(filename: str, pdf_bytes: bytes, api_key: str):
    """Stream each stage as the worker finishes it. The run completes even if the browser leaves."""
    events: queue.Queue = queue.Queue()

    def work():
        try:
            with STATE_LOCK:
                for evt in process_invoice_stream(filename, pdf_bytes, api_key):
                    if evt["event"] == "complete":
                        store_pdf(evt["data"]["run_id"], pdf_bytes)
                    events.put(evt)
        except Exception:
            logging.exception("Pipeline failed for %s", filename)
            events.put({"event": "error", "data": {"message": "Processing failed. Nothing was approved."}})
        finally:
            events.put(None)

    threading.Thread(target=work, daemon=True).start()
    while (evt := events.get()) is not None:
        yield f"data: {json.dumps(evt)}\n\n"
        if evt["event"] == "stage":
            time.sleep(0.25)  # deliberate pause so a person can follow each stage


class ProcessSampleRequest(BaseModel):
    filename: str
    gemini_api_key: str = ""


class ProcessUploadRequest(BaseModel):
    filename: str
    content_base64: str
    gemini_api_key: str = ""


class ResolveRequest(BaseModel):
    action: str  # "APPROVE" | "REJECT"
    note: str = ""
    verified_total: float | None = Field(default=None, gt=0, allow_inf_nan=False)


class PolicyUpdateRequest(BaseModel):
    po_tolerance_pct: float = Field(ge=0, le=50, allow_inf_nan=False)
    po_tolerance_abs: float = Field(ge=0, le=10_000, allow_inf_nan=False)
    review_band_pct: float = Field(ge=0, le=50, allow_inf_nan=False)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/samples")
def list_samples():
    return {"samples": SAMPLE_METADATA}


@app.get("/api/samples/{filename}/pdf")
def get_sample_pdf(filename: str):
    safe_name = os.path.basename(filename)
    path = os.path.join(SAMPLES_DIR, safe_name)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Sample PDF not found")
    return FileResponse(path, media_type="application/pdf", filename=safe_name, content_disposition_type="inline")


@app.get("/api/procurement")
def get_procurement():
    state = load_state()
    return {
        "policy": state["policy"],
        "approved_vendors": state["approved_vendors"],
        "purchase_orders": state["purchase_orders"],
    }


@app.post("/api/procurement/reset")
def reset_procurement():
    with STATE_LOCK:
        state = reset_state()
        shutil.rmtree(UPLOADS_DIR, ignore_errors=True)
        return {"status": "reset", "runs_count": len(state["runs"])}


@app.post("/api/policy")
def update_policy(req: PolicyUpdateRequest):
    if req.review_band_pct < req.po_tolerance_pct:
        raise HTTPException(status_code=422, detail="The review cap must be at least the auto-approve tolerance.")
    with STATE_LOCK:
        state = load_state()
        state["policy"]["po_tolerance_pct"] = max(0.0, min(50.0, req.po_tolerance_pct))
        state["policy"]["po_tolerance_abs"] = max(0.0, req.po_tolerance_abs)
        state["policy"]["review_band_pct"] = req.review_band_pct
        save_state(state)
        return {"policy": state["policy"]}


@app.get("/api/runs")
def get_runs():
    state = load_state()
    return {"runs": state["runs"]}


@app.post("/api/process/sample/stream")
def process_sample_stream(req: ProcessSampleRequest):
    safe_name = os.path.basename(req.filename)
    path = os.path.join(SAMPLES_DIR, safe_name)
    if not os.path.exists(path):
        raise HTTPException(status_code=404, detail="Sample PDF not found")
    with open(path, "rb") as f:
        pdf_bytes = f.read()

    api_key = req.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")

    return StreamingResponse(sse(safe_name, pdf_bytes, api_key), media_type="text/event-stream")


@app.post("/api/process/upload/stream")
def process_upload_stream(req: ProcessUploadRequest):
    try:
        raw_b64 = req.content_base64.split(",")[-1]
        pdf_bytes = base64.b64decode(raw_b64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid base64 PDF: {exc}")

    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail="PDF is larger than 10 MB")

    if b"%PDF" not in pdf_bytes[:1024]:
        raise HTTPException(status_code=400, detail="That file is not a PDF, so nothing was processed.")

    api_key = req.gemini_api_key or os.environ.get("GEMINI_API_KEY", "")

    # The name is shown and stored, so keep it short, printable and without folders.
    name = req.filename.encode("utf-8", "replace").decode("utf-8").replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if c.isprintable())[:120] or "upload.pdf"
    return StreamingResponse(sse(name, pdf_bytes, api_key), media_type="text/event-stream")


@app.get("/api/runs/{run_id}/pdf")
def get_run_pdf(run_id: str):
    # Only IDs we have recorded are turned into file paths.
    known = any(r["run_id"] == run_id for r in load_state()["runs"])
    path = os.path.join(UPLOADS_DIR, f"{run_id}.pdf")
    if not known or not os.path.exists(path):
        raise HTTPException(status_code=404, detail="No stored document for this run")
    return FileResponse(
        path,
        media_type="application/pdf",
        filename=f"{run_id}.pdf",
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@app.post("/api/runs/{run_id}/resolve")
def resolve_run(run_id: str, req: ResolveRequest):
    action = req.action.upper()
    if action not in ("APPROVE", "REJECT"):
        raise HTTPException(status_code=400, detail="Action must be APPROVE or REJECT")
    with STATE_LOCK:
        state = load_state()
        target = next((r for r in state["runs"] if r["run_id"] == run_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Run not found")
        if target["decision"] != "NEEDS_REVIEW":
            raise HTTPException(status_code=409, detail=f"Run is already {target['decision']}; only runs awaiting review can be resolved")

        if action == "APPROVE":
            failed = [s for s in target.get("stages", []) if s["stage"] == 4 and s["details"].get("blockers")]
            if req.verified_total is not None and target.get("total_amount") is not None:
                raise HTTPException(status_code=409, detail="Cannot override an already-extracted invoice total.")
            amt = round(req.verified_total, 2) if req.verified_total is not None else target.get("total_amount")
            if failed or not amt or amt <= 0:
                raise HTTPException(status_code=409, detail="This invoice failed safety checks, so it cannot be paid from here. Reject it or upload a corrected copy.")
            if target.get("note_required") and not (req.note or "").strip():
                raise HTTPException(status_code=422, detail="Write why this is safe to pay. It goes into the audit trail.")
            if req.verified_total is not None and target.get("total_amount") is None:
                target["total_amount"] = amt
                target.setdefault("extracted", {})["total_amount"] = amt
            po = next((p for p in state["purchase_orders"] if p["po_number"] == target.get("po_number")), None)
            if not po:
                raise HTTPException(status_code=409, detail="No purchase order to pay against")
            # The balance may have moved since this invoice was queued, so check it again.
            remaining = round(po["total_amount"] - po["already_invoiced_amount"], 2)
            if amt > round(remaining * (1 + state["policy"]["review_band_pct"] / 100), 2):
                raise HTTPException(status_code=409, detail=f"Only ${remaining:,.2f} is left on {po['po_number']}; this invoice is ${amt:,.2f}")
            po["already_invoiced_amount"] = round(po["already_invoiced_amount"] + amt, 2)
            po["status"] = "closed" if po["already_invoiced_amount"] >= po["total_amount"] else "partially_invoiced"
            target["decision"] = "APPROVED"
            target["human_resolution"] = {"action": "APPROVED_BY_ANALYST", "note": req.note or "Confirmed by AP Analyst"}
        else:
            target["decision"] = "REJECTED"
            target["human_resolution"] = {"action": "REJECTED_BY_ANALYST", "note": req.note or "Rejected by AP Analyst"}

        # The first decision stays on record; this says who changed it, from what, and when.
        target.setdefault("original_decision", "NEEDS_REVIEW")
        target.setdefault("original_summary", target["summary"])
        target["human_resolution"].update(
            previous_decision="NEEDS_REVIEW", reviewed_at=datetime.now(timezone.utc).isoformat()
        )

        # Keep the trace honest: the final stage now reflects the person's decision.
        if target.get("stages"):
            target["stages"][-1]["summary"] = f"Final Decision: {target['decision']} by AP Analyst"
            target["stages"][-1]["status"] = "passed" if target["decision"] == "APPROVED" else "failed"
            target["stages"][-1].setdefault("details", {}).update({
                "decision": target["decision"],
                "recommended_action": "Queue for ERP payment & update PO invoiced balance."
                if target["decision"] == "APPROVED" else "Do not pay. Rejected by the analyst.",
                "reasoning": target["summary"] if target["summary"].startswith(target["human_resolution"]["note"].rstrip(" ."))
                else f"{target['human_resolution']['note'].rstrip(' .')}. Originally: {target['summary']}",
            })
        target["summary"] = f"{target['human_resolution']['note'].rstrip(' .')}. Originally: {target['summary']}"
        save_state(state)
    return {"run": target}


frontend_dist = os.path.join(os.path.dirname(__file__), "..", "frontend", "dist")
if os.path.isdir(frontend_dist):
    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="static")
