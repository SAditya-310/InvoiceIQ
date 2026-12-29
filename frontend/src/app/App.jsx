import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  clearInvoices,
  getCurrentUser,
  getInvoiceEvents,
  getInvoicePipeline,
  getInvoices,
  resolveInvoice,
  saveInvoiceReview,
  signIn,
  signOut,
  signUp,
  uploadInvoice,
} from "../services/api.js";

const invoiceFields = [
  { key: "vendorName", label: "Vendor name", type: "text" },
  { key: "invoiceNumber", label: "Invoice number", type: "text" },
  { key: "issueDate", label: "Issue date", type: "date" },
  { key: "dueDate", label: "Due date", type: "date" },
  { key: "currency", label: "Currency", type: "text", placeholder: "USD" },
  { key: "subtotal", label: "Subtotal", type: "number", step: "0.01" },
  { key: "tax", label: "Tax", type: "number", step: "0.01" },
  { key: "total", label: "Total", type: "number", step: "0.01" },
];

const protectedRoutes = new Set(["dashboard", "upload", "history"]);
const publicRoutes = new Set(["landing", "signin", "signup"]);

function routeFromHash() {
  const route = window.location.hash.replace(/^#\/?/, "");
  return [
    "landing",
    "signin",
    "signup",
    "dashboard",
    "upload",
    "history",
  ].includes(route)
    ? route
    : "landing";
}

function valueFor(fields, key) {
  const value = fields?.[key]?.value;
  return value == null ? "" : String(value);
}

function draftFor(invoice) {
  return Object.fromEntries(
    invoiceFields.map(({ key }) => [key, valueFor(invoice.fields, key)]),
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
    return `${currency} ${number.toFixed(2)}`;
  }
}

function formatDate(value, options = { month: "short", day: "numeric", year: "numeric" }) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "—"
    : new Intl.DateTimeFormat(undefined, options).format(date);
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
    dashboard: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /></>,
    file: <><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h8" /></>,
    upload: <><path d="M12 16V4m0 0L7 9m5-5 5 5" /><path d="M20 16.5v3A1.5 1.5 0 0 1 18.5 21h-13A1.5 1.5 0 0 1 4 19.5v-3" /></>,
    search: <><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></>,
    chevron: <path d="m9 18 6-6-6-6" />,
    clock: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
    check: <path d="m5 12 4 4L19 6" />,
    plus: <><path d="M12 5v14M5 12h14" /></>,
    arrow: <><path d="M7 17 17 7M7 7h10v10" /></>,
    close: <><path d="m18 6-12 12M6 6l12 12" /></>,
    shield: <><path d="M12 22s8-4 8-11V5l-8-3-8 3v6c0 7 8 11 8 11Z" /><path d="m9 12 2 2 4-4" /></>,
    sparkle: <><path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z" /><path d="m19 14 1 2.5 2.5 1-2.5 1L19 21l-1-2.5-2.5-1 2.5-1L19 14Z" /></>,
    copy: <><rect x="8" y="8" width="13" height="13" rx="2" /><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3" /></>,
    alert: <><path d="M10.3 3.9 2.5 17.4A2 2 0 0 0 4.2 20h15.6a2 2 0 0 0 1.7-2.6L13.7 3.9a2 2 0 0 0-3.4 0Z" /><path d="M12 9v4m0 3h.01" /></>,
    logout: <><path d="M10 17l5-5-5-5M15 12H3" /><path d="M12 3h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6" /></>,
  };
  return <svg {...shared}>{paths[name]}</svg>;
}

