import React, { useCallback, useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { Auth } from "./main.jsx";
import Workspace from "./workspace.jsx";
import voice from "./voice.html?raw";
import { api, googleLogin, prepareGoogleLogin } from "./api.js";
import EchoMindLoader from "./EchoMindLoader.jsx";
function Application() {
  const [user, setUser] = useState(null),
    [response, setResponse] = useState({});
  const [boot, setBoot] = useState(true);
  const [checking, setChecking] = useState(true);
  const [checkError, setCheckError] = useState("");
  async function checkSession() {
    setChecking(true);
    setCheckError("");
    try {
      setUser(await api("/auth/me", { signal: AbortSignal.timeout(8000) }));
    } catch (error) {
      if (error.status === 401) setUser(null);
      else setCheckError("EchoMind could not check your session.");
    } finally {
      setChecking(false);
    }
  }
  function enter(owner) { if (owner) setUser(owner); }
  useEffect(() => {
    checkSession();
    prepareGoogleLogin();
    const expired = () => setUser(null);
    window.addEventListener("echomind-session-expired", expired);
    return () => window.removeEventListener("echomind-session-expired", expired);
  }, []);
  async function authenticate(_event, values) {
    try {
      enter(
        await api(
          values.action === "local-signup" ? "/auth/register" : "/auth/login",
          {
            method: "POST",
            body: JSON.stringify({
              username: values.username,
              password: values.password,
            }),
          },
        ),
      );
    } catch (error) {
      setResponse({ id: values.id, error: error.message });
    }
  }
  return <>
    {boot && <EchoMindLoader ready={!checking} onDone={() => setBoot(false)} />}
    <div inert={boot}>
    {checking ? null : checkError ? <div role="alert">{checkError} <button onClick={checkSession}>Retry</button></div> : user ? (
    <Workspace
      key={user.id}
      userId={user.id}
      username={user.username}
      onSignOut={async () => {
        await api("/auth/logout", { method: "POST" });
        setBoot(true);
        sessionStorage.removeItem("echomind-recording-" + user.id);
        setUser(null);
      }}
    />
  ) : (
    <Auth standalone={false}
      data={{ response, voice }}
      setTriggerValue={authenticate}
      onGoogleLogin={async () => enter(await googleLogin())}
    />
    )}</div>
  </>;
}
createRoot(document.getElementById("root")).render(<Application />);
