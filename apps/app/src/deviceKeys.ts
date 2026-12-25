import * as Crypto from 'expo-crypto';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';
import { x25519 } from '@noble/curves/ed25519.js';
import { sha256 } from '@noble/hashes/sha2.js';

const hex = (b: Uint8Array) => Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
const unhex = (h: string) => Uint8Array.from(h.match(/../g) ?? [], (x) => parseInt(x, 16));

async function get(k: string): Promise<string | null> {
  return Platform.OS === 'web' ? window.localStorage.getItem(k) : SecureStore.getItemAsync(k);
}
async function set(k: string, v: string): Promise<void> {
  if (Platform.OS === 'web') window.localStorage.setItem(k, v); else await SecureStore.setItemAsync(k, v);
}

/** The id the server gave this device when it was registered, kept on the device. */
export const thisDeviceId = () => get('databunk.device');
export const rememberDevice = (id: string) => set('databunk.device', id);

/** This device's X25519 key pair. The private key never leaves the device. Only the public key is sent to the server. */
export async function devicePublicKey(): Promise<string> {
  let sk = await get('databunk.device.key');
  if (!sk) { sk = hex(Crypto.getRandomBytes(32)); await set('databunk.device.key', sk); }
  return hex(x25519.getPublicKey(unhex(sk)));
}

/** A 6-digit number both devices work out from the two public keys. If the numbers match, nobody in between swapped a key. */
export function verificationNumber(a: string, b: string): string {
  const [x, y] = [a, b].sort();
  const d = sha256(new TextEncoder().encode(`databunk-pair:${x}:${y}`));
  const n = ((d[0] << 24) | (d[1] << 16) | (d[2] << 8) | d[3]) >>> 0;
  const s = String(n % 1_000_000).padStart(6, '0');
  return `${s.slice(0, 3)} ${s.slice(3)}`;
}

export function thisPlatform(): 'android' | 'ios' | 'windows' | 'macos' | 'linux' {
  if (Platform.OS === 'android' || Platform.OS === 'ios') return Platform.OS;
  const ua = typeof navigator !== 'undefined' ? navigator.userAgent : '';
  return /Windows/i.test(ua) ? 'windows' : /Mac/i.test(ua) ? 'macos' : 'linux';
}
