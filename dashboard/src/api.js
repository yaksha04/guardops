/** Same-origin calls. Vite proxies /api to FastAPI during development. */

async function request(path, options = {}) {
  const response = await fetch(path, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : {};
  if (!response.ok) {
    const error = new Error(data.error || `Request failed (${response.status})`);
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

export function getSession() {
  return request("/api/session");
}

export function login(username, password) {
  return request("/api/login", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
}

export function logout(csrf) {
  return request("/api/logout", { method: "POST", body: JSON.stringify({ csrf }) });
}

export function getSamples() {
  return request("/api/samples");
}

export function getActivity() {
  return request("/api/activity");
}

export function getHealth() {
  return request("/health");
}

export function runTriage(csrf, fields) {
  return request("/api/triage", { method: "POST", body: JSON.stringify({ csrf, ...fields }) });
}

export function approveTriage(csrf, triageId) {
  return request(`/api/triage/${triageId}/approve`, {
    method: "POST",
    body: JSON.stringify({ csrf }),
  });
}
