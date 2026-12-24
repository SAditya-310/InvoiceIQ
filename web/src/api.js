const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

async function request(path, options) {
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, options);
  } catch {
    throw new Error(
      "Could not reach the InvoiceIQ API. Make sure it is running on port 8000.",
    );
  }

  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(
      body?.message ?? `Request failed (${response.status}).`,
    );
    error.code = body?.code;
    throw error;
  }
  return body;
}

export function getInvoices() {
  return request("/invoices");
}

export function getInvoiceEvents(invoiceId) {
  return request(`/invoices/${encodeURIComponent(invoiceId)}/events`);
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
