import React, { useEffect, useState, useRef } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Code2,
  Copy,
  Database,
  Download,
  Eye,
  FileText,
  KeyRound,
  LayoutDashboard,
  Loader2,
  Play,
  RefreshCw,
  ShieldAlert,
  SlidersHorizontal,
  Sparkles,
  Upload,
  X,
  XCircle,
} from 'lucide-react';

const PIPELINE_STAGE_NAMES = [
  'Ingestion & Document Profiling',
  'Structured Field Extraction',
  'Vendor & PO Matching',
  'Safety Checks',
  'Decision & Audit Output',
];

const DECISION_STYLES = {
  AUTO_APPROVED: {
    bg: 'bg-emerald-50 border-emerald-200',
    badge: 'bg-emerald-100 text-emerald-800 border-emerald-200',
    text: 'text-emerald-900',
    icon: CheckCircle2,
    label: 'AUTO-APPROVED',
  },
  APPROVED: {
    bg: 'bg-teal-50 border-teal-200',
    badge: 'bg-teal-100 text-teal-800 border-teal-200',
    text: 'text-teal-900',
    icon: CheckCircle2,
    label: 'ANALYST APPROVED',
  },
  NEEDS_REVIEW: {
    bg: 'bg-amber-50 border-amber-200',
    badge: 'bg-amber-100 text-amber-800 border-amber-200',
    text: 'text-amber-900',
    icon: AlertTriangle,
    label: 'NEEDS REVIEW',
  },
  REJECTED: {
    bg: 'bg-rose-50 border-rose-200',
    badge: 'bg-rose-100 text-rose-800 border-rose-200',
    text: 'text-rose-900',
    icon: XCircle,
    label: 'REJECTED',
  },
};

const STAGE_BADGE = {
  passed: 'bg-emerald-100 text-emerald-700',
  warning: 'bg-amber-100 text-amber-700',
  failed: 'bg-rose-100 text-rose-700',
};

const CHECK_BADGE = {
  CONFIRM: 'bg-amber-100 text-amber-800',
  PASS: 'bg-emerald-100 text-emerald-700',
  'PASS (TOLERANCE)': 'bg-teal-100 text-teal-700',
  WARN: 'bg-amber-100 text-amber-700',
  FAIL: 'bg-rose-100 text-rose-700',
  SKIPPED: 'bg-slate-100 text-slate-600',
};

function formatCurrency(val) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '—';
  return new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' }).format(val);
}

