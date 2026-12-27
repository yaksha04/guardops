/** Same-origin calls. Vite proxies /api to FastAPI during development. */

async function request(path, options = {}) {
  const response = await fetch(path, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const text = await response.text();
  let data = {};
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { error: text.slice(0, 180) };
    }
  }
  if (!response.ok) {
    const offline = response.status === 500 || response.status === 502 || response.status === 503;
    const message = data.error || (offline
      ? "The GuardOps API is not running on port 8000. Start uvicorn, then try again."
      : `Request failed (${response.status})`);
    const error = new Error(message);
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

export function signup(username, password, confirm) {
  return request("/api/signup", {
    method: "POST",
    body: JSON.stringify({ username, password, confirm }),
  });
}

export function getRecentTriages() {
  return request("/api/triages");
}

export function getTriage(triageId) {
  return request(`/api/triage/${encodeURIComponent(triageId)}`);
}

export function getWebhookEvents() {
  return request("/api/webhooks/github/events");
}

export function simulateWebhook(csrf, options = {}) {
  return request("/api/webhooks/github/simulate", {
    method: "POST",
    body: JSON.stringify({ csrf, ...options }),
  });
}

export function getIntegrationsStatus() {
  return request("/api/integrations/status");
}

export function getGithubManifest() {
  return request("/api/integrations/github/manifest");
}

export function simulateSlackAction(csrf, triageId, action) {
  return request("/api/integrations/slack/simulate-action", {
    method: "POST",
    body: JSON.stringify({ csrf, triage_id: triageId, action }),
  });
}

export function getCurrentWorkspace() {
  return request("/api/workspaces/current");
}

export function createWorkspace(csrf, name) {
  return request("/api/workspaces", {
    method: "POST",
    body: JSON.stringify({ csrf, name }),
  });
}

export function switchWorkspace(csrf, wsId) {
  return request(`/api/workspaces/${encodeURIComponent(wsId)}/switch`, {
    method: "POST",
    body: JSON.stringify({ csrf }),
  });
}

export function upsertWorkspaceMember(csrf, wsId, username, role) {
  return request(`/api/workspaces/${encodeURIComponent(wsId)}/members`, {
    method: "POST",
    body: JSON.stringify({ csrf, username, role }),
  });
}

export function updateWorkspacePolicy(csrf, wsId, policy) {
  return request(`/api/workspaces/${encodeURIComponent(wsId)}/policy`, {
    method: "PUT",
    body: JSON.stringify({ csrf, ...policy }),
  });
}

export function updateWorkspaceByok(csrf, wsId, byok) {
  return request(`/api/workspaces/${encodeURIComponent(wsId)}/byok`, {
    method: "PUT",
    body: JSON.stringify({ csrf, ...byok }),
  });
}

export function clearWorkspaceByok(csrf, wsId) {
  return request(`/api/workspaces/${encodeURIComponent(wsId)}/byok`, {
    method: "DELETE",
    body: JSON.stringify({ csrf }),
  });
}

export function getAuditExportUrl(wsId, format = "json") {
  return `/api/workspaces/${encodeURIComponent(wsId)}/audit/export?format=${encodeURIComponent(format)}`;
}

export function getGuardrailsStatus() {
  return request("/api/guardrails/status");
}

export function updateGuardrailsSettings(csrf, settings) {
  return request("/api/guardrails/settings", {
    method: "PUT",
    body: JSON.stringify({ csrf, ...settings }),
  });
}

export function resetCircuitBreaker(csrf) {
  return request("/api/guardrails/circuit-breaker/reset", {
    method: "POST",
    body: JSON.stringify({ csrf }),
  });
}

export function getFlakyTests() {
  return request("/api/guardrails/flaky");
}

export function quarantineFlakyTest(csrf, payload) {
  return request("/api/guardrails/flaky/quarantine", {
    method: "POST",
    body: JSON.stringify({ csrf, ...payload }),
  });
}

export function unquarantineFlakyTest(csrf, signature) {
  return request(`/api/guardrails/flaky/${encodeURIComponent(signature)}`, {
    method: "DELETE",
    body: JSON.stringify({ csrf }),
  });
}

export function getGuardrailsRoi() {
  return request("/api/guardrails/roi");
}

export function simulateMultiWebhook(csrf, source) {
  return request("/api/webhooks/multi/simulate", {
    method: "POST",
    body: JSON.stringify({ csrf, source }),
  });
}
