import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  getInvoiceEvents,
  getInvoices,
  saveInvoiceReview,
  uploadInvoice,
} from "./api.js";

const editableFields = [
  { key: "vendorName", label: "Vendor name", type: "text" },
  { key: "invoiceNumber", label: "Invoice number", type: "text" },
  { key: "issueDate", label: "Issue date", type: "date" },
  { key: "dueDate", label: "Due date", type: "date" },
  { key: "currency", label: "Currency", type: "text", placeholder: "USD" },
  { key: "subtotal", label: "Subtotal", type: "number", step: "0.01" },
  { key: "tax", label: "Tax", type: "number", step: "0.01" },
  { key: "total", label: "Total", type: "number", step: "0.01" },
];

function valueFor(fields, key) {
  const value = fields?.[key]?.value;
  return value == null ? "" : String(value);
}

function draftFor(invoice) {
  return Object.fromEntries(
    editableFields.map(({ key }) => [key, valueFor(invoice.fields, key)]),
  );
}

function fieldsForSave(draft) {
  return Object.fromEntries(
    Object.entries(draft).map(([key, value]) => [key, value.trim() || null]),
  );
}

function formatAmount(value, currency) {
  if (value == null || value === "") return "—";
  const number = Number(value);
  if (!Number.isFinite(number)) return `${value} ${currency ?? ""}`.trim();
  if (!currency) {
    return new Intl.NumberFormat(undefined, {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    }).format(number);
  }
  try {
    return new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
    }).format(number);
  } catch {
    return `${currency || ""} ${number.toFixed(2)}`.trim();
  }
}

function formatDate(value) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : new Intl.DateTimeFormat(undefined, {
        month: "short",
        day: "numeric",
        year: "numeric",
      }).format(date);
}

function shortDate(value) {
  if (!value) return "—";
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
  }).format(new Date(value));
}