function StageHumanView({ stage }) {
  const d = stage.details || {};
  if (stage.stage === 1) {
    return (
      <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
        <div className="bg-slate-50 rounded-md p-2.5 border border-slate-200">
          <div className="text-[10px] uppercase text-slate-500 font-semibold">Document Type</div>
          <div className="font-semibold text-slate-900 mt-0.5">
            {d.doc_type === 'scanned_pdf' ? 'Scanned Image PDF' : 'Native Text PDF'}
          </div>
        </div>
        <div className="bg-slate-50 rounded-md p-2.5 border border-slate-200">
          <div className="text-[10px] uppercase text-slate-500 font-semibold">Extraction Engine</div>
          <div className="font-semibold text-slate-900 mt-0.5">{d.ocr_engine || '—'}</div>
        </div>
        <div className="bg-slate-50 rounded-md p-2.5 border border-slate-200">
          <div className="text-[10px] uppercase text-slate-500 font-semibold">Pages / File Hash</div>
          <div className="font-mono text-slate-700 mt-0.5 truncate">{d.page_count}p · {d.file_hash}</div>
        </div>
      </div>
    );
  }

  if (stage.stage === 2 && d.extracted) {
    const ex = d.extracted;
    return (
      <div className="space-y-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
          <span>Method: <strong className="text-slate-900">{d.extraction_method}</strong></span>
          <span>Mandatory fields found: <strong className="text-slate-900">{d.mandatory_fields_found || '—'}</strong></span>
        </div>
        {d.missing_critical_fields?.length > 0 && (
          <div className="bg-rose-50 border border-rose-200 text-rose-800 rounded-md px-3 py-2 font-medium">
            Missing mandatory fields: {d.missing_critical_fields.join(', ').replaceAll('_', ' ')}
          </div>
        )}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 bg-slate-50 rounded-md p-2.5 border border-slate-200">
          <div>
            <span className="text-[10px] uppercase text-slate-500 block">Vendor</span>
            <span className="font-semibold text-slate-900">{ex.vendor_name || '—'}</span>
          </div>
          <div>
            <span className="text-[10px] uppercase text-slate-500 block">Invoice #</span>
            <span className="font-mono font-semibold text-slate-900">{ex.invoice_number || 'MISSING'}</span>
          </div>
          <div>
            <span className="text-[10px] uppercase text-slate-500 block">PO Reference</span>
            <span className="font-mono font-semibold text-slate-900">{ex.po_reference || 'Not Cited'}</span>
          </div>
          <div>
            <span className="text-[10px] uppercase text-slate-500 block">Tax Mode / Total</span>
            <span className="font-semibold text-slate-900">{ex.tax_mode === 'embedded' ? 'Tax included' : ex.tax_mode === 'none' ? 'No tax' : 'Tax added'} · {formatCurrency(ex.total_amount)}</span>
          </div>
        </div>
        {ex.line_items?.length > 0 && (
          <table className="w-full text-left border border-slate-200 rounded-md overflow-hidden">
            <thead className="bg-slate-50 text-[10px] uppercase text-slate-500">
              <tr>
                <th className="px-2.5 py-1.5">Line Item</th>
                <th className="px-2.5 py-1.5 text-right">Qty</th>
                <th className="px-2.5 py-1.5 text-right">Amount</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {ex.line_items.map((li, i) => (
                <tr key={i}>
                  <td className="px-2.5 py-1.5 text-slate-800">{li.description}</td>
                  <td className="px-2.5 py-1.5 text-right font-mono text-slate-600">{li.qty}</td>
                  <td className="px-2.5 py-1.5 text-right font-mono font-medium text-slate-900">{formatCurrency(li.amount)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    );
  }

  if (stage.stage === 3) {
    return (
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
        <div className="bg-slate-50 rounded-md p-2.5 border border-slate-200">
          <div className="text-[10px] uppercase text-slate-500 font-semibold">Approved Vendor</div>
          <div className="font-semibold text-slate-900 mt-0.5">
            {d.matched_vendor ? `${d.matched_vendor.name} (${d.matched_vendor.vendor_id})` : 'Unverified'}
          </div>
        </div>
        <div className="bg-slate-50 rounded-md p-2.5 border border-slate-200">
          <div className="text-[10px] uppercase text-slate-500 font-semibold">PO Resolution</div>
          <div className="font-semibold text-slate-900 mt-0.5">
            {d.matched_po ? `${d.matched_po.po_number} (${d.po_match_type?.toUpperCase()})` : 'No Matching PO'}
          </div>
        </div>
        <div className="bg-slate-50 rounded-md p-2.5 border border-slate-200">
          <div className="text-[10px] uppercase text-slate-500 font-semibold">Remaining PO Balance</div>
          <div className="font-mono font-semibold text-indigo-700 mt-0.5">
            {formatCurrency(d.remaining_po_balance)}
          </div>
        </div>
      </div>
    );
  }

  if (stage.stage === 4 && d.checks) {
    return (
      <div className="space-y-2 text-xs">
        {d.checks.map((c, idx) => (
          <div key={idx} className="flex items-start justify-between gap-3 p-2.5 rounded-md bg-slate-50 border border-slate-200">
            <div>
              <div className="font-semibold text-slate-900">{c.rule}</div>
              <div className="text-slate-600 mt-0.5">{c.detail}</div>
            </div>
            <span className={`text-[10px] font-bold px-2 py-0.5 rounded-full shrink-0 ${CHECK_BADGE[c.status] || 'bg-slate-100 text-slate-700'}`}>
              {c.status}
            </span>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className="text-xs text-slate-700 space-y-1">
      <p><strong>Action:</strong> {d.recommended_action}</p>
      <p><strong>Reasoning:</strong> {d.reasoning}</p>
    </div>
  );
}

function HowItDecides({ policy }) {
  const groups = [
    ['Pays on its own', 'text-emerald-700', [
      'The vendor is approved and the purchase order is theirs, open and in the same currency.',
      'The invoice number, date and total were found, and the lines add up.',
      `It fits the remaining PO balance, or is over by no more than ${policy.po_tolerance_pct}% and $${policy.po_tolerance_abs}.`,
      'Nothing looks unusual.',
    ]],
    ['Asks a person', 'text-amber-700', [
      'We may have misread it: a field or a line could not be read, or it is a scan.',
      'It may not be payable: credit note, quote, cancelled, deposit or payment already made.',
      'It does not quite fit: PO not written on it, different goods, a look-alike of an earlier invoice.',
      `It is over the PO by up to ${policy.review_band_pct}%, or above the $${Number(policy.auto_approve_max_amount ?? 25000).toLocaleString('en-US')} auto-approval limit.`,
    ]],
    ['Rejects, and drafts a note to the vendor', 'text-rose-700', [
      'The vendor is not approved, or there is no matching purchase order.',
      'It is the same invoice sent twice.',
      'The invoice itself says a field is missing, or it clearly does not add up.',
      `It is more than ${policy.review_band_pct}% over what is left on the PO.`,
    ]],
  ];
  return (
    <div className="space-y-4">
      <p className="text-sm text-slate-700">
        One principle: <strong>when unsure, ask a person.</strong> Software reads the invoice; fixed rules, not an AI, decide about money.
      </p>
      <div className="grid gap-4 md:grid-cols-3">
        {groups.map(([title, colour, lines]) => (
          <div key={title} className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
            <h2 className={`text-sm font-semibold mb-2 ${colour}`}>{title}</h2>
            <ul className="list-disc pl-4 space-y-1.5 text-xs text-slate-700">
              {lines.map((line) => <li key={line}>{line}</li>)}
            </ul>
          </div>
        ))}
      </div>
      <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm text-xs text-slate-700">
        <h2 className="text-sm font-semibold mb-2">Assumptions and limits of this demo</h2>
        <ul className="list-disc pl-4 space-y-1.5">
          <li>Invoices are uploaded here; reading them from email and writing to an ERP are not built.</li>
          <li>One currency per PO. Tax is checked for arithmetic, not for the correct rate. Bank details are not checked.</li>
          <li>The built-in reader suits tabular invoices. Unusual layouts are often held for a person.</li>
          <li>There is no login, and data resets when the app is redeployed.</li>
        </ul>
      </div>
    </div>
  );
}

export default function App() {
  const [activeTab, setActiveTab] = useState('live');
  const [samples, setSamples] = useState([]);
  const [runs, setRuns] = useState([]);
  const [procurement, setProcurement] = useState({ approved_vendors: [], purchase_orders: [], policy: {} });
  const [geminiKey, setGeminiKey] = useState('');
  const [showKeyInput, setShowKeyInput] = useState(false);
  const [showPolicyPanel, setShowPolicyPanel] = useState(false);
  const [policyForm, setPolicyForm] = useState({ po_tolerance_pct: 2.0, po_tolerance_abs: 150.0, review_band_pct: 5.0 });
  const [previewPdf, setPreviewPdf] = useState(null);
  const resultRef = useRef(null);

  // Live run state
  const [isRunning, setIsRunning] = useState(false);
  const [activeFilename, setActiveFilename] = useState(null);
  const [liveStages, setLiveStages] = useState([]);
  const [currentRun, setCurrentRun] = useState(null);
  const [expandedStages, setExpandedStages] = useState({});
  const [rawJsonStages, setRawJsonStages] = useState({});
  const [copiedEmail, setCopiedEmail] = useState(false);
  const [error, setError] = useState('');
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [reviewNote, setReviewNote] = useState('');
  const [verifiedTotal, setVerifiedTotal] = useState('');

  const fileInputRef = useRef(null);

  const fetchAll = async () => {
    try {
      const [sRes, rRes, pRes] = await Promise.all([
        fetch('/api/samples'),
        fetch('/api/runs'),
        fetch('/api/procurement'),
      ]);
      if (sRes.ok) setSamples((await sRes.json()).samples || []);
      if (rRes.ok) setRuns((await rRes.json()).runs || []);
      if (pRes.ok) {
        const pData = await pRes.json();
        setProcurement(pData);
        if (pData.policy) {
          setPolicyForm({
            po_tolerance_pct: pData.policy.po_tolerance_pct ?? 2.0,
            po_tolerance_abs: pData.policy.po_tolerance_abs ?? 150.0,
            review_band_pct: pData.policy.review_band_pct ?? 5.0,
          });
        }
      }
    } catch (e) {
      console.error('Failed to load initial state', e);
    }
  };

  // On a phone the result sits below the scenario list, so bring it into view when a run starts.
  useEffect(() => {
    if (!isRunning) return;
    if (window.innerWidth < 1024) resultRef.current?.scrollIntoView({ behavior: 'smooth' });
    else window.scrollTo({ top: 0, behavior: 'smooth' });
  }, [isRunning]);

  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && setPreviewPdf(null);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    fetchAll();
  }, []);

  const consumeSSEStream = async (response) => {
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Request failed (${response.status})`);
    }
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    let finished = false;

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const parts = buffer.split('\n\n');
      buffer = parts.pop() || '';

      for (const part of parts) {
        const line = part.trim();
        if (!line.startsWith('data:')) continue;
        const payload = JSON.parse(line.slice(5).trim());
        if (payload.event === 'error') {
          throw new Error(payload.data.message);
        } else if (payload.event === 'stage') {
          setLiveStages((prev) => [...prev, payload.data]);
        } else if (payload.event === 'complete') {
          finished = true;
          setCurrentRun(payload.data);
          setIsRunning(false);
          await fetchAll();
        }
      }
    }
    if (!finished) throw new Error('The connection dropped before a decision. Check the Dashboard before re-running.');
  };

  const runSample = async (filename) => {
    setRawJsonStages({});
    setReviewNote('');
    setVerifiedTotal('');
    setError('');
    setActiveTab('live');
    setIsRunning(true);
    setActiveFilename(filename);
    setLiveStages([]);
    setCurrentRun(null);
    setExpandedStages({});

    try {
      const res = await fetch('/api/process/sample/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ filename, gemini_api_key: geminiKey }),
      });
      await consumeSSEStream(res);
    } catch (e) {
      console.error(e);
      setError(e.message);
      setIsRunning(false);
    }
  };

  const handleFileUpload = async (file) => {
    setRawJsonStages({});
    setReviewNote('');
    setVerifiedTotal('');
    if (!file) return;
    setError('');
    setActiveTab('live');
    setIsRunning(true);
    setActiveFilename(file.name);
    setLiveStages([]);
    setCurrentRun(null);
    setExpandedStages({});

    const reader = new FileReader();
    reader.onload = async () => {
      try {
        const res = await fetch('/api/process/upload/stream', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            filename: file.name,
            content_base64: reader.result,
            gemini_api_key: geminiKey,
          }),
        });
        await consumeSSEStream(res);
      } catch (e) {
        console.error(e);
        setError(e.message);
        setActiveFilename('');
        setIsRunning(false);
      }
    };
    reader.readAsDataURL(file);
  };

  const handleReset = async () => {
    if (runs.some((r) => !r.run_id.startsWith('RUN-SEED')) && !window.confirm('Clear all runs and PO balances?')) return;
    await fetch('/api/procurement/reset', { method: 'POST' });
    setCurrentRun(null);
    setLiveStages([]);
    setActiveFilename(null);
    await fetchAll();
  };

  const handleSavePolicy = async () => {
    const limits = { po_tolerance_pct: 50, po_tolerance_abs: 10000, review_band_pct: 50 };
    if (Object.entries(limits).some(([key, max]) => policyForm[key] === '' || !(Number(policyForm[key]) >= 0 && Number(policyForm[key]) <= max))) {
      setError('Those limits are not valid: use 0 to 50 for percentages and 0 to 10,000 for the dollar cap.');
      return;
    }
    if (Number(policyForm.review_band_pct) < Number(policyForm.po_tolerance_pct)) {
      setError('The review cap must be at least the auto-approve tolerance.');
      return;
    }
    const res = await fetch('/api/policy', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        po_tolerance_pct: Number(policyForm.po_tolerance_pct),
        po_tolerance_abs: Number(policyForm.po_tolerance_abs),
        review_band_pct: Number(policyForm.review_band_pct),
      }),
    });
    if (res.ok) {
      setError('');
      setShowPolicyPanel(false);
      await fetchAll();
    } else {
      setError('Those limits are not valid: use 0 to 50 for percentages and 0 to 10,000 for the dollar cap.');
    }
  };

  const handleResolve = async (runId, action) => {
    const note = reviewNote.trim();
    const vt = verifiedTotal.trim() ? Number(verifiedTotal) : null;
    const res = await fetch(`/api/runs/${runId}/resolve`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, note, ...(vt ? { verified_total: vt } : {}) }),
    });
    if (res.ok) {
      const data = await res.json();
      setError('');
      setReviewNote('');
      setVerifiedTotal('');
      setCurrentRun(data.run);
      setLiveStages(data.run.stages || []);
      await fetchAll();
    } else {
      setError((await res.json().catch(() => ({}))).detail || 'Could not resolve this run');
    }
  };

  const toggleStage = (num) => {
    setExpandedStages((prev) => ({ ...prev, [num]: !prev[num] }));
  };

  const inspectRun = (run) => {
    setRawJsonStages({});
    setReviewNote('');
    setVerifiedTotal('');
    setCurrentRun(run);
    setLiveStages(run.stages || []);
    setActiveFilename(run.filename);
    setExpandedStages({});
    setActiveTab('live');
  };

  const reasonsFor = (run) => {
    if (run.human_resolution || run.decision === 'AUTO_APPROVED') return [];
    const checks = run.stages?.find((st) => st.stage === 4)?.details;
    return [...(checks?.blockers || []), ...(checks?.warnings || [])];
  };

  const exportCsv = () => {
    // Text from an uploaded PDF must never be run as a spreadsheet formula.
    const cell = (v) => `"${String(v ?? '').replace(/^[=+\-@\t\r]/, "'$&").replace(/"/g, '""')}"`;
    const head = ['Processed', 'Run ID', 'File', 'Vendor', 'Invoice #', 'PO #', 'Amount', 'Decision', 'Reason'];
    const body = visibleRuns.map((r) => [r.processed_at, r.run_id, r.filename, r.vendor_name, r.invoice_number,
      r.po_number, r.total_amount, r.decision, r.summary]);
    const url = URL.createObjectURL(new Blob([[head, ...body].map((row) => row.map(cell).join(',')).join('\n')], { type: 'text/csv' }));
    const a = document.createElement('a');
    a.href = url;
    a.download = 'invoice-runs.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  // The seeded prior installment is ledger history, not something this process decided.
  const processed = runs.filter((r) => !r.run_id.startsWith('RUN-SEED'));
  const visibleRuns = statusFilter === 'ALL' ? processed : processed.filter((r) => r.decision === statusFilter);

  const stats = {
    total: processed.length,
    autoApproved: processed.filter((r) => r.decision === 'AUTO_APPROVED').length,
    analystApproved: processed.filter((r) => r.decision === 'APPROVED').length,
    review: processed.filter((r) => r.decision === 'NEEDS_REVIEW').length,
    rejected: processed.filter((r) => r.decision === 'REJECTED').length,
    touchlessRate: processed.length
      ? Math.round((processed.filter((r) => r.decision === 'AUTO_APPROVED').length / processed.length) * 100)
      : 0,
    blockedValue: runs
      .filter((r) => r.decision === 'REJECTED' && r.total_amount > 0) // a credit note must not shrink the figure
      .reduce((acc, r) => acc + Number(r.total_amount), 0),
  };

  const downloadAuditJson = (run) => {
    const blob = new Blob([JSON.stringify(run, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${run.run_id}-audit.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Top Navbar */}
      <header className="bg-white border-b border-slate-200 sticky top-0 z-20">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-3 min-h-16 flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-lg bg-indigo-600 text-white flex items-center justify-center font-bold text-lg shadow-sm">
              Z
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="font-semibold text-slate-900 text-base leading-tight">
                  AP Invoice Control Plane
                </h1>
                <span className="text-[11px] font-medium px-2 py-0.5 rounded-full bg-indigo-50 text-indigo-700 border border-indigo-200">
                  PS-1 · Kavya Soni
                </span>
              </div>
              <p className="text-xs text-slate-500">
                End-to-end automated PDF ingestion, PO matching &amp; policy decision engine
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              onClick={() => {
                setShowPolicyPanel(!showPolicyPanel);
                setShowKeyInput(false);
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-slate-100 text-slate-700 border border-slate-200 hover:bg-slate-200 transition cursor-pointer"
              title="Configure live PO tolerance rules"
            >
              <SlidersHorizontal className="w-3.5 h-3.5" />
              Policy ({procurement.policy?.po_tolerance_pct ?? 2}% / ${procurement.policy?.po_tolerance_abs ?? 150})
            </button>

            <button
              onClick={() => {
                setShowKeyInput(!showKeyInput);
                setShowPolicyPanel(false);
              }}
              className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium border transition cursor-pointer ${
                geminiKey
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : 'bg-slate-100 text-slate-700 border-slate-200 hover:bg-slate-200'
              }`}
              title="Configure optional Gemini API Key for Vision OCR"
            >
              <KeyRound className="w-3.5 h-3.5" />
              {geminiKey ? 'Gemini Vision' : 'Local OCR + Rules'}
            </button>

            <div className="flex bg-slate-100 p-1 rounded-lg border border-slate-200">
              <button
                onClick={() => { setActiveTab('live'); setShowKeyInput(false); }}
                className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                  activeTab === 'live' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <Activity className="w-3.5 h-3.5" />
                Live Run
              </button>
              <button
                onClick={() => { setActiveTab('dashboard'); setShowKeyInput(false); }}
                className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                  activeTab === 'dashboard' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <LayoutDashboard className="w-3.5 h-3.5" />
                Dashboard ({processed.length})
              </button>
              <button
                onClick={() => { setActiveTab('rules'); setShowKeyInput(false); }}
                className={`inline-flex items-center gap-1.5 px-3 py-1 rounded-md text-xs font-medium transition cursor-pointer ${
                  activeTab === 'rules' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                How it decides
              </button>
            </div>

            <button
              onClick={handleReset}
              disabled={isRunning}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 transition cursor-pointer"
              title="Reset demo state & PO balances"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Reset
            </button>
          </div>
        </div>

        {showPolicyPanel && (
          <div className="bg-indigo-50/60 border-t border-indigo-200 px-6 py-3">
            <div className="max-w-7xl mx-auto flex flex-wrap items-center gap-4 text-xs">
              <span className="font-semibold text-indigo-950">Live AP Policy Thresholds:</span>
              <label className="flex items-center gap-1.5 text-slate-700">
                Auto-Approve Tolerance %:
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  max="50"
                  value={policyForm.po_tolerance_pct}
                  onChange={(e) => setPolicyForm({ ...policyForm, po_tolerance_pct: e.target.value })}
                  className="w-16 px-2 py-1 bg-white border border-slate-300 rounded font-mono"
                />
              </label>
              <label className="flex items-center gap-1.5 text-slate-700">
                Max Dollar Cap ($):
                <input
                  type="number"
                  step="10"
                  min="0"
                  max="10000"
                  value={policyForm.po_tolerance_abs}
                  onChange={(e) => setPolicyForm({ ...policyForm, po_tolerance_abs: e.target.value })}
                  className="w-20 px-2 py-1 bg-white border border-slate-300 rounded font-mono"
                />
              </label>
              <label className="flex items-center gap-1.5 text-slate-700">
                Review Escalation Cap %:
                <input
                  type="number"
                  step="0.5"
                  min="0"
                  max="50"
                  value={policyForm.review_band_pct}
                  onChange={(e) => setPolicyForm({ ...policyForm, review_band_pct: e.target.value })}
                  className="w-16 px-2 py-1 bg-white border border-slate-300 rounded font-mono"
                />
              </label>
              <span className="text-[11px] text-slate-500">
                Auto-Approval Cap: <strong>{formatCurrency(procurement.policy?.auto_approve_max_amount ?? 25000)}</strong>
              </span>
              <button
                onClick={handleSavePolicy}
                className="px-3 py-1 rounded-md bg-indigo-600 text-white font-semibold hover:bg-indigo-700 cursor-pointer"
              >
                Apply Policy
              </button>
            </div>
          </div>
        )}

        {showKeyInput && (
          <div className="bg-slate-50 border-t border-slate-200 px-6 py-2.5">
            <div className="max-w-7xl mx-auto flex items-center gap-3">
              <Sparkles className="w-4 h-4 text-indigo-600 shrink-0" />
              <span className="text-xs text-slate-600">
                Optional Gemini API key, to read scans with Gemini. Kept only in this tab, never saved:
              </span>
              <input
                type="password"
                value={geminiKey}
                onChange={(e) => setGeminiKey(e.target.value)}
                placeholder="AIza..."
                className="flex-1 max-w-sm px-2.5 py-1 text-xs bg-white border border-slate-300 rounded-md focus:outline-none focus:ring-2 focus:ring-indigo-500"
              />
              {geminiKey && (
                <button onClick={() => setGeminiKey('')} className="text-xs font-medium text-rose-600 cursor-pointer">
                  Clear
                </button>
              )}
              <button
                onClick={() => setShowKeyInput(false)}
                className="text-xs font-medium text-indigo-600 hover:text-indigo-800 cursor-pointer"
              >
                Done
              </button>
            </div>
          </div>
        )}
      </header>

      {/* Main Content */}
      <main className="max-w-7xl w-full mx-auto px-4 sm:px-6 py-6 flex-1">
        {error && (
          <div role="alert" className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-800">
            {error}
          </div>
        )}
        {activeTab === 'rules' ? (
          <HowItDecides policy={procurement.policy?.po_tolerance_pct != null ? procurement.policy : policyForm} />
        ) : activeTab === 'live' ? (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            {/* Left Sidebar: Inputs & Test Scenarios */}
            <div className="lg:col-span-4 space-y-5 min-w-0">
              {/* Upload Box */}
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3">
                  Upload Real Invoice PDF
                </h2>
                <input
                  ref={fileInputRef}
                  type="file"
                  accept=".pdf,application/pdf"
                  className="hidden"
                  onChange={(e) => {
                    handleFileUpload(e.target.files?.[0]);
                    e.target.value = ''; // allow re-selecting the same file
                  }}
                />
                <button
                  onClick={() => fileInputRef.current?.click()}
                  disabled={isRunning}
                  className="w-full border-2 border-dashed border-slate-300 hover:border-indigo-400 hover:bg-indigo-50/40 rounded-lg p-4 flex flex-col items-center justify-center gap-1.5 transition cursor-pointer disabled:opacity-50"
                >
                  <Upload className="w-5 h-5 text-indigo-600" />
                  <span className="text-xs font-medium text-slate-700">
                    Click to upload any PDF invoice
                  </span>
                  <span className="text-[11px] text-slate-400">
                    Runs live 5-stage extraction &amp; PO matching
                  </span>
                </button>
              </div>

              {/* Pre-built Demo Scenarios */}
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <div className="flex items-center justify-between mb-3">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Prepared Demo Scenarios
                  </h2>
                  <span className="text-[11px] text-slate-400">1 Happy + 4 Edge Cases</span>
                </div>
                <div className="space-y-2.5">
                  {samples.map((s) => {
                    const isActive = activeFilename === s.filename;
                    const needsOriginal = s.filename.includes('RESEND') &&
                      !runs.some((r) => r.invoice_number === 'INV-2026-1042' && r.decision !== 'REJECTED');
                    return (
                      <div
                        key={s.filename}
                        className={`rounded-lg border p-3 transition ${
                          isActive
                            ? 'border-indigo-300 bg-indigo-50/40'
                            : 'border-slate-200 hover:border-slate-300 bg-white'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                            {s.tag}
                          </span>
                          <span className="text-[10px] font-medium text-slate-500">
                            Expected: {s.expected.replace('_', '-')}
                          </span>
                        </div>
                        <p className="text-xs font-semibold text-slate-900 mb-1">{s.label}</p>
                        <p className="text-[11px] text-slate-600 leading-relaxed mb-2.5">
                          {s.description}
                        </p>
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() => runSample(s.filename)}
                            disabled={isRunning || needsOriginal}
                            className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-md bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium transition disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
                          >
                            <Play className="w-3 h-3" />
                            {needsOriginal ? 'Run the Happy Path first' : 'Run Live'}
                          </button>
                          <button
                            onClick={() => setPreviewPdf(s)}
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md border border-slate-200 text-slate-700 hover:bg-slate-50 text-xs font-medium transition cursor-pointer"
                            title="Preview PDF inline"
                          >
                            <Eye className="w-3.5 h-3.5" />
                            PDF
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>

            {/* Right Panel: Decision Banner (Above Fold) + Live Execution Pipeline */}
            <div className="lg:col-span-8 space-y-5 min-w-0">
              {!activeFilename && liveStages.length === 0 ? (
                <div className="bg-white rounded-xl border border-slate-200 p-12 text-center shadow-sm">
                  <div className="w-12 h-12 rounded-full bg-indigo-50 text-indigo-600 flex items-center justify-center mx-auto mb-3">
                    <FileText className="w-6 h-6" />
                  </div>
                  <h3 className="text-base font-semibold text-slate-900 mb-1">
                    Ready to Process an Invoice
                  </h3>
                  <p className="text-sm text-slate-500 max-w-md mx-auto">
                    Select one of the prepared scenarios on the left or upload your own PDF to watch the 5-stage pipeline execute in real time.
                  </p>
                </div>
              ) : (
                <>
                  {/* Active Run Header */}
                  <div ref={resultRef} className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-center justify-between">
                    <div className="flex items-center gap-3">
                      <FileText className="w-5 h-5 text-indigo-600" />
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-semibold text-sm text-slate-900">{activeFilename}</span>
                          {currentRun && (
                            <span className="text-[11px] font-mono text-slate-500 bg-slate-100 px-2 py-0.5 rounded">
                              {currentRun.run_id}
                            </span>
                          )}
                        </div>
                        <p className="text-xs text-slate-500">
                          {isRunning
                            ? `Executing stage ${Math.min(liveStages.length + 1, 5)} of 5...`
                            : liveStages.length
                              ? `Completed ${liveStages.length} pipeline stage(s)`
                              : 'Earlier payment on record, loaded as ledger history'}
                        </p>
                      </div>
                    </div>
                    {isRunning && (
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium text-indigo-700 bg-indigo-50 px-3 py-1 rounded-full">
                        <span className="w-2 h-2 rounded-full bg-indigo-600 animate-ping" />
                        Running Live
                      </span>
                    )}
                  </div>

                  {/* Final Decision Card (Placed Above Pipeline so it's immediately visible!) */}
                  {currentRun && (() => {
                    const style = DECISION_STYLES[currentRun.decision] || DECISION_STYLES.NEEDS_REVIEW;
                    const Icon = style.icon;
                    return (
                      <div className={`rounded-xl border p-5 shadow-sm ${style.bg}`}>
                        <div className="flex flex-wrap items-start justify-between gap-4 mb-4">
                          <div className="flex items-start gap-3 flex-1 min-w-0">
                            <Icon className={`w-6 h-6 mt-0.5 shrink-0 ${style.text}`} />
                            <div>
                              <div className="flex items-center gap-2 mb-1">
                                <span className={`text-xs font-bold px-2.5 py-0.5 rounded-full border ${style.badge}`}>
                                  {style.label}
                                </span>
                                {currentRun.human_resolution && (
                                  <span className="text-xs font-medium text-slate-700 bg-white/80 px-2 py-0.5 rounded border border-slate-200">
                                    {currentRun.human_resolution.note}
                                  </span>
                                )}
                              </div>
                              <p className={`text-sm font-medium ${style.text}`}>
                                {reasonsFor(currentRun).length > 1
                                  ? currentRun.decision === 'REJECTED' ? 'Not paid. Problems found:' : 'Waiting for a person. Please check:'
                                  : currentRun.human_resolution
                                    ? currentRun.summary.slice(Math.max(0, currentRun.summary.indexOf('Originally:')))
                                    : currentRun.summary}
                              </p>
                              {reasonsFor(currentRun).length > 1 && (
                                <ul className="mt-1.5 list-disc pl-4 space-y-0.5 text-xs">
                                  {reasonsFor(currentRun).map((reason) => <li key={reason}>{reason}</li>)}
                                </ul>
                              )}
                            </div>
                          </div>

                          {/* Review needs its own row; otherwise the two links stay together top right. */}
                          <div className={`flex flex-wrap items-center gap-2 ${currentRun.decision === 'NEEDS_REVIEW' ? 'basis-full pl-9' : 'basis-full pl-9 sm:basis-auto sm:pl-0 sm:shrink-0'}`}>
                            {currentRun.decision === 'NEEDS_REVIEW' && (() => {
                            const hasBlockers = Boolean(currentRun.stages?.find((s) => s.stage === 4)?.details?.blockers?.length);
                            const canKeyTotal = !hasBlockers && currentRun.total_amount == null;
                            const hasPayableTotal = currentRun.total_amount != null || (canKeyTotal && Number(verifiedTotal) > 0);
                            return (
                            <div className="flex flex-wrap items-center gap-2">
                              {canKeyTotal && (
                                <input
                                  type="number"
                                  min="0.01"
                                  step="0.01"
                                  value={verifiedTotal}
                                  onChange={(e) => setVerifiedTotal(e.target.value)}
                                  aria-label="Verified total amount"
                                  placeholder="Key in total ($)"
                                  className="px-2.5 py-1.5 w-32 text-xs font-mono bg-white border border-slate-300 rounded-lg"
                                />
                              )}
                              <input
                                value={reviewNote}
                                onChange={(e) => setReviewNote(e.target.value)}
                                aria-label="Review note"
                                placeholder={hasBlockers
                                  ? 'Reason for rejecting (optional)'
                                  : currentRun.note_required ? 'Why is this safe to pay? (required)' : 'Note for the audit trail (optional)'}
                                className="px-2.5 py-1.5 w-60 text-xs bg-white border border-slate-300 rounded-lg"
                              />
                              {!hasBlockers && (
                              <button
                                onClick={() => handleResolve(currentRun.run_id, 'APPROVE')}
                                disabled={!hasPayableTotal || (currentRun.note_required && !reviewNote.trim())}
                                title={!hasPayableTotal ? 'Key in the verified total first' : (currentRun.note_required && !reviewNote.trim() ? 'Add a reason first' : undefined)}
                                className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold shadow-sm disabled:opacity-50 disabled:cursor-not-allowed cursor-pointer"
                              >
                                Approve &amp; Pay
                              </button>
                              )}
                              <button
                                onClick={() => handleResolve(currentRun.run_id, 'REJECT')}
                                className="px-3.5 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-semibold shadow-sm cursor-pointer"
                              >
                                Reject
                              </button>
                            </div>
                            );
                          })()}
                            {!currentRun.run_id.startsWith('RUN-SEED') && (
                            <a
                              href={`/api/runs/${currentRun.run_id}/pdf`}
                              target="_blank"
                              rel="noreferrer"
                              className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white/90 hover:bg-white border border-slate-200 text-slate-700 text-xs font-medium"
                            >
                              <Eye className="w-3.5 h-3.5" />
                              View invoice
                            </a>
                          )}
                          <button
                            onClick={() => downloadAuditJson(currentRun)}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-white/90 hover:bg-white border border-slate-200 text-slate-700 text-xs font-medium shadow-xs cursor-pointer"
                            title="Export full audit record as JSON"
                          >
                            <Download className="w-3.5 h-3.5" />
                            Audit JSON
                          </button>
                          </div>
                        </div>

                        {/* Extracted Summary Grid */}
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 bg-white/85 rounded-lg p-3 border border-white">
                          <div>
                            <div className="text-[10px] uppercase text-slate-500 font-semibold">Vendor</div>
                            <div className="text-xs font-semibold text-slate-900">{currentRun.vendor_name}</div>
                          </div>
                          <div>
                            <div className="text-[10px] uppercase text-slate-500 font-semibold">Invoice #</div>
                            <div className="text-xs font-mono font-semibold text-slate-900">{currentRun.invoice_number}</div>
                          </div>
                          <div>
                            <div className="text-[10px] uppercase text-slate-500 font-semibold">Matched PO</div>
                            <div className="text-xs font-mono font-semibold text-slate-900">{currentRun.po_number}</div>
                          </div>
                          <div>
                            <div className="text-[10px] uppercase text-slate-500 font-semibold">Total Amount</div>
                            <div className="text-xs font-mono font-bold text-slate-900">
                              {formatCurrency(currentRun.total_amount)}
                            </div>
                          </div>
                        </div>

                        {currentRun.summary?.includes('Duplicate invoice') && (
                          <p className="mt-2 text-xs text-slate-600">
                            Running a demo scenario twice counts as sending the same invoice twice. Press Reset to start again.
                          </p>
                        )}

                        {currentRun.po_math && (
                          <div className="mt-3 bg-white/85 rounded-lg p-3 border border-white text-xs text-slate-700">
                            <span className="font-semibold text-slate-900">The math in one line: </span>
                            PO {formatCurrency(currentRun.po_math.po_total)} − already invoiced{' '}
                            {formatCurrency(currentRun.po_math.previously_invoiced)} ={' '}
                            {formatCurrency(currentRun.po_math.remaining)} left. This invoice is{' '}
                            {formatCurrency(currentRun.po_math.this_invoice)}
                            {currentRun.po_math.over_by > 0
                              ? `, ${formatCurrency(currentRun.po_math.over_by)} over.`
                              : ', which fits.'}
                          </div>
                        )}

                        {/* Vendor Clarification Draft if Rejected */}
                        {currentRun.vendor_email_draft && (
                          <div className="mt-4 bg-white rounded-lg border border-rose-200 p-3.5">
                            <div className="flex items-center justify-between mb-2">
                              <span className="text-xs font-semibold text-rose-900 flex items-center gap-1.5">
                                <ShieldAlert className="w-4 h-4" />
                                Auto-Generated Vendor Notice
                              </span>
                              <button
                                onClick={() => {
                                  navigator.clipboard.writeText(currentRun.vendor_email_draft);
                                  setCopiedEmail(true);
                                  setTimeout(() => setCopiedEmail(false), 1800);
                                }}
                                className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-600 hover:text-slate-900 cursor-pointer"
                              >
                                <Copy className="w-3 h-3" />
                                {copiedEmail ? 'Copied!' : 'Copy Draft'}
                              </button>
                            </div>
                            <pre className="text-xs text-slate-700 whitespace-pre-wrap font-sans leading-relaxed">
                              {currentRun.vendor_email_draft}
                            </pre>
                          </div>
                        )}
                      </div>
                    );
                  })()}

                  {/* 5-Stage Pipeline Stepper */}
                  <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm space-y-3">
                    <div className="flex items-center justify-between">
                      <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                        Stage-by-Stage Audit Trace
                      </h3>
                      <span className="text-[11px] text-slate-400">Click any stage to inspect evidence</span>
                    </div>
                    <div className="space-y-2.5">
                      {PIPELINE_STAGE_NAMES.map((stageTitle, idx) => {
                        const stageNum = idx + 1;
                        const st = liveStages.find((s) => s.stage === stageNum);
                        const isCurrentlyActive = isRunning && liveStages.length + 1 === stageNum;

                        if (!st) {
                          if (!isRunning && liveStages.length > 0) return null;
                          return (
                            <div
                              key={stageNum}
                              className={`border rounded-lg px-3.5 py-2.5 flex items-center justify-between ${
                                isCurrentlyActive
                                  ? 'border-indigo-300 bg-indigo-50/40'
                                  : 'border-slate-200 bg-slate-50/40 opacity-60'
                              }`}
                            >
                              <div className="flex items-center gap-3">
                                <span className="w-6 h-6 rounded-full bg-white border border-slate-300 text-xs font-bold flex items-center justify-center shrink-0">
                                  {isCurrentlyActive ? (
                                    <Loader2 className="w-3.5 h-3.5 text-indigo-600 animate-spin" />
                                  ) : (
                                    stageNum
                                  )}
                                </span>
                                <div>
                                  <span className="text-xs font-semibold text-slate-900">{stageTitle}</span>
                                  <p className="text-[11px] text-slate-500">
                                    {isCurrentlyActive ? 'Executing live...' : 'Queued'}
                                  </p>
                                </div>
                              </div>
                            </div>
                          );
                        }

                        const isOpen = !!expandedStages[st.stage];
                        const showRaw = !!rawJsonStages[st.stage];
                        return (
                          <div key={st.stage} className="border border-slate-200 rounded-lg overflow-hidden">
                            <button
                              onClick={() => toggleStage(st.stage)}
                              className="w-full px-3.5 py-2.5 flex items-center justify-between bg-slate-50/70 hover:bg-slate-100/70 transition text-left cursor-pointer"
                            >
                              <div className="flex items-center gap-3 min-w-0">
                                <span className="w-6 h-6 rounded-full bg-white border border-slate-300 text-xs font-bold flex items-center justify-center shrink-0">
                                  {st.stage}
                                </span>
                                <div className="min-w-0">
                                  <div className="flex items-center gap-2">
                                    <span className="text-xs font-semibold text-slate-900">
                                      {st.name}
                                    </span>
                                    <span className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${STAGE_BADGE[st.status]}`}>
                                      {st.status}
                                    </span>
                                  </div>
                                  <p className="text-xs text-slate-600 truncate">{st.summary}</p>
                                </div>
                              </div>
                              <div className="flex items-center gap-2 shrink-0 ml-2">
                                <span className="text-[11px] font-mono text-slate-400 flex items-center gap-1">
                                  <Clock className="w-3 h-3" />
                                  {st.duration_ms || "<1"}ms
                                </span>
                                {isOpen ? (
                                  <ChevronDown className="w-4 h-4 text-slate-400" />
                                ) : (
                                  <ChevronRight className="w-4 h-4 text-slate-400" />
                                )}
                              </div>
                            </button>

                            {isOpen && (
                              <div className="p-3.5 bg-white border-t border-slate-200 space-y-2.5">
                                <div className="flex justify-end">
                                  <button
                                    onClick={() => setRawJsonStages((p) => ({ ...p, [st.stage]: !p[st.stage] }))}
                                    className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-500 hover:text-slate-900 cursor-pointer"
                                  >
                                    <Code2 className="w-3.5 h-3.5" />
                                    {showRaw ? 'Structured View' : 'Raw JSON'}
                                  </button>
                                </div>
                                {showRaw ? (
                                  <pre className="bg-slate-900 text-slate-100 p-3 rounded-lg whitespace-pre-wrap break-words text-[11px] leading-relaxed">
                                    {JSON.stringify(st.details, null, 2)}
                                  </pre>
                                ) : (
                                  <StageHumanView stage={st} />
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                </>
              )}
            </div>
          </div>
        ) : (
          /* DASHBOARD TAB */
          <div className="space-y-6">
            <div className="grid grid-cols-2 sm:grid-cols-6 gap-4">
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <div className="text-xs text-slate-500 font-medium">Total Runs</div>
                <div className="text-2xl font-bold text-slate-900 mt-1">{stats.total}</div>
              </div>
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <div className="text-xs text-emerald-600 font-medium">Auto-Approved</div>
                <div className="text-2xl font-bold text-emerald-700 mt-1">{stats.autoApproved}</div>
              </div>
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <div className="text-xs text-teal-600 font-medium">Analyst Approved</div>
                <div className="text-2xl font-bold text-teal-700 mt-1">{stats.analystApproved}</div>
              </div>
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <div className="text-xs text-amber-600 font-medium">Needs Review</div>
                <div className="text-2xl font-bold text-amber-700 mt-1">{stats.review}</div>
              </div>
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <div className="text-xs text-indigo-600 font-medium">Auto-Approved Rate</div>
                <div className="text-2xl font-bold text-indigo-700 mt-1">{stats.touchlessRate}%</div>
              </div>
              <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
                <div className="text-xs text-rose-600 font-medium">Rejected, Not Paid</div>
                <div className="text-xl font-bold text-rose-700 mt-1">{formatCurrency(stats.blockedValue)}</div>
              </div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
                <h2 className="text-sm font-semibold text-slate-900">Invoice Processing History</h2>
                <div className="flex flex-wrap gap-1.5">
                  <button onClick={exportCsv} className="text-[11px] font-medium px-2.5 py-1 rounded-full border border-indigo-200 text-indigo-700 cursor-pointer">
                    Export CSV
                  </button>
                  {['ALL', 'NEEDS_REVIEW', 'AUTO_APPROVED', 'APPROVED', 'REJECTED'].map((key) => (
                    <button
                      key={key}
                      onClick={() => setStatusFilter(key)}
                      aria-pressed={statusFilter === key}
                      className={`text-[11px] font-medium px-2.5 py-1 rounded-full border cursor-pointer ${
                        statusFilter === key ? 'bg-slate-900 text-white border-slate-900' : 'bg-white text-slate-600 border-slate-200'
                      }`}
                    >
                      {key === 'ALL' ? 'All' : DECISION_STYLES[key].label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500 font-semibold">
                      <th className="px-3 py-2.5">Processed</th>
                      <th className="px-3 py-2.5">Run ID</th>
                      <th className="px-3 py-2.5">File</th>
                      <th className="px-3 py-2.5">Vendor</th>
                      <th className="px-3 py-2.5">Invoice #</th>
                      <th className="px-3 py-2.5">PO #</th>
                      <th className="px-3 py-2.5">Amount</th>
                      <th className="px-3 py-2.5">Decision</th>
                      <th className="px-3 py-2.5">Why</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-xs">
                    {visibleRuns.length === 0 && (
                      <tr>
                        <td colSpan={9} className="px-3 py-6 text-center text-slate-500">No invoices to show yet.</td>
                      </tr>
                    )}
                    {visibleRuns.map((r) => {
                      const st = DECISION_STYLES[r.decision] || DECISION_STYLES.NEEDS_REVIEW;
                      return (
                        <tr
                          key={r.run_id}
                          onClick={() => !isRunning && inspectRun(r)}
                          onKeyDown={(e) => e.key === 'Enter' && !isRunning && inspectRun(r)}
                          tabIndex={0}
                          className="hover:bg-slate-50 cursor-pointer transition"
                        >
                          <td className="px-3 py-3 text-slate-600 whitespace-nowrap">
                            {new Date(r.processed_at).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' })}
                          </td>
                          <td className="px-3 py-3 font-mono whitespace-nowrap text-slate-600">{r.run_id}</td>
                          <td className="px-3 py-3 font-medium text-slate-900">{r.filename}</td>
                          <td className="px-3 py-3 text-slate-700">{r.vendor_name}</td>
                          <td className="px-3 py-3 font-mono whitespace-nowrap text-slate-700">{r.invoice_number}</td>
                          <td className="px-3 py-3 font-mono whitespace-nowrap text-slate-700">{r.po_number}</td>
                          <td className="px-3 py-3 font-mono font-semibold text-slate-900">
                            {formatCurrency(r.total_amount)}
                          </td>
                          <td className="px-4 py-3">
                            <span className={`text-[10px] font-bold whitespace-nowrap px-2 py-0.5 rounded-full border ${st.badge}`}>
                              {st.label}
                            </span>
                          </td>
                          <td className="px-3 py-3 text-slate-600 max-w-[11rem] truncate" title={r.summary}>
                            {r.summary}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-200 flex items-center gap-2">
                <Database className="w-4 h-4 text-indigo-600" />
                <h2 className="text-sm font-semibold text-slate-900">Live Procurement PO Ledger</h2>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-500 font-semibold">
                      <th className="px-4 py-2.5">PO Number</th>
                      <th className="px-4 py-2.5">Vendor</th>
                      <th className="px-4 py-2.5">Description</th>
                      <th className="px-4 py-2.5">PO Total</th>
                      <th className="px-4 py-2.5">Already Invoiced</th>
                      <th className="px-4 py-2.5">Remaining</th>
                      <th className="px-4 py-2.5">Status</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-xs">
                    {procurement.purchase_orders.map((po) => {
                      const rem = Math.max(0, po.total_amount - po.already_invoiced_amount);
                      return (
                        <tr key={po.po_number}>
                          <td className="px-4 py-3 font-mono font-semibold text-slate-900">{po.po_number}</td>
                          <td className="px-4 py-3 text-slate-700">{po.vendor_name}</td>
                          <td className="px-4 py-3 text-slate-600">{po.description}</td>
                          <td className="px-4 py-3 font-mono text-slate-900">{formatCurrency(po.total_amount)}</td>
                          <td className="px-4 py-3 font-mono text-slate-700">
                            {formatCurrency(po.already_invoiced_amount)}
                          </td>
                          <td className="px-4 py-3 font-mono font-semibold text-indigo-700">
                            {formatCurrency(rem)}
                            {po.already_invoiced_amount > po.total_amount && (
                              <span className="block text-[10px] font-medium text-amber-700">
                                over by {formatCurrency(po.already_invoiced_amount - po.total_amount)}
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-3">
                            <span className="text-[10px] font-semibold uppercase px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                              {po.status.replace('_', ' ')}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </main>

      {/* Inline PDF Preview Modal */}
      {previewPdf && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-xl shadow-2xl w-full max-w-4xl h-[85vh] flex flex-col overflow-hidden border border-slate-200">
            <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between bg-slate-50">
              <div>
                <h3 className="text-sm font-semibold text-slate-900">{previewPdf.filename}</h3>
                <p className="text-xs text-slate-500">{previewPdf.description}</p>
              </div>
              <button
                onClick={() => setPreviewPdf(null)}
                className="p-1.5 rounded-lg text-slate-500 hover:text-slate-900 hover:bg-slate-200 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <iframe
              src={`/api/samples/${previewPdf.filename}/pdf`}
              title={previewPdf.filename}
              className="flex-1 w-full bg-slate-100"
            />
          </div>
        </div>
      )}
    </div>
  );
}
