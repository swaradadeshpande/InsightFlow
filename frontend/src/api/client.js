// Thin wrapper around fetch: adds the login token, and turns API errors into readable messages.
const BASE = import.meta.env.VITE_API_BASE || "/api";
const TOKEN_KEY = "insightflow_token";

// NOTE: the token lives in localStorage so a page refresh keeps you logged in.
// The trade-off (any script on the page could read it) is listed in the README.
export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (token) => localStorage.setItem(TOKEN_KEY, token),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

let onUnauthorized = () => {};
export function setUnauthorizedHandler(handler) {
  onUnauthorized = handler;
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

function messageFrom(body, fallback) {
  const detail = body?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    // FastAPI validation errors: [{ loc: [...], msg: "..." }]
    return detail.map((d) => d.msg).join(" ");
  }
  return fallback;
}

async function request(path, { method = "GET", json, formData } = {}) {
  const headers = {};
  const token = tokenStore.get();
  if (token) headers.Authorization = `Bearer ${token}`;

  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (formData) {
    body = formData; // the browser sets the multipart boundary itself
  }

  let response;
  try {
    response = await fetch(`${BASE}${path}`, { method, headers, body });
  } catch {
    throw new ApiError("Can't reach the server. Is the backend running on port 8000?", 0);
  }

  if (response.status === 204) return null;

  let data = null;
  try {
    data = await response.json();
  } catch {
    // response had no JSON body
  }

  if (!response.ok) {
    if (response.status === 401 && token && !path.startsWith("/auth/login")) onUnauthorized();
    throw new ApiError(messageFrom(data, `Request failed (${response.status}).`), response.status);
  }
  return data;
}

export const api = {
  register: (email, password) => request("/auth/register", { method: "POST", json: { email, password } }),
  login: (email, password) => request("/auth/login", { method: "POST", json: { email, password } }),
  me: () => request("/auth/me"),
  listDatasets: () => request("/datasets"),
  getDataset: (id) => request(`/datasets/${id}`),
  previewDataset: (id, limit = 50) => request(`/datasets/${id}/preview?limit=${limit}`),
  assistantStatus: () => request("/assistant/status"),
  askDataset: (id, question) => request(`/datasets/${id}/ask`, { method: "POST", json: { question } }),
  deleteDataset: (id) => request(`/datasets/${id}`, { method: "DELETE" }),
  uploadDataset: (file) => {
    const formData = new FormData();
    formData.append("file", file);
    return request("/datasets", { method: "POST", formData });
  },
};