function statusLabel(status) {
  return (status ?? "uploaded")
    .replaceAll("_", " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function Icon({ name, size = 18 }) {
  const shared = {
    width: size,
    height: size,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round",
    strokeLinejoin: "round",
    "aria-hidden": true,
  };
  const paths = {
    grid: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /></>,
    file: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h8" /></>,
    upload: <><path d="M12 16V4m0 0L7 9m5-5 5 5" /><path d="M20 16.5v3A1.5 1.5 0 0 1 18.5 21h-13A1.5 1.5 0 0 1 4 19.5v-3" /></>,
    search: <><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></>,
    bell: <><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" /><path d="M10 21h4" /></>,
    chevron: <path d="m9 18 6-6-6-6" />,
    clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
    check: <path d="m5 12 4 4L19 6" />,
    plus: <><path d="M12 5v14M5 12h14" /></>,
    arrow: <><path d="M7 17 17 7M7 7h10v10" /></>,
    close: <><path d="m18 6-12 12M6 6l12 12" /></>,
    shield: <><path d="M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z" /><path d="m9 12 2 2 4-4" /></>,
    sparkle: <><path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z" /><path d="m19 14 1 2.5 2.5 1-2.5 1L19 21l-1-2.5-2.5-1 2.5-1L19 14Z" /></>,
  };
  return <svg {...shared}>{paths[name]}</svg>;
}

function App() {
  const [invoices, setInvoices] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [draft, setDraft] = useState({});
  const [events, setEvents] = useState([]);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  const fileInput = useRef(null);

  const selected = invoices.find((invoice) => invoice.id === selectedId) ?? null;

  const refreshInvoices = useCallback(async () => {
    const result = await getInvoices();
    setInvoices(result.invoices);
    return result.invoices;
  }, []);

  useEffect(() => {
    let active = true;
    getInvoices()
      .then((result) => {
        if (active) {
          setInvoices(result.invoices);
          setSelectedId((current) => current ?? result.invoices[0]?.id ?? null);
        }
      })
      .catch((cause) => {
        if (active) setError(cause.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    const interval = setInterval(() => {
      refreshInvoices().catch((cause) => setError(cause.message));
    }, 2500);
    return () => clearInterval(interval);
  }, [refreshInvoices]);

  useEffect(() => {
    if (!selected) {
      setDraft({});
      setEvents([]);
      return;
    }
    setDraft(draftFor(selected));
    let active = true;
    getInvoiceEvents(selected.id)
      .then((result) => {
        if (active) setEvents(result.events);
      })
      .catch(() => {
        if (active) {
          setEvents([]);
          setError("Could not load this invoice's audit history.");
        }
      });
    return () => {
      active = false;
    };
  }, [selected?.id, selected?.revision]);

  const visibleInvoices = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return invoices.filter((invoice) => {
      const vendor = valueFor(invoice.fields, "vendorName");
      const fileName = invoice.document?.filename ?? "";
      const matchesQuery =
        !normalizedQuery ||
        vendor.toLowerCase().includes(normalizedQuery) ||
        fileName.toLowerCase().includes(normalizedQuery) ||
        invoice.id.toLowerCase().includes(normalizedQuery);
      const matchesFilter =
        filter === "all" ||
        (filter === "queued" && invoice.processingJob?.status === "queued") ||
        (filter === "review" && invoice.status === "needs_review") ||
        (filter === "risk" &&
          ["medium", "high"].includes(invoice.riskAssessment?.level));
      return matchesQuery && matchesFilter;
    });
  }, [filter, invoices, query]);

  const stats = useMemo(
    () => ({
      total: invoices.length,
      queued: invoices.filter((item) => item.processingJob?.status === "queued")
        .length,
      review: invoices.filter((item) => item.status === "needs_review").length,
      flagged: invoices.filter((item) =>
        ["medium", "high"].includes(item.riskAssessment?.level),
      ).length,
    }),
    [invoices],
  );
  const isProcessing = ["queued", "processing"].includes(
    selected?.processingJob?.status,
  );
  const extractionFailed = selected?.processingJob?.status === "failed";

  async function handleUpload(file) {
    if (!file) return;
    setError("");
    setUploading(true);
    try {
      const created = await uploadInvoice(file);
      setInvoices((current) => [
        created,
        ...current.filter((invoice) => invoice.id !== created.id),
      ]);
      setSelectedId(created.id);
      try {
        await refreshInvoices();
      } catch (cause) {
        setError(`Invoice uploaded, but the list could not be refreshed: ${cause.message}`);
      }
    } catch (cause) {
      setError(cause.message);
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function handleSave(event) {
    event.preventDefault();
    if (!selected) return;
    setError("");
    setSaving(true);
    try {
      const updated = await saveInvoiceReview(selected, fieldsForSave(draft));
      setInvoices((current) =>
        current.map((invoice) => (invoice.id === updated.id ? updated : invoice)),
      );
    } catch (cause) {
      setError(cause.message);
      if (cause.code === "REVISION_CONFLICT") {
        try {
          const latest = await refreshInvoices();
          const current = latest.find((invoice) => invoice.id === selected.id);
          if (current) setSelectedId(current.id);
        } catch {
          // Keep the original save error visible.
        }
      }
    } finally {
      setSaving(false);
    }
  }

  function onDrop(event) {
    event.preventDefault();
    setDragging(false);
    handleUpload(event.dataTransfer.files[0]);
  }

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a className="brand" href="#" aria-label="InvoiceIQ home">
          <span className="brand-mark"><Icon name="file" size={20} /></span>
          <span>invoice<span className="brand-iq">iq</span></span>
        </a>
        <div className="workspace-label">WORKSPACE</div>
        <button className="workspace-switch" type="button">
          <span className="workspace-avatar">A</span>
          <span className="workspace-copy"><strong>Acme Studio</strong><small>Free plan</small></span>
          <span className="switch-chevron">⌄</span>
        </button>
        <nav className="side-nav" aria-label="Main navigation">
          <span className="nav-section-title">WORKSPACE</span>
          <a className="nav-link" href="#overview"><Icon name="grid" /> Overview</a>
          <a className="nav-link active" href="#invoices"><Icon name="file" /> Invoices <span className="nav-count">{invoices.length}</span></a>
          <span className="nav-section-title nav-section-spaced">MANAGE</span>
          <button className="nav-link nav-link-muted" type="button" title="Available in a later project milestone"><Icon name="shield" /> Approvals <span className="soon-tag">SOON</span></button>
          <button className="nav-link nav-link-muted" type="button" title="Available in a later project milestone"><Icon name="grid" /> Analytics <span className="soon-tag">SOON</span></button>
        </nav>
        <div className="sidebar-bottom">
          <div className="help-card">
            <div className="help-icon"><Icon name="sparkle" size={16} /></div>
            <strong>Smart processing</strong>
            <p>OCR, invoice matching, and explainable risk checks prioritize review.</p>
            <div className="progress-track"><span /></div>
            <small>Review signals are not fraud verdicts</small>
          </div>
          <button className="profile-button" type="button">
            <span className="profile-avatar">JD</span>
            <span className="profile-copy"><strong>Jordan Davis</strong><small>Local reviewer</small></span>
            <span className="profile-menu">···</span>
          </button>
        </div>
      </aside>

      <main className="main-area" id="overview">
        <header className="topbar">
          <div className="breadcrumbs"><span>Workspace</span><Icon name="chevron" size={14} /><strong>Invoices</strong></div>
          <div className="topbar-actions">
            <span className="environment-pill"><span /> LOCAL DEVELOPMENT</span>
            <button className="icon-button" type="button" aria-label="Notifications"><Icon name="bell" /></button>
            <span className="topbar-avatar">JD</span>
          </div>
        </header>

        <div className="page-content">
          <section className="page-heading">
            <div>
              <div className="eyebrow"><span className="eyebrow-dot" /> FINANCE OVERVIEW</div>
              <h1>Good morning, Jordan <span className="wave">✦</span></h1>
              <p>Here’s what’s happening with your invoices today.</p>
            </div>
            <button className="button button-primary" type="button" onClick={() => fileInput.current?.click()} disabled={uploading}>
              <Icon name="plus" size={17} /> {uploading ? "Uploading…" : "Upload invoice"}
            </button>
            <input
              ref={fileInput}
              className="visually-hidden"
              type="file"
              accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
              onChange={(event) => handleUpload(event.target.files?.[0])}
            />
          </section>

          {error && (
            <div className="alert" role="alert">
              <span>{error}</span>
              <button type="button" onClick={() => setError("")} aria-label="Dismiss error"><Icon name="close" size={16} /></button>
            </div>
          )}

          <section className="stats-grid" aria-label="Invoice summary">
            <StatCard label="Total invoices" value={stats.total} foot="In your workspace" icon="file" accent="violet" />
            <StatCard label="Awaiting processing" value={stats.queued} foot="EasyOCR is working through the queue" icon="clock" accent="blue" />
            <StatCard label="Needs review" value={stats.review} foot="Ready for your attention" icon="check" accent="amber" />
            <StatCard label="Risk flags" value={stats.flagged} foot="Invoices needing extra review" icon="shield" accent="amber" />
          </section>

          <section
            className={`upload-strip ${dragging ? "drag-active" : ""}`}
            onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={onDrop}
          >
            <div className="upload-strip-icon"><Icon name="upload" size={20} /></div>
            <div className="upload-strip-copy">
              <strong>{dragging ? "Drop your invoice to upload" : "Drop an invoice here to get started"}</strong>
              <span>PDF, JPG or PNG · up to 15 MB</span>
            </div>
            <button className="button button-secondary" type="button" onClick={() => fileInput.current?.click()} disabled={uploading}>
              Browse files
            </button>
          </section>

          <section className="invoice-section" id="invoices">
            <div className="section-heading">
              <div>
                <h2>Recent invoices <span className="section-total">{invoices.length}</span></h2>
                <p>Review and manage your uploaded documents.</p>
              </div>
              <div className="table-actions">
                <label className="search-box">
                  <Icon name="search" size={17} />
                  <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search invoices" aria-label="Search invoices" />
                  <kbd>⌘ K</kbd>
                </label>
                <label className="filter-select">
                  <span className="visually-hidden">Filter invoices</span>
                  <select value={filter} onChange={(event) => setFilter(event.target.value)}>
                    <option value="all">All invoices</option>
                    <option value="queued">Queued</option>
                    <option value="review">Needs review</option>
                    <option value="risk">Risk flagged</option>
                  </select>
                </label>
              </div>
            </div>

            <div className="invoice-table-wrap">
              <table className="invoice-table">
                <thead>
                  <tr><th>INVOICE</th><th>STATUS</th><th>ISSUE DATE</th><th>DUE DATE</th><th>AMOUNT</th><th aria-label="Open invoice" /></tr>
                </thead>
                <tbody>
                  {loading ? (
                    <tr><td className="table-message" colSpan="6">Loading invoices…</td></tr>
                  ) : visibleInvoices.length === 0 ? (
                    <tr>
                      <td className="table-message" colSpan="6">
                        {invoices.length === 0 ? "No invoices yet. Upload one to get started." : "No invoices match this search."}
                      </td>
                    </tr>
                  ) : visibleInvoices.map((invoice) => (
                    <InvoiceRow key={invoice.id} invoice={invoice} active={selectedId === invoice.id} onSelect={() => setSelectedId(invoice.id)} />
                  ))}
                </tbody>
              </table>
            </div>
            <div className="table-footer"><span>Showing {visibleInvoices.length} of {invoices.length} invoices</span><span>Local workspace</span></div>
          </section>

          {selected && (
            <section className="review-section">
              <div className="review-head">
                <div>
                  <div className="eyebrow">INVOICE REVIEW</div>
                  <h2>{valueFor(selected.fields, "vendorName") || selected.document.filename}</h2>
                  <p>Check the invoice details and save your corrections.</p>
                </div>
                <button className="button button-quiet" type="button" onClick={() => setSelectedId(null)} aria-label="Close review"><Icon name="close" /></button>
              </div>
              <div className="review-notice">
                <Icon name={extractionFailed ? "shield" : "sparkle"} size={16} />
                <span>
                  {isProcessing
                    ? "EasyOCR is processing this invoice. Extracted fields will appear here automatically."
                    : extractionFailed
                      ? "Automatic extraction failed. Check the original document and enter the details manually."
                      : selected.processingJob?.status === "completed"
                        ? "EasyOCR extracted these fields. Review the values and correct anything that looks wrong."
                        : "Review the invoice details and save any corrections."}
                </span>
              </div>
              <RiskAssessmentPanel
                assessment={selected.riskAssessment}
                isProcessing={isProcessing}
                invoices={invoices}
                onSelectInvoice={setSelectedId}
              />
              <div className="review-grid">
                <form className="review-form" onSubmit={handleSave}>
                  <div className="form-grid">
                    {editableFields.map((field) => (
                      <label className="form-field" key={field.key}>
                        <span>{field.label}</span>
                        <input
                          type={field.type}
                          step={field.step}
                          placeholder={field.placeholder}
                          value={draft[field.key] ?? ""}
                          disabled={isProcessing}
                          onChange={(event) => setDraft((current) => ({ ...current, [field.key]: event.target.value }))}
                        />
                        <small className="field-source">
                          {selected.fields?.[field.key]?.source === "manual"
                            ? "Manually entered"
                            : selected.fields?.[field.key]?.source === "pdf_text"
                              ? "Extracted from PDF text"
                              : selected.fields?.[field.key]?.source === "easyocr" &&
                                  selected.fields?.[field.key]?.confidence != null
                              ? `${Math.round(selected.fields[field.key].confidence * 100)}% extraction confidence`
                              : "No extracted value"}
                        </small>
                      </label>
                    ))}
                  </div>
                  <div className="form-actions">
                    <span>Revision {selected.revision} · Changes are audit logged</span>
                    <button className="button button-primary" type="submit" disabled={saving || isProcessing}>
                      {saving ? "Saving…" : isProcessing ? "Extracting…" : "Save changes"}
                    </button>
                  </div>
                </form>
                <aside className="document-card">
                  <div className="document-card-head"><strong>Original document</strong><span className="secure-tag"><Icon name="shield" size={13} /> Stored locally</span></div>
                  <div className="document-preview">
                    <div className="preview-paper">
                      <div className="preview-brand-line" />
                      <div className="preview-line short" />
                      <div className="preview-rule" />
                      <div className="preview-line" /><div className="preview-line medium" /><div className="preview-line short" />
                      <div className="preview-rule" />
                      <div className="preview-total"><span>Total</span><i /></div>
                    </div>
                    <span className="preview-label">Document preview unavailable</span>
                  </div>
                  <div className="document-meta">
                    <span><Icon name="file" size={15} />{selected.document.filename}</span>
                    <span>{formatBytes(selected.document.sizeBytes)}</span>
                  </div>
                  <div className="history-title">Recent activity</div>
                  <div className="activity-list">
                    {events.slice(-3).reverse().map((event) => (
                      <div className="activity-row" key={event.id}>
                        <span className="activity-dot" />
                        <span><strong>{activityLabel(event)}</strong><small>{formatDate(event.occurredAt)} · {event.actorId}</small></span>
                      </div>
                    ))}
                    {events.length === 0 && <span className="activity-empty">No activity yet.</span>}
                  </div>
                </aside>
              </div>
            </section>
          )}

          <footer className="page-footer"><span>InvoiceIQ <b>·</b> Expense operations, in focus.</span><span>Built for clarity <span className="footer-heart">✦</span></span></footer>
        </div>
      </main>
    </div>
  );
}

function StatCard({ label, value, foot, icon, accent }) {
  return (
    <article className="stat-card">
      <div className="stat-top"><span>{label}</span><span className={`stat-icon ${accent}`}><Icon name={icon} size={17} /></span></div>
      <strong className="stat-value">{value}</strong>
      <span className="stat-foot">{foot}</span>
    </article>
  );
}

function InvoiceRow({ invoice, active, onSelect }) {
  const vendor = valueFor(invoice.fields, "vendorName") || invoice.document.filename;
  const invoiceNumber = valueFor(invoice.fields, "invoiceNumber");
  const amount = valueFor(invoice.fields, "total");
  const currency = valueFor(invoice.fields, "currency");
  return (
    <tr className={active ? "selected-row" : ""} onClick={onSelect} tabIndex="0" onKeyDown={(event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        onSelect();
      }
    }}>
      <td><div className="invoice-cell"><span className="file-icon"><Icon name="file" size={17} /></span><span className="invoice-title-cell"><strong>{vendor}</strong><small>{invoiceNumber || truncateId(invoice.id)}</small></span></div></td>
      <td>
        <StatusBadge status={invoice.status} jobStatus={invoice.processingJob?.status} />
        {["medium", "high"].includes(invoice.riskAssessment?.level) && (
          <span className="risk-row-tag">{invoice.riskAssessment.score} risk</span>
        )}
      </td>
      <td>{shortDate(valueFor(invoice.fields, "issueDate"))}</td>
      <td>{shortDate(valueFor(invoice.fields, "dueDate"))}</td>
      <td className="amount-cell">{formatAmount(amount, currency)}</td>
      <td><button className="row-open" type="button" onClick={(event) => { event.stopPropagation(); onSelect(); }} aria-label="Open invoice"><Icon name="arrow" size={16} /></button></td>
    </tr>
  );
}

function RiskAssessmentPanel({ assessment, isProcessing, invoices, onSelectInvoice }) {
  if (!assessment) {
    return (
      <section className="risk-panel risk-pending" aria-label="Risk and similarity checks">
        <div>
          <strong>Risk &amp; similarity checks</strong>
          <p>
            {isProcessing
              ? "Comparing this invoice with your history and checking its totals."
              : "Risk analysis will appear after invoice data is extracted."}
          </p>
        </div>
      </section>
    );
  }

  const actionLabels = {
    investigate: "Investigate before approval",
    review_flags: "Review the flagged signals",
    standard_review: "Standard reviewer check",
    await_extraction: "Waiting for extraction",
  };
  const level = ["low", "medium", "high"].includes(assessment.level)
    ? assessment.level
    : "pending";

  return (
    <section className={`risk-panel risk-${level}`} aria-label="Risk and similarity checks">
      <div className="risk-panel-head">
        <div>
          <strong>Risk &amp; similarity checks</strong>
          <p>{actionLabels[assessment.recommendedAction] ?? "Review the assessment"}</p>
        </div>
        <span className="risk-score">
          {assessment.score}<small>/100</small>
        </span>
      </div>
      {assessment.signals?.length > 0 && (
        <div className="risk-signals">
          {assessment.signals.map((signal) => (
            <article className="risk-signal" key={signal.code}>
              <strong>{signal.title}</strong>
              <p>{signal.detail}</p>
            </article>
          ))}
        </div>
      )}
      {assessment.similarInvoices?.length > 0 && (
        <div className="similar-invoices">
          <strong>Similar invoices to compare</strong>
          {assessment.similarInvoices.map((candidate) => {
            const available = invoices.some((invoice) => invoice.id === candidate.invoiceId);
            return (
              <div className="similar-invoice" key={candidate.invoiceId}>
                <span>
                  <strong>{candidate.vendorName || "Vendor not extracted"}</strong>
                  <small>
                    {candidate.invoiceNumber || candidate.invoiceId}
                    {candidate.issueDate ? ` · ${shortDate(candidate.issueDate)}` : ""}
                    {candidate.total
                      ? ` · ${formatAmount(candidate.total, candidate.currency)}`
                      : ""}
                    {` · ${candidate.similarity}% match`}
                    {candidate.matchedOn?.length
                      ? ` · ${candidate.matchedOn.join(", ")}`
                      : ""}
                  </small>
                </span>
                {available && (
                  <button type="button" onClick={() => onSelectInvoice(candidate.invoiceId)}>
                    Compare
                  </button>
                )}
              </div>
            );
          })}
        </div>
      )}
      {!assessment.signals?.length && !assessment.similarInvoices?.length && (
        <p className="risk-clear">No configured risk signals were detected.</p>
      )}
      <small className="risk-disclaimer">
        {assessment.disclaimer || "Review signals prioritize investigation; they are not a fraud determination."}
      </small>
    </section>
  );
}

function StatusBadge({ status, jobStatus }) {
  if (jobStatus === "queued") {
    return <span className="status-badge queued"><span /> Queued</span>;
  }
  const statusClass = status === "paid" ? "paid" : status === "needs_review" ? "review" : status === "processing_failed" ? "failed" : "neutral";
  return <span className={`status-badge ${statusClass}`}><span /> {statusLabel(status)}</span>;
}

function truncateId(id) {
  return `INV-${id.slice(0, 8).toUpperCase()}`;
}

function formatBytes(bytes) {
  if (!bytes) return "—";
  return bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function activityLabel(event) {
  if (event.action === "invoice_uploaded") return "Invoice uploaded";
  if (event.action === "review_field_updated") return `Updated ${event.fieldName}`;
  if (event.action === "extraction_completed") return "Extraction completed";
  if (event.action === "extraction_failed") return "Extraction failed";
  return event.action.replaceAll("_", " ");
}

export default App;
