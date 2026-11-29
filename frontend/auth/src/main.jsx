import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { motion, useReducedMotion } from 'framer-motion';
import { mountGradientWaves } from '../../../assets/gradient-waves.js';
import EchoMindLoader from './EchoMindLoader.jsx';
import { api } from './api.js';
import './auth.css';

const roots = new WeakMap();

function Wordmark() {
  return <div className="wordmark flex items-center gap-3">
    <span className="sound-mark" aria-hidden="true">
      {[12, 23, 32, 19, 10].map((height, index) => <i key={index} style={{ height }} />)}
    </span>
    <span>EchoMind<span className="text-sky-200">.</span></span>
  </div>;
}

function Background() {
  const background = useRef(null);
  useEffect(() => mountGradientWaves(background.current), []);
  return <div ref={background} className="wave-ground" aria-hidden="true" />;
}

function BrandPanel({ voice, side, active, reduced }) {
  return <motion.aside className={`brand-panel brand-${side}`} aria-label="EchoMind"
    aria-hidden={!active} initial={false} animate={{ opacity: active ? 1 : 0 }}
    transition={{ duration: reduced ? 0 : 0.22, delay: active && !reduced ? 0.32 : 0 }}>
    <div className="brand-inner">
      <Wordmark />
      <div className="brand-story">
        <h1>Your recordings.<br /><em>In focus.</em></h1>
        <div className="voice" aria-hidden="true" dangerouslySetInnerHTML={{ __html: voice }} />
      </div>
      <div className="pipeline flex flex-wrap items-center">
        <span>Transcribe</span><b>→</b><span>Summarize</span><b>→</b><span>Ask</span>
      </div>
    </div>
  </motion.aside>;
}

function GoogleIcon() {
  return <svg viewBox="0 0 48 48" aria-hidden="true" width="18" height="18">
    <path fill="#4285F4" d="M43.61 24.46c0-1.36-.12-2.66-.35-3.91H24v7.41h11.01a9.4 9.4 0 0 1-4.08 6.17v5.12h6.61c3.87-3.57 6.07-8.82 6.07-14.79z" />
    <path fill="#34A853" d="M24 44c5.51 0 10.13-1.83 13.54-4.75l-6.61-5.12c-1.83 1.23-4.17 1.95-6.93 1.95-5.32 0-9.83-3.59-11.44-8.42H5.74v5.28A20 20 0 0 0 24 44z" />
    <path fill="#FBBC05" d="M12.56 27.66a12.02 12.02 0 0 1 0-7.32v-5.28H5.74a20 20 0 0 0 0 17.88l6.82-5.28z" />
    <path fill="#EA4335" d="M24 11.92c3 0 5.7 1.03 7.82 3.03l5.86-5.86A19.3 19.3 0 0 0 24 4 20 20 0 0 0 5.74 15.06l6.82 5.28c1.61-4.83 6.12-8.42 11.44-8.42z" />
  </svg>;
}

function Password({ name = 'password', label = 'Password', fresh, onForgot }) {
  const [visible, setVisible] = useState(false);
  useEffect(() => setVisible(false), [fresh]);
  return <div>
    <div className="label-row flex items-baseline justify-between gap-2">
      <label htmlFor={name}>{label}</label>
      {onForgot && <button type="button" className="text-link" onClick={onForgot}>Forgot password?</button>}
    </div>
    <div className="password-wrap relative">
      <input required id={name} name={name} type={visible ? 'text' : 'password'}
        placeholder={fresh ? 'At least 8 characters' : 'Your password'}
        autoComplete={fresh ? 'new-password' : 'current-password'} minLength={fresh ? 8 : undefined} />
      <button type="button" className="eye" aria-label={visible ? 'Hide password' : 'Show password'}
        aria-pressed={visible} onClick={() => setVisible(!visible)}>
        <svg viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" strokeWidth="1.65" aria-hidden="true">
          <path d="M2.2 12s3.5-6 9.8-6 9.8 6 9.8 6-3.5 6-9.8 6-9.8-6-9.8-6z" />
          <circle cx="12" cy="12" r="2.5" />
          {visible && <path d="m4 4 16 16" />}
        </svg>
      </button>
    </div>
  </div>;
}

function ResetForm({ close }) {
  const [username,setUsername] = useState('');
  const [notice,setNotice] = useState('');
  const [error,setError] = useState('');
  const [busy,setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault();
    if (busy) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    setBusy(true);
    setError('');
    try {
      if (!username) {
        const result = await api('/auth/reset/request', { method:'POST', body:JSON.stringify(values) });
        setUsername(values.username);
        setNotice(result.demoCode ? 'Development recovery code: ' + result.demoCode :
          'Ask the installation operator to run python -m modules.recovery ' + values.username + ' in the EchoMind folder. The code is valid for ten minutes.');
      } else {
        if (values.password !== values.confirmation) throw new Error('The passwords do not match.');
        await api('/auth/reset/confirm', { method:'POST', body:JSON.stringify({ ...values, username }) });
        close('Password updated. Sign in with your new password.');
      }
    } catch(e) { setError(e.message); }
    finally { setBusy(false); }
  }
  return <>
    <header><h2>Reset password</h2></header>
    <form className="auth-fields grid" key={username} onSubmit={submit}>
      {username ? <>
        <p className="auth-note" role="status">{notice}</p>
        <label>Recovery code<input autoFocus name="code" required inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} /></label>
        <Password label="New password" fresh /><Password name="confirmation" label="Confirm password" fresh />
      </> : <label>Username<input autoFocus name="username" required minLength={3} maxLength={32} autoComplete="username" /></label>}
      {error && <p role="alert" className="auth-error">{error}</p>}
      <button disabled={busy} className="primary-button">{busy ? 'Please wait�' : username ? 'Update password' : 'Request recovery code'}</button>
      <button disabled={busy} type="button" className="text-link" onClick={() => close()}>Back to sign in</button>
    </form>
  </>;
}

