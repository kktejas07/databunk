import * as WebBrowser from 'expo-web-browser';
import { Platform } from 'react-native';
import { Connection, startConnect } from './api';
import { providerName } from './format';
import { NATIVE_RETURN, parseQuery } from './googleSignIn';

/** Connecting a cloud account: the provider's own page asks the person, and our server sends them back with a short word. */
export type Connected = { ok: boolean; message: string };

const PROBLEMS: Record<string, string> = {
  denied: 'No access was given, so the account is not connected. You can try again.',
  expired: 'That took too long, so the link stopped working. Please try again.',
  no_lasting_access: 'The provider did not give lasting access. Remove Databunk from the connected apps in that account, then try again.',
  drive_not_ticked: 'The Google Drive box was not ticked on Google’s page. Try again and tick it.',
};

function outcome(q: Record<string, string>): Connected | null {
  if (q.connected) return { ok: true, message: `${providerName(q.connected)} is connected.` };
  if (q.connect_error) return { ok: false, message: PROBLEMS[q.connect_error] ?? 'The account could not be connected. Please try again.' };
  return null;
}

/** Web: leaves this page and comes back to it. Opening a new tab here would be stopped by pop-up blockers. */
export async function connectAccount(provider: 'google_drive' | 'onedrive' | 'dropbox', access: Connection['access']): Promise<Connected | null> {
  if (Platform.OS === 'web') {
    window.location.href = (await startConnect(provider, access, `${window.location.origin}/`)).authorize_url;
    return null;
  }
  const { authorize_url } = await startConnect(provider, access, NATIVE_RETURN);
  const r = await WebBrowser.openAuthSessionAsync(authorize_url, NATIVE_RETURN);
  return r.type === 'success' ? outcome(parseQuery(r.url)) : { ok: false, message: PROBLEMS.denied };
}

/** Web only, on page load: what happened at the provider, if we have just come back from it. */
export function readConnected(): Connected | null {
  if (Platform.OS !== 'web') return null;
  const o = outcome(parseQuery(window.location.href));
  if (o) window.history.replaceState({}, '', window.location.pathname);
  return o;
}
