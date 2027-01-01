import * as Crypto from 'expo-crypto';
import * as WebBrowser from 'expo-web-browser';
import { Platform } from 'react-native';
import { exchangeCode, googleStart } from './api';
import { saveTokens } from './storage';

/** Sign in with Google proves who the person is (name and email). It never asks for Drive access. */
export type Outcome = { ok: true } | { ok: false; message: string };

const MESSAGES: Record<string, string> = {
  no_account: 'There is no Databunk account for that email. Ask your admin to add you, then try again.',
  unverified: 'Google says that email is not verified, so we cannot use it.',
  cancelled: 'Sign-in was cancelled.',
  failed: 'Google sign-in did not work. Try again, or use your email and password.',
};

const NONCE_KEY = 'databunk.signin.nonce';
export const NATIVE_RETURN = 'databunk://auth';

export function parseQuery(url: string): Record<string, string> {
  const out: Record<string, string> = {};
  const q = url.split('?')[1]?.split('#')[0] ?? '';
  for (const part of q.split('&')) {
    if (!part) continue;
    const [k, v = ''] = part.split('=');
    try { out[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, ' ')); } catch { /* a broken address: leave this part out */ }
  }
  return out;
}

async function finish(params: Record<string, string>, nonce: string | null): Promise<Outcome> {
  if (params.sign_in) return { ok: false, message: MESSAGES[params.sign_in] ?? MESSAGES.failed };
  if (!params.login_code || !nonce) return { ok: false, message: MESSAGES.failed };
  try {
    const t = await exchangeCode(params.login_code, nonce);
    await saveTokens({ access: t.access_token, refresh: t.refresh_token });
    return { ok: true };
  } catch (e) {
    return { ok: false, message: e instanceof Error ? e.message : MESSAGES.failed };
  }
}

/** A secret only this app or browser knows, so that a code from somebody else's link is useless here. */
export const newNonce = async () => Array.from(await Crypto.getRandomBytesAsync(24), (b) => b.toString(16).padStart(2, '0')).join('');

/** Android and iOS: the system browser sheet opens Google and hands the result straight back. */
async function nativeFlow(): Promise<Outcome> {
  const nonce = await newNonce();
  const { authorize_url } = await googleStart(NATIVE_RETURN, nonce);
  const r = await WebBrowser.openAuthSessionAsync(authorize_url, NATIVE_RETURN);
  if (r.type !== 'success') return { ok: false, message: MESSAGES.cancelled };
  return finish(parseQuery(r.url), nonce);
}

/** Web: the page goes to Google and comes back to the same address. completeWebSignIn() picks up the result. */
async function webStart(): Promise<Outcome> {
  const nonce = await newNonce();
  window.sessionStorage.setItem(NONCE_KEY, nonce);
  const { authorize_url } = await googleStart(`${window.location.origin}/`, nonce);
  window.location.href = authorize_url;
  return { ok: false, message: 'Opening Google…' };
}

export async function continueWithGoogle(): Promise<Outcome> {
  try {
    return Platform.OS === 'web' ? await webStart() : await nativeFlow();
  } catch (e) {
    return { ok: false, message: e instanceof Error ? e.message : MESSAGES.failed };
  }
}

/** Web only, on page load: if we have just come back from Google, finish the sign-in and tidy the address bar. */
export async function completeWebSignIn(): Promise<Outcome | null> {
  if (Platform.OS !== 'web') return null;
  const params = parseQuery(window.location.href);
  if (!params.login_code && !params.sign_in) return null;
  const nonce = window.sessionStorage.getItem(NONCE_KEY);
  window.sessionStorage.removeItem(NONCE_KEY);
  window.history.replaceState({}, '', window.location.pathname);
  return finish(params, nonce);
}