function App() {
  const [route, setRoute] = useState(routeFromHash);
  const [user, setUser] = useState(null);
  const [authLoading, setAuthLoading] = useState(true);
  const [authError, setAuthError] = useState("");
  const [appError, setAppError] = useState("");
  const [invoices, setInvoices] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [draft, setDraft] = useState({});
  const [events, setEvents] = useState([]);
  const [pipelineStages, setPipelineStages] = useState([]);
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [loadingInvoices, setLoadingInvoices] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [resolvingInvoiceId, setResolvingInvoiceId] = useState(null);
  const [clearingInvoices, setClearingInvoices] = useState(false);
  const [historyNotice, setHistoryNotice] = useState(null);
  const [locatedInvoiceId, setLocatedInvoiceId] = useState(null);
  const [duplicateUpload, setDuplicateUpload] = useState(null);
  const [dragging, setDragging] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const fileInput = useRef(null);

  const selected =
    invoices.find((invoice) => invoice.id === selectedId) ??
    (duplicateUpload?.invoice?.id === selectedId
      ? duplicateUpload.invoice
      : null);

  const navigateTo = useCallback((destination) => {
    setRoute(destination);
    window.location.hash = `/${destination}`;
  }, []);

  const refreshInvoices = useCallback(async () => {
    const result = await getInvoices();
    setInvoices(result.invoices);
    return result.invoices;
  }, []);

  const reportAppError = useCallback((cause) => {
    if (cause.status === 401) {
      setAppError("");
      setUser(null);
      navigateTo("signin");
      return;
    }
    setAppError(cause.message);
  }, [navigateTo]);

  useEffect(() => {
    const updateRoute = () => setRoute(routeFromHash());
    window.addEventListener("hashchange", updateRoute);
    return () => window.removeEventListener("hashchange", updateRoute);
  }, []);

  useEffect(() => {
    let active = true;
    getCurrentUser()
      .then((currentUser) => {
        if (active) setUser(currentUser);
      })
      .catch((cause) => {
        if (active && cause.status !== 401) setAuthError(cause.message);
      })
      .finally(() => {
        if (active) setAuthLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (authLoading) return;
    if (user && publicRoutes.has(route)) navigateTo("dashboard");
    if (!user && protectedRoutes.has(route)) navigateTo("signin");
  }, [authLoading, navigateTo, route, user]);

  useEffect(() => {
    setAuthError("");
  }, [route]);

  useEffect(() => {
    if (!locatedInvoiceId) return undefined;
    const timeout = window.setTimeout(() => setLocatedInvoiceId(null), 4500);
    return () => window.clearTimeout(timeout);
  }, [locatedInvoiceId]);

  useEffect(() => {
    if (!user) {
      setInvoices([]);
      setSelectedId(null);
      setLoadingInvoices(false);
      return undefined;
    }

    let active = true;
    const loadInvoices = () => {
      getInvoices()
        .then((result) => {
          if (!active) return;
          setInvoices(result.invoices);
          setSelectedId((current) =>
            current &&
            (result.invoices.some((item) => item.id === current) ||
              duplicateUpload?.invoice?.id === current)
              ? current
              : result.invoices[0]?.id ?? null,
          );
          setAppError("");
        })
        .catch((cause) => {
          if (active) reportAppError(cause);
        })
        .finally(() => {
          if (active) setLoadingInvoices(false);
        });
    };

    setLoadingInvoices(true);
    loadInvoices();
    const interval = setInterval(loadInvoices, 4000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, [duplicateUpload?.invoice?.id, reportAppError, user?.id]);

  useEffect(() => {
    if (!selected) {
      setDraft({});
      setEvents([]);
      return undefined;
    }
    setDraft(draftFor(selected));
    let active = true;
    getInvoiceEvents(selected.id)
      .then((result) => {
        if (active) setEvents(result.events);
      })
      .catch((cause) => {
        if (active) reportAppError(cause);
      });
    return () => {
      active = false;
    };
  }, [reportAppError, selected?.id, selected?.revision]);

  useEffect(() => {
    if (!selected) {
      setPipelineStages([]);
      return undefined;
    }

    let active = true;
    let timeout;
    setPipelineStages([]);
    const loadPipeline = async () => {
      try {
        const result = await getInvoicePipeline(selected.id);
        if (!active) return;
        setPipelineStages(result.stages);
        const processing = ["queued", "processing"].includes(
          selected.processingJob?.status,
        );
        if (
          processing ||
          result.stages.some((stage) => stage.status === "running")
        ) {
          timeout = window.setTimeout(loadPipeline, 1000);
        }
      } catch (cause) {
        if (active) reportAppError(cause);
      }
    };
    loadPipeline();
    return () => {
      active = false;
      window.clearTimeout(timeout);
    };
  }, [reportAppError, selected?.id, selected?.processingJob?.status]);

  const visibleInvoices = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    const duplicateInvoice = duplicateUpload?.invoice;
    const knownDuplicateInvoice =
      duplicateInvoice &&
      (invoices.find((invoice) => invoice.id === duplicateInvoice.id) ??
        duplicateInvoice);
    const invoiceHistory = knownDuplicateInvoice
      ? [
          knownDuplicateInvoice,
          ...invoices.filter((invoice) => invoice.id !== knownDuplicateInvoice.id),
        ]
      : invoices;
    return invoiceHistory.filter((invoice) => {
      const vendor = valueFor(invoice.fields, "vendorName");
      const fileName = invoice.document?.filename ?? "";
      const matchesQuery =
        !normalizedQuery ||
        vendor.toLowerCase().includes(normalizedQuery) ||
        fileName.toLowerCase().includes(normalizedQuery) ||
        invoice.id.toLowerCase().includes(normalizedQuery);
      const matchesFilter =
        filter === "all" ||
        (filter === "processing" &&
          ["queued", "processing"].includes(invoice.processingJob?.status)) ||
        (filter === "review" &&
          invoice.status === "needs_review" &&
          invoice.reviewStatus !== "resolved") ||
        (filter === "risk" &&
          ["medium", "high"].includes(invoice.riskAssessment?.level));
      return matchesQuery && matchesFilter;
    });
  }, [duplicateUpload, filter, invoices, query]);

  useEffect(() => {
    if (route !== "history" || !locatedInvoiceId || loadingInvoices) return;
    const frame = window.requestAnimationFrame(() => {
      document
        .getElementById(`invoice-row-${locatedInvoiceId}`)
        ?.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [loadingInvoices, locatedInvoiceId, route, visibleInvoices]);

  const stats = useMemo(
    () => ({
      total: invoices.length,
      processing: invoices.filter((item) =>
        ["queued", "processing"].includes(item.processingJob?.status),
      ).length,
      review: invoices.filter(
        (item) =>
          item.status === "needs_review" && item.reviewStatus !== "resolved",
      ).length,
      duplicates: invoices.filter((item) =>
        item.reviewStatus !== "resolved" &&
          item.riskAssessment?.signals?.some(
            (signal) => signal.code === "possible_duplicate",
          ),
      ).length,
      calculationIssues: invoices.filter((item) =>
        item.reviewStatus !== "resolved" &&
          item.riskAssessment?.signals?.some(
            (signal) => signal.code === "total_mismatch",
          ),
      ).length,
    }),
    [invoices],
  );

  async function handleAuthSubmit(mode, details) {
    setAuthError("");
    try {
      const result =
        mode === "signup" ? await signUp(details) : await signIn(details);
      setUser(result.user);
      setInvoices([]);
      setSelectedId(null);
      navigateTo("dashboard");
    } catch (cause) {
      setAuthError(cause.message);
    }
  }

  async function handleSignOut() {
    setAppError("");
    setSigningOut(true);
    try {
      await signOut();
      setUser(null);
      setInvoices([]);
      setSelectedId(null);
      navigateTo("landing");
    } catch (cause) {
      reportAppError(cause);
    } finally {
      setSigningOut(false);
    }
  }

  async function handleUpload(file) {
    if (!file) return;
    setAppError("");
    setDuplicateUpload(null);
    setUploading(true);
    try {
      const created = await uploadInvoice(file);
      setInvoices((current) => [
        created,
        ...current.filter((invoice) => invoice.id !== created.id),
      ]);
      setSelectedId(created.id);
      navigateTo("upload");
      refreshInvoices().catch((cause) => {
        if (cause.status === 401) reportAppError(cause);
        else setAppError(`Uploaded successfully, but refresh failed: ${cause.message}`);
      });
    } catch (cause) {
      if (cause.code === "DUPLICATE_UPLOAD") {
        setDuplicateUpload({
          message: cause.message,
          invoice: cause.details?.invoice ?? null,
        });
      } else {
        reportAppError(cause);
      }
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function handleSave(event) {
    event.preventDefault();
    if (!selected) return;
    setAppError("");
    setSaving(true);
    try {
      const updated = await saveInvoiceReview(selected, fieldsForSave(draft));
      setInvoices((current) =>
        current.map((invoice) => (invoice.id === updated.id ? updated : invoice)),
      );
      setDuplicateUpload((current) =>
        current?.invoice?.id === updated.id
          ? { ...current, invoice: updated }
          : current,
      );
    } catch (cause) {
      reportAppError(cause);
      if (cause.code === "REVISION_CONFLICT") {
        try {
          const latest = await refreshInvoices();
          const current = latest.find((invoice) => invoice.id === selected.id);
          if (current) setSelectedId(current.id);
        } catch (refreshError) {
          if (refreshError.status === 401) reportAppError(refreshError);
          else setAppError(`${cause.message} The latest invoice could not be reloaded: ${refreshError.message}`);
        }
      }
    } finally {
      setSaving(false);
    }
  }

  async function handleResolveInvoice(invoice) {
    setAppError("");
    setResolvingInvoiceId(invoice.id);
    try {
      const updated = await resolveInvoice(invoice);
      setInvoices((current) =>
        current.map((item) => (item.id === updated.id ? updated : item)),
      );
      setDuplicateUpload((current) =>
        current?.invoice?.id === updated.id
          ? { ...current, invoice: updated }
          : current,
      );
    } catch (cause) {
      reportAppError(cause);
      if (cause.code === "REVISION_CONFLICT") {
        try {
          await refreshInvoices();
        } catch (refreshError) {
          if (refreshError.status === 401) reportAppError(refreshError);
          else setAppError(`${cause.message} The latest invoices could not be reloaded: ${refreshError.message}`);
        }
      }
    } finally {
      setResolvingInvoiceId(null);
    }
  }

  async function handleClearAllInvoices() {
    setAppError("");
    setHistoryNotice(null);
    setClearingInvoices(true);
    try {
      const result = await clearInvoices();
      setInvoices([]);
      setSelectedId(null);
      setDraft({});
      setEvents([]);
      setPipelineStages([]);
      setDuplicateUpload(null);
      setLocatedInvoiceId(null);
      setQuery("");
      setFilter("all");
      setHistoryNotice({
        warning: result.storageCleanupFailures > 0,
        message: result.storageCleanupFailures > 0
          ? `Cleared ${result.deletedCount} invoices, but ${result.storageCleanupFailures} uploaded file(s) could not be removed. Check the backend logs.`
          : `Cleared ${result.deletedCount} invoices from your workspace.`,
      });
    } catch (cause) {
      reportAppError(cause);
    } finally {
      setClearingInvoices(false);
    }
  }

  function openInvoice(invoice) {
    setSelectedId(typeof invoice === "string" ? invoice : invoice.id);
    navigateTo("upload");
  }

  function locateInvoice(invoiceId) {
    setQuery("");
    setFilter("all");
    setLocatedInvoiceId(invoiceId);
    navigateTo("history");
  }

  if (authLoading) {
    return <div className="session-loading">Opening your InvoiceIQ workspace…</div>;
  }

  if (!user) {
    return (
      <PublicSite
        route={route}
        error={authError}
        onSubmit={handleAuthSubmit}
      />
    );
  }

  const activePage = protectedRoutes.has(route) ? route : "dashboard";

  return (
    <WorkspaceShell
      user={user}
      activePage={activePage}
      invoiceCount={invoices.length}
      onSignOut={handleSignOut}
      signingOut={signingOut}
    >
      {appError && (
        <div className="alert" role="alert">
          <span>{appError}</span>
          <button
            type="button"
            onClick={() => setAppError("")}
            aria-label="Dismiss error"
          >
            <Icon name="close" size={16} />
          </button>
        </div>
      )}
      {activePage === "dashboard" && (
        <DashboardPage
          user={user}
          invoices={invoices}
          stats={stats}
          loading={loadingInvoices}
          onUpload={() => navigateTo("upload")}
          onOpenInvoice={openInvoice}
          onResolveInvoice={handleResolveInvoice}
          resolvingInvoiceId={resolvingInvoiceId}
        />
      )}
      {activePage === "upload" && (
        <UploadPage
          selected={selected}
          pipelineStages={pipelineStages}
          draft={draft}
          events={events}
          uploading={uploading}
          saving={saving}
          dragging={dragging}
          fileInput={fileInput}
          user={user}
          onUpload={handleUpload}
          onSave={handleSave}
          onDraftChange={setDraft}
          onDraggingChange={setDragging}
          onLocateInvoice={locateInvoice}
          duplicateUpload={duplicateUpload}
          onDismissDuplicate={() => setDuplicateUpload(null)}
        />
      )}
      {activePage === "history" && (
        <HistoryPage
          invoices={visibleInvoices}
          total={invoices.length}
          loading={loadingInvoices}
          query={query}
          filter={filter}
          onQueryChange={setQuery}
          onFilterChange={setFilter}
          onOpenInvoice={openInvoice}
          locatedInvoiceId={locatedInvoiceId}
          onResolveInvoice={handleResolveInvoice}
          resolvingInvoiceId={resolvingInvoiceId}
          onClearAllInvoices={handleClearAllInvoices}
          clearingInvoices={clearingInvoices}
          historyNotice={historyNotice}
        />
      )}
    </WorkspaceShell>
  );
}

function Brand({ light = false }) {
  return (
    <a className={`brand ${light ? "brand-light" : ""}`} href="#/landing">
      <span className="brand-mark"><Icon name="file" size={18} /></span>
      <span>Invoice<span className="brand-iq">IQ</span></span>
    </a>
  );
}

function PublicSite({ route, error, onSubmit }) {
  const isAuthPage = route === "signin" || route === "signup";
  return (
    <div className="public-site">
      <header className="public-nav">
        <Brand />
        <nav aria-label="Public navigation">
          <a href="#how-it-works">How it works</a>
          <a className="public-signin" href="#/signin">Sign in</a>
          <a className="button button-primary" href="#/signup">Create workspace</a>
        </nav>
      </header>

      {isAuthPage ? (
        <main className="auth-layout">
          <section className="auth-aside">
            <span className="public-kicker"><span /> INVOICE REVIEW, MADE CLEAR</span>
            <h1>{route === "signup" ? "A smarter workspace for every invoice." : "Good to see you again."}</h1>
            <p>
              Keep your documents, extracted details, and review findings together
              in one private organization workspace.
            </p>
            <div className="auth-benefits">
              <div><Icon name="check" size={17} /><span>Extract invoice details automatically</span></div>
              <div><Icon name="check" size={17} /><span>Spot duplicate and calculation signals</span></div>
              <div><Icon name="check" size={17} /><span>Find prior invoices in your history</span></div>
            </div>
          </section>
          <AuthCard route={route} error={error} onSubmit={onSubmit} />
        </main>
      ) : (
        <main className="landing-main">
          <section className="landing-hero">
            <div className="landing-copy">
              <span className="public-kicker"><span /> FINANCE WORKFLOWS, IN FOCUS</span>
              <h1>Know what’s in every invoice before you approve it.</h1>
              <p>
                Upload a document, review extracted details and risk signals,
                then find the full history whenever you need it.
              </p>
              <div className="landing-actions">
                <a className="button button-primary" href="#/signup">
                  Create your workspace <Icon name="arrow" size={16} />
                </a>
                <a className="button button-secondary" href="#/signin">Sign in</a>
              </div>
              <div className="landing-note">
                <Icon name="shield" size={16} />
                <span>Organization-scoped accounts. Your invoices stay in your workspace.</span>
              </div>
            </div>
            <div className="landing-visual" aria-label="Example invoice review screen">
              <div className="visual-topline"><span>INVOICE REVIEW</span><span className="visual-status">REVIEW READY</span></div>
              <div className="visual-invoice-title"><span className="visual-file"><Icon name="file" size={20} /></span><span><strong>Supplier invoice</strong><small>Invoice # INV-2048 · PDF</small></span></div>
              <div className="visual-total"><span>Total extracted</span><strong>$1,240.00</strong></div>
              <div className="visual-meter"><span /></div>
              <div className="visual-check"><span className="visual-check-icon"><Icon name="check" size={15} /></span><span><strong>Fields ready to review</strong><small>Vendor, dates, subtotal, tax and total</small></span></div>
              <div className="visual-check visual-check-warning"><span className="visual-warning-icon"><Icon name="alert" size={15} /></span><span><strong>Review signals included</strong><small>Duplicate comparison and total checks</small></span></div>
              <div className="visual-foot"><span>EXAMPLE PREVIEW</span><span>Human review stays in control</span></div>
            </div>
          </section>
          <section className="feature-row" id="how-it-works">
            <article><span className="feature-number">01</span><Icon name="upload" size={20} /><h2>Upload</h2><p>Send a PDF, JPG, or PNG invoice to your workspace.</p></article>
            <article><span className="feature-number">02</span><Icon name="sparkle" size={20} /><h2>Review</h2><p>Check extracted fields, possible duplicates, and totals.</p></article>
            <article><span className="feature-number">03</span><Icon name="clock" size={20} /><h2>Return anytime</h2><p>Search your invoice history and reopen prior results.</p></article>
          </section>
          <footer className="public-footer"><Brand /><span>Review signals help prioritize attention; they are not fraud verdicts.</span></footer>
        </main>
      )}
    </div>
  );
}

function AuthCard({ route, error, onSubmit }) {
  const signingUp = route === "signup";
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event) {
    event.preventDefault();
    setSubmitting(true);
    try {
      const formData = new FormData(event.currentTarget);
      const details = Object.fromEntries(formData.entries());
      await onSubmit(signingUp ? "signup" : "signin", details);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section className="auth-card">
      <div className="auth-card-heading">
        <span className="auth-card-icon"><Icon name={signingUp ? "plus" : "file"} /></span>
        <div>
          <span className="eyebrow">{signingUp ? "GET STARTED" : "WELCOME BACK"}</span>
          <h2>{signingUp ? "Create your workspace" : "Sign in to InvoiceIQ"}</h2>
        </div>
      </div>
      {error && <div className="auth-error" role="alert">{error}</div>}
      <form className="auth-form" onSubmit={handleSubmit}>
        {signingUp && (
          <>
            <label className="auth-field">
              <span>Your name</span>
              <input name="name" autoComplete="name" minLength="2" maxLength="100" required />
            </label>
            <label className="auth-field">
              <span>Organization name</span>
              <input name="organizationName" autoComplete="organization" minLength="2" maxLength="100" required />
            </label>
          </>
        )}
        <label className="auth-field">
          <span>Work email</span>
          <input name="email" type="email" autoComplete="email" maxLength="254" required />
        </label>
        <label className="auth-field">
          <span>Password</span>
          <input
            name="password"
            type="password"
            autoComplete={signingUp ? "new-password" : "current-password"}
            minLength={signingUp ? "8" : "1"}
            maxLength="128"
            required
          />
          {signingUp && <small>Use at least 8 characters.</small>}
        </label>
        <button className="button button-primary auth-submit" type="submit" disabled={submitting}>
          {submitting ? "Please wait…" : signingUp ? "Create organization account" : "Sign in"}
          {!submitting && <Icon name="arrow" size={16} />}
        </button>
      </form>
      <p className="auth-switch">
        {signingUp ? "Already have an account?" : "New to InvoiceIQ?"}{" "}
        <a href={signingUp ? "#/signin" : "#/signup"}>
          {signingUp ? "Sign in" : "Create a workspace"}
        </a>
      </p>
      <small className="auth-disclaimer">Your account starts a private organization workspace.</small>
    </section>
  );
}

function WorkspaceShell({ user, activePage, invoiceCount, onSignOut, signingOut, children }) {
  const organizationName = user.organization?.name ?? "Organization";
  return (
    <div className="workspace-shell">
      <aside className="sidebar">
        <Brand light />
        <div className="workspace-label">ORGANIZATION</div>
        <div className="workspace-switch">
          <span className="workspace-avatar">{organizationName.slice(0, 1).toUpperCase()}</span>
          <span className="workspace-copy"><strong>{organizationName}</strong><small>Invoice workspace</small></span>
        </div>
        <nav className="side-nav" aria-label="Workspace navigation">
          <span className="nav-section-title">WORKSPACE</span>
          <a className={`nav-link ${activePage === "dashboard" ? "active" : ""}`} href="#/dashboard">
            <Icon name="dashboard" /> Overview
          </a>
          <a className={`nav-link ${activePage === "upload" ? "active" : ""}`} href="#/upload">
            <Icon name="upload" /> Upload &amp; results
          </a>
          <a className={`nav-link ${activePage === "history" ? "active" : ""}`} href="#/history">
            <Icon name="file" /> Invoice history <span className="nav-count">{invoiceCount}</span>
          </a>
        </nav>
        <div className="sidebar-bottom">
          <div className="help-card">
            <div className="help-icon"><Icon name="shield" size={16} /></div>
            <strong>Review with context</strong>
            <p>Compare invoice details and review signals before approving.</p>
            <small>Signals are not fraud verdicts.</small>
          </div>
          <div className="profile-card">
            <span className="profile-avatar">{user.name.slice(0, 1).toUpperCase()}</span>
            <span className="profile-copy"><strong>{user.name}</strong><small>{user.email}</small></span>
            <button className="signout-button" type="button" onClick={onSignOut} disabled={signingOut} aria-label="Sign out">
              <Icon name="logout" size={17} />
            </button>
          </div>
        </div>
      </aside>
      <main className="main-area">
        <header className="topbar">
          <div className="breadcrumbs"><span>{organizationName}</span><Icon name="chevron" size={14} /><strong>{pageTitle(activePage)}</strong></div>
          <div className="topbar-user"><span className="online-dot" />{user.name}</div>
        </header>
        <div className="page-content">{children}</div>
      </main>
    </div>
  );
}

function pageTitle(page) {
  if (page === "upload") return "Upload & results";
  if (page === "history") return "Invoice history";
  return "Overview";
}

function PageHeading({ eyebrow, title, subtitle, action }) {
  return (
    <section className="page-heading">
      <div>
        <div className="eyebrow"><span className="eyebrow-dot" />{eyebrow}</div>
        <h1>{title}</h1>
        <p>{subtitle}</p>
      </div>
      {action}
    </section>
  );
}

function DashboardPage({
  user,
  invoices,
  stats,
  loading,
  onUpload,
  onOpenInvoice,
  onResolveInvoice,
  resolvingInvoiceId,
}) {
  const latestInvoices = invoices.slice(0, 5);
  return (
    <>
      <PageHeading
        eyebrow={`WELCOME, ${user.name.toUpperCase()}`}
        title="Your invoice workspace"
        subtitle="A clear view of what’s been uploaded and what needs your attention."
        action={<button className="button button-primary" type="button" onClick={onUpload}><Icon name="plus" size={17} /> Upload invoice</button>}
      />
      <section className="stats-grid" aria-label="Invoice summary">
        <StatCard label="Invoices uploaded" value={stats.total} foot="In your organization" icon="file" accent="violet" />
        <StatCard label="Processing" value={stats.processing} foot="Waiting for extraction" icon="clock" accent="blue" />
        <StatCard label="Needs review" value={stats.review} foot="Ready for your attention" icon="check" accent="amber" />
        <StatCard label="Possible duplicates" value={stats.duplicates} foot="Compare before approving" icon="copy" accent="amber" />
        <StatCard label="Calculation issues" value={stats.calculationIssues} foot="Totals that do not reconcile" icon="alert" accent="rose" />
      </section>
      <section className="dashboard-shortcuts">
        <button type="button" className="shortcut-card shortcut-upload" onClick={onUpload}>
          <span className="shortcut-icon"><Icon name="upload" size={20} /></span>
          <span><strong>Upload &amp; analyze</strong><small>Extract details and check for review signals.</small></span>
          <Icon name="arrow" size={17} />
        </button>
        <a href="#/history" className="shortcut-card">
          <span className="shortcut-icon shortcut-history"><Icon name="clock" size={20} /></span>
          <span><strong>Open invoice history</strong><small>Find an earlier upload and reopen its results.</small></span>
          <Icon name="arrow" size={17} />
        </a>
      </section>
      <section className="invoice-section">
        <div className="section-heading">
          <div><h2>Recent uploads <span className="section-total">{invoices.length}</span></h2><p>Your latest invoice activity.</p></div>
          <a className="text-link" href="#/history">View all invoices <Icon name="arrow" size={15} /></a>
        </div>
        <InvoiceTable
          invoices={latestInvoices}
          loading={loading}
          total={invoices.length}
          onOpenInvoice={onOpenInvoice}
          onResolveInvoice={onResolveInvoice}
          resolvingInvoiceId={resolvingInvoiceId}
          compact
        />
      </section>
    </>
  );
}

function UploadPage({
  selected,
  pipelineStages,
  draft,
  events,
  uploading,
  saving,
  dragging,
  fileInput,
  user,
  onUpload,
  onSave,
  onDraftChange,
  onDraggingChange,
  onLocateInvoice,
  duplicateUpload,
  onDismissDuplicate,
}) {
  function onDrop(event) {
    event.preventDefault();
    onDraggingChange(false);
    onUpload(event.dataTransfer.files[0]);
  }

  return (
    <>
      <PageHeading
        eyebrow="UPLOAD & RESULTS"
        title="Upload and review an invoice"
        subtitle="Your document, extracted details, duplicate matches, and calculation checks come together here."
      />
      {duplicateUpload && (
        <DuplicateUploadNotice
          duplicateUpload={duplicateUpload}
          onLocateInvoice={onLocateInvoice}
          onDismiss={onDismissDuplicate}
        />
      )}
      <section
        className={`upload-workbench ${dragging ? "drag-active" : ""}`}
        onDragOver={(event) => { event.preventDefault(); onDraggingChange(true); }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) onDraggingChange(false);
        }}
        onDrop={onDrop}
      >
        <div className="workbench-icon"><Icon name="upload" size={23} /></div>
        <div className="workbench-copy">
          <strong>{dragging ? "Drop your invoice to upload" : "Start with an invoice document"}</strong>
          <span>PDF, JPG, or PNG · up to 15 MB</span>
        </div>
        <button className="button button-primary" type="button" onClick={() => fileInput.current?.click()} disabled={uploading}>
          {uploading ? "Uploading…" : "Choose a file"}
        </button>
        <input
          ref={fileInput}
          className="visually-hidden"
          type="file"
          accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png"
          onChange={(event) => onUpload(event.target.files?.[0])}
        />
      </section>
      {selected && <PipelineTimingPanel stages={pipelineStages} />}
      {selected ? (
        <InvoiceReview
          invoice={selected}
          draft={draft}
          events={events}
          saving={saving}
          user={user}
          onSave={onSave}
          onDraftChange={onDraftChange}
          onLocateInvoice={onLocateInvoice}
        />
      ) : (
        <section className="results-empty">
          <div className="results-empty-icon"><Icon name="sparkle" size={25} /></div>
          <h2>Your invoice results will appear here</h2>
          <p>Upload a document to see extracted fields, review signals, and an activity trail.</p>
        </section>
      )}
    </>
  );
}

function PipelineTimingPanel({ stages }) {
  return (
    <section className="pipeline-timing" aria-label="Invoice processing timings">
      <div className="pipeline-timing-heading">
        <div>
          <h2>Pipeline timings</h2>
          <p>Live elapsed time for each upload and processing step.</p>
        </div>
        <Icon name="clock" size={18} />
      </div>
      {stages.length ? (
        <ol className="pipeline-stage-list">
          {stages.map((stage) => {
            const elapsedMs = stage.status === "running" && stage.startedAt
              ? Math.max(0, Date.now() - new Date(stage.startedAt).getTime())
              : stage.durationMs;
            const statusText = {
              completed: "Done",
              failed: "Failed",
              pending: "Waiting",
              running: "In progress",
              skipped: "Skipped",
            }[stage.status] ?? stage.status;
            return (
              <li className="pipeline-stage" key={stage.key}>
                <span className={`pipeline-stage-indicator ${stage.status}`} />
                <span className="pipeline-stage-name">{stage.name}</span>
                <span className={`pipeline-stage-status ${stage.status}`}>
                  {statusText}
                </span>
                <span className="pipeline-stage-duration">
                  {elapsedMs == null ? "—" : formatElapsedDuration(elapsedMs)}
                </span>
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="pipeline-timing-loading">Loading pipeline timings…</p>
      )}
    </section>
  );
}

function formatElapsedDuration(milliseconds) {
  if (milliseconds < 1000) return `${Math.round(milliseconds)} ms`;
  return `${(milliseconds / 1000).toFixed(1)} s`;
}

function DuplicateUploadNotice({ duplicateUpload, onLocateInvoice, onDismiss }) {
  const invoice = duplicateUpload.invoice;
  const vendorName = invoice && valueFor(invoice.fields, "vendorName");
  const invoiceNumber = invoice && valueFor(invoice.fields, "invoiceNumber");
  const total = invoice && valueFor(invoice.fields, "total");
  const currency = invoice && valueFor(invoice.fields, "currency");

  return (
    <section className="duplicate-upload-notice" role="alert">
      <div className="duplicate-upload-copy">
        <strong>{duplicateUpload.message}</strong>
        {invoice ? (
          <>
            <span>Previous file: {invoice.document.filename}</span>
            <span>
              {vendorName || "Vendor details pending"}
              {invoiceNumber ? ` · ${invoiceNumber}` : ""}
              {invoice.createdAt ? ` · ${formatDate(invoice.createdAt)}` : ""}
              {total ? ` · ${formatAmount(total, currency)}` : ""}
            </span>
          </>
        ) : (
          <span>The previous upload was found, but its details could not be loaded.</span>
        )}
      </div>
      <div className="duplicate-upload-actions">
        {invoice && (
          <button
            className="button button-secondary"
            type="button"
            onClick={() => onLocateInvoice(invoice.id)}
          >
            Locate in history
          </button>
        )}
        <button
          className="duplicate-upload-dismiss"
          type="button"
          onClick={onDismiss}
          aria-label="Dismiss duplicate upload notice"
        >
          <Icon name="close" size={16} />
        </button>
      </div>
    </section>
  );
}

function HistoryPage({
  invoices,
  total,
  loading,
  query,
  filter,
  onQueryChange,
  onFilterChange,
  onOpenInvoice,
  locatedInvoiceId,
  onResolveInvoice,
  resolvingInvoiceId,
  onClearAllInvoices,
  clearingInvoices,
  historyNotice,
}) {
  const [confirmClearOpen, setConfirmClearOpen] = useState(false);

  return (
    <>
      <PageHeading
        eyebrow="INVOICE HISTORY"
        title="All previous uploads"
        subtitle="Search your organization’s invoices and reopen any result for review."
      />
      <section className="invoice-section history-section">
        <div className="section-heading history-heading">
          <div><h2>Uploaded invoices <span className="section-total">{total}</span></h2><p>Select an invoice to open its extracted details and checks.</p></div>
          <div className="table-actions">
            <label className="search-box">
              <Icon name="search" size={17} />
              <input value={query} onChange={(event) => onQueryChange(event.target.value)} placeholder="Search vendor or filename" aria-label="Search invoices" />
            </label>
            <label className="filter-select">
              <span className="visually-hidden">Filter invoices</span>
              <select value={filter} onChange={(event) => onFilterChange(event.target.value)}>
                <option value="all">All invoices</option>
                <option value="processing">Processing</option>
                <option value="review">Needs review</option>
                <option value="risk">Risk flagged</option>
              </select>
            </label>
            <button
              className="button button-danger-outline"
              type="button"
              disabled={total === 0 || clearingInvoices}
              onClick={() => setConfirmClearOpen(true)}
            >
              Clear all invoices
            </button>
          </div>
        </div>
        {historyNotice && (
          <div
            className={`history-notice ${historyNotice.warning ? "warning" : ""}`}
            role={historyNotice.warning ? "alert" : "status"}
          >
            {historyNotice.message}
          </div>
        )}
        <InvoiceTable
          invoices={invoices}
          loading={loading}
          total={total}
          onOpenInvoice={onOpenInvoice}
          locatedInvoiceId={locatedInvoiceId}
          onResolveInvoice={onResolveInvoice}
          resolvingInvoiceId={resolvingInvoiceId}
        />
      </section>
      {confirmClearOpen && (
        <div className="confirm-backdrop">
          <section
            className="clear-invoices-dialog"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="clear-invoices-title"
            aria-describedby="clear-invoices-description"
          >
            <span className="clear-invoices-icon"><Icon name="alert" size={20} /></span>
            <h2 id="clear-invoices-title">Clear all invoices?</h2>
            <p id="clear-invoices-description">
              This permanently deletes all invoices and their uploaded files from
              your workspace. This cannot be undone. Other workspaces are not
              affected. Wait for any currently processing invoice to finish.
            </p>
            <div className="clear-invoices-actions">
              <button
                className="button button-secondary"
                type="button"
                autoFocus
                onClick={() => setConfirmClearOpen(false)}
              >
                No, keep invoices
              </button>
              <button
                className="button button-danger"
                type="button"
                disabled={clearingInvoices}
                onClick={() => {
                  setConfirmClearOpen(false);
                  onClearAllInvoices();
                }}
              >
                {clearingInvoices ? "Clearing…" : "Yes, clear all"}
              </button>
            </div>
          </section>
        </div>
      )}
    </>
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

function InvoiceTable({
  invoices,
  loading,
  total,
  onOpenInvoice,
  locatedInvoiceId,
  onResolveInvoice,
  resolvingInvoiceId,
  compact = false,
}) {
  return (
    <>
      <div className="invoice-table-wrap">
        <table className="invoice-table">
          <thead><tr><th>INVOICE</th><th>STATUS</th><th>ISSUE DATE</th><th>DUE DATE</th><th>AMOUNT</th><th>RISK SCORE</th><th aria-label="Open invoice" /></tr></thead>
          <tbody>
            {loading ? (
              <tr><td className="table-message" colSpan="7">Loading your invoices…</td></tr>
            ) : invoices.length === 0 ? (
              <tr><td className="table-message" colSpan="7">{total === 0 ? "No invoices yet. Upload one to get started." : "No invoices match this search."}</td></tr>
            ) : invoices.map((invoice) => (
              <InvoiceRow
                key={invoice.id}
                invoice={invoice}
                onSelect={() => onOpenInvoice(invoice)}
                onResolveInvoice={onResolveInvoice}
                resolving={resolvingInvoiceId === invoice.id}
                located={locatedInvoiceId === invoice.id}
              />
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-footer"><span>{compact ? `Showing ${invoices.length} of ${total} recent invoices` : `Showing ${invoices.length} of ${total} invoices`}</span><span>Private organization history</span></div>
    </>
  );
}

function InvoiceRow({
  invoice,
  onSelect,
  onResolveInvoice,
  resolving,
  located,
}) {
  const vendor = valueFor(invoice.fields, "vendorName") || invoice.document.filename;
  const invoiceNumber = valueFor(invoice.fields, "invoiceNumber");
  const amount = valueFor(invoice.fields, "total");
  const currency = valueFor(invoice.fields, "currency");
  const duplicateMatch = invoice.riskAssessment?.signals?.some(
    (signal) => signal.code === "possible_duplicate",
  );
  const processing = ["queued", "processing"].includes(
    invoice.processingJob?.status,
  );
  const resolved = invoice.reviewStatus === "resolved";
  const riskScore = invoice.riskAssessment?.score ?? 0;
  return (
    <tr
      id={`invoice-row-${invoice.id}`}
      className={located ? "invoice-row-located" : ""}
    >
      <td>
        <button className="invoice-open" type="button" onClick={onSelect}>
          <span className="file-icon"><Icon name="file" size={17} /></span>
          <span className="invoice-title-cell"><strong>{vendor}</strong><small>{invoiceNumber || `INV-${invoice.id.slice(0, 8).toUpperCase()}`}</small></span>
        </button>
      </td>
      <td>
        <StatusBadge
          status={invoice.status}
          jobStatus={invoice.processingJob?.status}
          reviewStatus={invoice.reviewStatus}
        />
        {duplicateMatch && <span className="risk-row-tag">Possible duplicate</span>}
      </td>
      <td>{formatDate(valueFor(invoice.fields, "issueDate"), { month: "short", day: "numeric", year: "numeric" })}</td>
      <td>{formatDate(valueFor(invoice.fields, "dueDate"), { month: "short", day: "numeric", year: "numeric" })}</td>
      <td className="amount-cell">{formatAmount(amount, currency)}</td>
      <td>
        <div className="risk-cell">
          {invoice.riskAssessment ? <RiskScore level={invoice.riskAssessment.level} score={invoice.riskAssessment.score} /> : <span className="risk-score-pending">Pending</span>}
          {!resolved && riskScore > 10 && (
            <button
              className="table-action"
              type="button"
              disabled={resolving || processing}
              onClick={() => onResolveInvoice(invoice)}
            >
              {resolving ? "Saving…" : "Resolve"}
            </button>
          )}
        </div>
      </td>
      <td><button className="row-open" type="button" onClick={onSelect} aria-label={`Open ${vendor}`}><Icon name="arrow" size={16} /></button></td>
    </tr>
  );
}

function StatusBadge({ status, jobStatus, reviewStatus }) {
  const currentStatus = ["queued", "processing"].includes(jobStatus)
    ? jobStatus
    : reviewStatus === "resolved"
      ? "resolved"
      : status;
  const style = currentStatus === "resolved"
    ? "resolved"
    : currentStatus === "paid"
    ? "paid"
    : currentStatus === "needs_review"
      ? "review"
      : ["queued", "processing"].includes(currentStatus)
        ? "queued"
        : currentStatus === "processing_failed"
          ? "failed"
          : "neutral";
  return <span className={`status-badge ${style}`}><span />{statusLabel(currentStatus)}</span>;
}

function RiskScore({ level, score }) {
  const safeLevel = ["low", "medium", "high"].includes(level) ? level : "pending";
  return <span className={`risk-score-badge ${safeLevel}`}>{score}<small>/100</small></span>;
}

function InvoiceReview({
  invoice,
  draft,
  events,
  saving,
  user,
  onSave,
  onDraftChange,
  onLocateInvoice,
}) {
  const isProcessing = ["queued", "processing"].includes(invoice.processingJob?.status);
  const isResolved = invoice.reviewStatus === "resolved";
  const extractionFailed = invoice.processingJob?.status === "failed";
  const statusMessage = isProcessing
    ? "Your invoice is being processed. Extracted fields will appear here automatically."
    : isResolved
      ? "This invoice has been resolved and can no longer be changed."
    : extractionFailed
      ? "Automatic extraction failed. Check the document and enter the details manually."
      : invoice.processingJob?.status === "completed"
        ? "Review the extracted values and findings, then save any corrections."
        : "Review the available invoice details and save any corrections.";

  return (
    <section className="review-section">
      <div className="review-head">
        <div>
          <div className="eyebrow">ANALYSIS RESULTS</div>
          <h2>{valueFor(invoice.fields, "vendorName") || invoice.document.filename}</h2>
          <p>{invoice.document.filename} · Uploaded {formatDate(invoice.createdAt)}</p>
        </div>
        <StatusBadge
          status={invoice.status}
          jobStatus={invoice.processingJob?.status}
          reviewStatus={invoice.reviewStatus}
        />
      </div>
      <div className={`review-notice ${extractionFailed ? "notice-error" : ""}`}>
        <Icon name={extractionFailed ? "alert" : "sparkle"} size={17} />
        <span>{statusMessage}</span>
      </div>
      <RiskAssessmentPanel
        assessment={invoice.riskAssessment}
        isProcessing={isProcessing}
        onLocateInvoice={onLocateInvoice}
      />
      <div className="review-grid">
        <form className="review-form" onSubmit={onSave}>
          <div className="review-subheading"><h3>Extracted invoice details</h3><span>Correct any field before saving</span></div>
          <div className="form-grid">
            {invoiceFields.map((field) => (
              <label className="form-field" key={field.key}>
                <span>{field.label}</span>
                <input
                  type={field.type}
                  step={field.step}
                  placeholder={field.placeholder}
                  value={draft[field.key] ?? ""}
                  disabled={isProcessing || isResolved}
                  onChange={(event) => onDraftChange((current) => ({ ...current, [field.key]: event.target.value }))}
                />
                <small className="field-source">{fieldSource(invoice.fields?.[field.key])}</small>
              </label>
            ))}
          </div>
          <div className="form-actions">
            <span>Revision {invoice.revision} · Updates are audit logged</span>
            <button className="button button-primary" type="submit" disabled={saving || isProcessing || isResolved}>
              {saving ? "Saving…" : isProcessing ? "Extracting…" : isResolved ? "Resolved" : "Save corrections"}
            </button>
          </div>
        </form>
        <aside className="document-card">
          <div className="document-card-head"><strong>Upload activity</strong><span className="secure-tag"><Icon name="shield" size={13} /> Private workspace</span></div>
          <div className="document-summary">
            <span className="document-summary-icon"><Icon name="file" size={20} /></span>
            <strong>{invoice.document.filename}</strong>
            <small>{formatBytes(invoice.document.sizeBytes)} · {formatDate(invoice.createdAt)}</small>
          </div>
          <div className="history-title">Recent activity</div>
          <div className="activity-list">
            {events.slice(-4).reverse().map((event) => (
              <div className="activity-row" key={event.id}>
                <span className="activity-dot" />
                <span><strong>{activityLabel(event)}</strong><small>{formatDate(event.occurredAt)} · {event.actorId === user.id ? "You" : "Invoice processor"}</small></span>
              </div>
            ))}
            {events.length === 0 && <span className="activity-empty">No activity yet.</span>}
          </div>
        </aside>
      </div>
    </section>
  );
}

function fieldSource(field) {
  if (field?.source === "manual") return "Manually entered";
  if (field?.source === "pdf_text") return "Extracted from PDF text";
  if (field?.source === "easyocr" && field.confidence != null) {
    return `${Math.round(field.confidence * 100)}% extraction confidence`;
  }
  return "No extracted value";
}

function RiskAssessmentPanel({ assessment, isProcessing, onLocateInvoice }) {
  if (!assessment) {
    return (
      <section className="risk-panel risk-pending" aria-label="Risk and similarity checks">
        <div className="risk-panel-head">
          <div><strong>Risk &amp; duplicate checks</strong><p>{isProcessing ? "Comparing this invoice with your organization’s history and checking its totals." : "Analysis will appear here when invoice processing finishes."}</p></div>
          {isProcessing && <span className="processing-indicator"><span /> Analyzing</span>}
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
        <div><strong>Invoice review score</strong><p>{actionLabels[assessment.recommendedAction] ?? "Review the assessment"}</p></div>
        <span className="risk-score">{assessment.score}<small>/100</small></span>
      </div>
      {assessment.signals?.length > 0 ? (
        <div className="risk-signals">
          {assessment.signals.map((signal) => (
            <article className="risk-signal" key={signal.code}>
              <strong>{signal.title}</strong><p>{signal.detail}</p>
            </article>
          ))}
        </div>
      ) : <p className="risk-clear"><Icon name="check" size={15} /> No configured risk signals were detected.</p>}
      {assessment.similarInvoices?.length > 0 && (
        <div className="similar-invoices">
          <strong>Possible duplicate matches</strong>
          {assessment.similarInvoices.map((candidate) => {
            return (
              <div className="similar-invoice" key={candidate.invoiceId}>
                <span><strong>{candidate.vendorName || "Vendor not extracted"}</strong><small>{candidate.invoiceNumber || candidate.invoiceId}{candidate.issueDate ? ` · ${formatDate(candidate.issueDate, { month: "short", day: "numeric" })}` : ""}{candidate.total ? ` · ${formatAmount(candidate.total, candidate.currency)}` : ""} · {candidate.similarity}% match</small></span>
                <button
                  className="table-action"
                  type="button"
                  onClick={() => onLocateInvoice(candidate.invoiceId)}
                >
                  Locate match
                </button>
              </div>
            );
          })}
        </div>
      )}
      <small className="risk-disclaimer">{assessment.disclaimer || "Review signals prioritize investigation; they are not a fraud determination."}</small>
    </section>
  );
}

function activityLabel(event) {
  if (event.action === "invoice_uploaded") return "Invoice uploaded";
  if (event.action === "review_field_updated") return `Updated ${event.fieldName}`;
  if (event.action === "extraction_completed") return "Extraction completed";
  if (event.action === "extraction_failed") return "Extraction failed";
  if (event.action === "invoice_resolved") return "Invoice marked resolved";
  return event.action.replaceAll("_", " ");
}

function formatBytes(bytes) {
  if (!bytes) return "File size unavailable";
  return bytes < 1024 * 1024
    ? `${Math.max(1, Math.round(bytes / 1024))} KB`
    : `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default App;
