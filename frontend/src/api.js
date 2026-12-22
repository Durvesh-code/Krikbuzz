const AUTH_KEY = "krikbuzz_auth";
const SCORE_KEY = "krikbuzz_last_score";

export function loadAuth() {
  try {
    const raw = localStorage.getItem(AUTH_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function saveAuth(auth) {
  try {
    if (auth) localStorage.setItem(AUTH_KEY, JSON.stringify(auth));
    else localStorage.removeItem(AUTH_KEY);
  } catch {
    // Ignore storage quota or privacy-mode errors.
  }
}

export function loadCachedScore() {
  try {
    const raw = localStorage.getItem(SCORE_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

export function saveCachedScore(snapshot) {
  try {
    localStorage.setItem(SCORE_KEY, JSON.stringify(snapshot));
  } catch {
    // Ignore storage errors.
  }
}

export function getWsUrl(matchId, since) {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const params = new URLSearchParams({ matchId });
  if (since !== null && since !== undefined) {
    params.set("since", String(Math.max(0, since)));
  }
  return `${protocol}//${window.location.host}/ws?${params.toString()}`;
}

export async function apiRequest(path, { method = "GET", body, token } = {}) {
  const headers = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (token) headers["Authorization"] = `Bearer ${token}`;

  const res = await fetch(path, {
    method,
    headers,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  let data = null;
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await res.json();
  } else {
    const text = await res.text();
    data = text ? { detail: text } : null;
  }

  if (!res.ok) {
    const error = new Error(data?.detail || `Request failed (${res.status})`);
    error.status = res.status;
    error.data = data;
    throw error;
  }
  return data;
}
