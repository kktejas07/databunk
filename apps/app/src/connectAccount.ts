import * as WebBrowser from 'expo-web-browser';
import { Platform } from 'react-native';
import { Connection, finishConnect, startConnect } from './api';
import { providerName } from './format';
import { NATIVE_RETURN, newNonce, parseQuery } from './googleSignIn';
import { loadTokens } from './storage';

/** Connecting a cloud account: the provider's own page asks the person, our server sends them back with a one-time code,
 * and the app finishes with that code and its own nonce. Nothing in the address is ever shown. */
export type Connected = { ok: boolean; message: string };
const NONCE_KEY = 'databunk.connect.nonce';
const DENIED: Connected = { ok: false, message: 'No access was given, so the account is not connected. You can try again.' };
const EXPIRED: Connected = { ok: false, message: 'The account is not connected. Please start again here.' };

async function finish(q: Record<string, string>, nonce: string | null): Promise<Connected> {
  if (!q.connect_code) return DENIED;
  if (!nonce) return EXPIRED;
  try {
    const c = await finishConnect(q.connect_code, nonce);
    return { ok: true, message: `${providerName(c.provider)}${c.account ? ` ${c.account}` : ''} is connected.` };
  } catch (e) { return { ok: false, message: e instanceof Error ? e.message : EXPIRED.message }; }
}

/** Web: leaves this page and comes back to it. Opening a new tab here would be stopped by pop-up blockers. */
export async function connectAccount(provider: 'google_drive' | 'onedrive' | 'dropbox', access: Connection['access']): Promise<Connected | null> {
  const nonce = await newNonce();
  if (Platform.OS === 'web') {
    const { authorize_url } = await startConnect(provider, access, `${window.location.origin}/`, nonce);
    window.sessionStorage.setItem(NONCE_KEY, nonce);
    window.location.href = authorize_url;
    return null;
  }
  const { authorize_url } = await startConnect(provider, access, NATIVE_RETURN, nonce);
  const r = await WebBrowser.openAuthSessionAsync(authorize_url, NATIVE_RETURN);
  return r.type === 'success' ? finish(parseQuery(r.url), nonce) : DENIED;
}

/** Web only, on page load: finishes the connection if we have just come back from the provider, and tidies the address. */
export async function completeWebConnect(): Promise<Connected | null> {
  if (Platform.OS !== 'web') return null;
  const q = parseQuery(window.location.href);
  if (!q.connect_code && !q.connect_error) return null;
  const nonce = window.sessionStorage.getItem(NONCE_KEY);
  window.sessionStorage.removeItem(NONCE_KEY);
  window.history.replaceState({}, '', window.location.pathname);
  return (await loadTokens()) ? finish(q, nonce) : null;
}
