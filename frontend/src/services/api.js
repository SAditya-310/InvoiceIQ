const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

async function request(path, options = {}) {
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      ...options,
      credentials: "include",
    });
  } catch {
    throw new Error(
      "Could not reach the InvoiceIQ API. Make sure it is running on port 8000.",
    );
  }

  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const validationDetails = Array.isArray(body?.detail)
      ? body.detail
          .map((item) => {
            const field = Array.isArray(item.loc)
              ? item.loc.filter((part) => part !== "body").join(".")
              : "";
            return field ? `${field}: ${item.msg}` : item.msg;
          })
          .filter(Boolean)
          .join("; ")
      : "";
    const error = new Error(
      body?.message ??
        validationDetails ??
        `Request failed (${response.status}).`,
    );
    error.code = body?.code;
    error.status = response.status;
    error.details = body?.details;
    throw error;
  }
  return body;
}

export function getCurrentUser() {
  return request("/auth/me");
}

export function signIn(credentials) {
  return request("/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      email: credentials.email.trim(),
      password: credentials.password,
    }),
  });
}

export function signUp(details) {
  return request("/auth/signup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(details),
  });
}

export function signOut() {
  return request("/auth/logout", { method: "POST" });
}

export function getInvoices() {
  return request("/invoices");
}

export function clearInvoices() {
  return request("/invoices", { method: "DELETE" });
}

export function getInvoiceEvents(invoiceId) {
  return request(`/invoices/${encodeURIComponent(invoiceId)}/events`);
}

export function getInvoicePipeline(invoiceId) {
  return request(`/invoices/${encodeURIComponent(invoiceId)}/pipeline`);
}

export function uploadInvoice(file) {
  const form = new FormData();
  form.set("file", file);
  return request("/invoices", { method: "POST", body: form });
}

export function saveInvoiceReview(invoice, fields) {
  return request(`/invoices/${encodeURIComponent(invoice.id)}/review`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      expectedRevision: invoice.revision,
      fields,
    }),
  });
}

export function resolveInvoice(invoice) {
  return request(`/invoices/${encodeURIComponent(invoice.id)}/resolution`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      expectedRevision: invoice.revision,
    }),
  });
}
