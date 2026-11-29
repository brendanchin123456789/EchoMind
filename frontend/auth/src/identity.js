import { createClient } from '@supabase/supabase-js';

export function identityClient(config) {
  if (!config.url) return null;
  const memory = new Map();
  // Only the single-use PKCE verifier needs to survive a same-tab redirect.
  const storage = {
    getItem: (key) => key.endsWith('-code-verifier')
      ? sessionStorage.getItem(key) : (memory.get(key) ?? null),
    setItem(key, value) {
      if (key.endsWith('-code-verifier')) sessionStorage.setItem(key, value);
      else memory.set(key, value);
    },
    removeItem(key) {
      if (key.endsWith('-code-verifier')) sessionStorage.removeItem(key);
      else memory.delete(key);
    },
  };
  return createClient(config.url, config.key, {
    auth: { flowType: 'pkce', storage, autoRefreshToken: false, detectSessionInUrl: false },
  });
}

export function callbackUrl() {
  const url = new URL(window.location.pathname, window.location.origin);
  url.searchParams.set('auth_return', '1');
  return url;
}

export function readableError(error, fallback) {
  const prompts = {
    invalid_credentials: 'The email or password is incorrect.',
    email_not_confirmed: 'Verify your email to sign in.',
    otp_expired: 'That code has expired or is invalid. Request a new code.',
    over_email_send_rate_limit: 'Please wait a minute before requesting another code.',
    over_request_rate_limit: 'Too many attempts. Wait a moment and try again.',
    weak_password: 'Choose a stronger password and try again.',
    same_password: 'Choose a password you have not used for this account.',
  };
  return prompts[error?.code] ?? fallback;
}
