export async function request(path, options = {}) {
  const response = await fetch("/api" + path, {
    credentials: "same-origin",
    ...options,
    headers: {
      "X-EchoMind-Request": "1",
      ...(options.body instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...options.headers,
    },
  });
  if (response.status === 401 && !path.startsWith("/auth/")) {
    const detail = await response.clone().json().catch(() => ({}));
    if (detail.detail === "Please sign in again.") window.dispatchEvent(new Event("echomind-session-expired"));
  }
  return response;
}
export async function api(path, options = {}) {
  const response = await request(path, options);
  const body = await response.text();
  let data;
  try {
    data = JSON.parse(body);
  } catch {
    throw new Error(`EchoMind returned an unreadable response (HTTP ${response.status}).`);
  }
  if (!response.ok)
    throw Object.assign(new Error(
      typeof data.detail === "string"
        ? data.detail
        : "The request could not be completed.",
    ), { status: response.status });
  return data;
}
export async function waitForJob(id, onStage, signal) {
  for (;;) {
    const job = await api("/jobs/" + id, {signal});
    signal?.throwIfAborted();
    onStage(job.stage);
    if (job.stage === "complete") return job;
    if (job.stage === "failed") {
      const error = new Error(job.error);
      error.sessionId = job.session_id;
      throw error;
    }
    await new Promise((resolve) => setTimeout(resolve, 1500));
  }
}
let googleClientId = "";
let googleError = "Google sign-in is still loading. Please try again.";
export async function prepareGoogleLogin() {
  try {
    const config = await api("/config");
    if (!config.googleClientId)
      throw new Error(
        "Configure GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env first.",
      );
    await new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = "https://accounts.google.com/gsi/client";
      script.onload = resolve;
      script.onerror = () =>
        reject(
          new Error("Google sign-in could not load. Check your connection."),
        );
      document.head.appendChild(script);
    });
    googleClientId = config.googleClientId;
  } catch (error) {
    googleError = error.message;
  }
}
export async function googleLogin() {
  if (!googleClientId) throw new Error(googleError);
  // requestCode runs directly in the click event, preserving popup activation.
  const code = await new Promise((resolve, reject) =>
    window.google.accounts.oauth2
      .initCodeClient({
        client_id: googleClientId,
        scope: "openid email profile",
        ux_mode: "popup",
        callback: (r) =>
          r.code
            ? resolve(r.code)
            : r.error === "access_denied" ? resolve(null) : reject(new Error("Google sign-in failed.")),
        error_callback: ({type}) => {
          if (type === "popup_closed") resolve(null);
          else reject(new Error(type === "popup_failed_to_open" ? "Allow popups for this site to open Google sign-in." : "Google sign-in could not start."));
        },
      })
      .requestCode(),
  );
  if (!code) return null;
  return api("/auth/google", {
    method: "POST",
    body: JSON.stringify({ code }),
  });
}

export async function streamChat(sessionId, body, signal, receive) {
  const response = await request("/sessions/" + sessionId + "/chat/stream", {
    method: "POST", signal, body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(typeof detail.detail === "string" ? detail.detail : "Chat request failed.");
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) throw new Error("Connection interrupted before the answer finished.");
      buffer += chunk.value;
      let end;
      while ((end = buffer.indexOf("\n\n")) !== -1) {
        const lines = buffer.slice(0, end).split("\n");
        buffer = buffer.slice(end + 2);
        const type = lines[0].slice(7);
        const data = JSON.parse(lines[1].slice(6));
        if (type === "error") throw Object.assign(new Error(data.message), {code:data.code});
        await receive(type, data);
        if (type === "complete") return;
      }
    }
  } finally {
    reader.releaseLock();
  }
}