export function Auth({ data, setTriggerValue, onGoogleLogin, standalone = true }) {
  const { response, voice } = data;
  const reduced = useReducedMotion();
  const [opening, setOpening] = useState(standalone);
  const [reset,setReset] = useState(false);
  const [signup, setSignup] = useState(false);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const requestId = useRef(null);
  const heading = useRef(null);
  const form = useRef(null);
  const changedView = useRef(false);

  useEffect(() => {
    if (changedView.current) heading.current?.focus({ preventScroll: true });
  }, [signup]);

  useEffect(() => {
    if (!response.id || response.id !== requestId.current) return;
    requestId.current = null;
    setBusy(false);
    if (response.error) setFeedback({ error: response.error });
  }, [response]);

  function switchMode() {
    if (busy) return;
    changedView.current = true;
    setFeedback(null);
    form.current?.reset();
    setSignup(current => !current);
  }

  async function handleGoogleLogin() {
    if (!onGoogleLogin) return;
    setBusy(true); setFeedback(null);
    try { await onGoogleLogin(); }
    catch (error) { setFeedback({error:error.message}); }
    finally { setBusy(false); }
  }

  function submit(event) {
    event.preventDefault();
    if (busy || requestId.current) return;
    const values = Object.fromEntries(new FormData(event.currentTarget));
    if (signup && values.password !== values.confirmation) {
      setFeedback({ error: 'Your passwords do not match.' });
      return;
    }
    setFeedback(null);
    requestId.current = crypto.randomUUID();
    setBusy(true);
    setTriggerValue('submit', {
      id: requestId.current,
      action: signup ? 'local-signup' : 'local-login',
      ...values,
    });
  }

  return <div className="auth-shell">
    {opening && <EchoMindLoader onDone={() => setOpening(false)} />}
    <div className={`auth-frame ${signup ? 'signup' : ''}`}>
      <Background />
      <BrandPanel voice={voice} side="left" active={!signup} reduced={reduced} />
      <BrandPanel voice={voice} side="right" active={signup} reduced={reduced} />
      <motion.div className="form-pane" initial={false}
        animate={{ '--position': signup ? 0 : 1 }}
        transition={{ duration: reduced ? 0 : 0.65, ease: [0.65, 0, 0.24, 1] }}>
        <div className="form-content">
          {reset ? <ResetForm close={status => { setReset(false); setFeedback(status ? {status} : null); }} /> : <>
          <header>
            <h2 ref={heading} tabIndex={-1}>{signup ? 'Create your account.' : 'Welcome back.'}</h2>
            <p>{signup ? 'Create an account to save your sessions.' : 'Sign in to your workspace.'}</p>
          </header>
          <div className="provider-stack grid">
            <button type="button" disabled={busy} className="provider-button" onClick={handleGoogleLogin}>
              <GoogleIcon />Log in with Google
            </button>
          </div>
          <div className="or-divider" aria-hidden="true">OR</div>
          <form ref={form} onSubmit={submit} className="auth-fields grid" aria-busy={busy}>
            <div>
              <label htmlFor="username">Username</label>
              <input id="username" name="username" type="text" autoComplete="username"
                autoCapitalize="none" spellCheck={false} required minLength={3} maxLength={32}
                placeholder="Your username" />
            </div>
            <Password fresh={signup} onForgot={!signup ? () => standalone ? setFeedback({status:'Open the EchoMind web workspace to recover your password.'}) : setReset(true) : undefined} />
            {signup && <Password name="confirmation" label="Confirm password" fresh />}
            {feedback?.error && <p className="auth-error" role="alert">{feedback.error}</p>}
            {feedback?.status && <p className="auth-note" role="status">{feedback.status}</p>}
            <button type="submit" className="primary-button" disabled={busy}>
              {busy ? 'Please wait…' : signup ? 'Create account' : 'Sign in'}
            </button>
          </form>
          <footer className="auth-footer">
            {signup ? 'Already have an account?' : 'Don’t have an account?'}{' '}
            <button type="button" className="text-link" disabled={busy} onClick={switchMode}>
              {signup ? 'Sign in' : 'Sign up'}
            </button>
          </footer>
          </>}
        </div>
      </motion.div>
    </div>
  </div>;
}

export default function render({ parentElement, data, setTriggerValue }) {
  const mount = parentElement.querySelector('.auth-mount');
  let root = roots.get(mount);
  if (!root) {
    root = createRoot(mount);
    roots.set(mount, root);
  }
  root.render(<Auth data={data} setTriggerValue={setTriggerValue} />);
  return () => {
    root.unmount();
    roots.delete(mount);
  };
}
