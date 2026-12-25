import * as Crypto from 'expo-crypto';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { confirmationCode, deriveSessionKey, fromHex, publicKeyBase64, toHex } from './pairCrypto';

async function get(k: string): Promise<string | null> {
  return Platform.OS === 'web' ? window.localStorage.getItem(k) : SecureStore.getItemAsync(k);
}
async function set(k: string, v: string): Promise<void> {
  if (Platform.OS === 'web') window.localStorage.setItem(k, v); else await SecureStore.setItemAsync(k, v);
}

/** The id the server gave this device when it was registered, kept on the device. */
export const thisDeviceId = () => get('databunk.device');
export const rememberDevice = (id: string) => set('databunk.device', id);

/** This device's X25519 private key (32 bytes). It stays on the device. Only the public half is sent to the server. */
async function privateKey(): Promise<Uint8Array> {
  let sk = await get('databunk.device.key');
  if (!sk) { sk = toHex(Crypto.getRandomBytes(32)); await set('databunk.device.key', sk); }
  return fromHex(sk);
}

/** The public key in the form the Kotlin and iOS apps use (base64 of the X.509 encoding), so any two apps can pair. */
export async function devicePublicKey(): Promise<string> { return publicKeyBase64(await privateKey()); }

/** Both devices work out the same session key and the same 6-digit number to compare. */
export async function pairedSession(peerPublicKey: string, pairingId: string): Promise<{ sessionKey: Uint8Array; number: string }> {
  const sessionKey = deriveSessionKey(await privateKey(), peerPublicKey, pairingId);
  const c = confirmationCode(sessionKey);
  return { sessionKey, number: `${c.slice(0, 3)} ${c.slice(3)}` };
}

export function thisPlatform(): 'android' | 'ios' | 'windows' | 'macos' | 'linux' {
  if (Platform.OS === 'android' || Platform.OS === 'ios') return Platform.OS;
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent : '';
  return /Windows/i.test(ua) ? 'windows' : /Mac/i.test(ua) ? 'macos' : 'linux';
}
