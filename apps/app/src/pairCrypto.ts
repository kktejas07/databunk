// Pairing cryptography. This must give exactly the same results as the Kotlin engine and the iOS package
// (engine/kotlin-engine/ios/TestVectors/vectors.json), or two devices running different apps would never agree on a key.
import { x25519 } from '@noble/curves/ed25519.js';
import { hkdf } from '@noble/hashes/hkdf.js';
import { sha256 } from '@noble/hashes/sha2.js';

const te = new TextEncoder();
// What goes to the backend is base64(X.509 SubjectPublicKeyInfo) = this 12-byte prefix + the 32 raw public key bytes.
const SPKI_X25519_PREFIX = Uint8Array.from([0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x6e, 0x03, 0x21, 0x00]);

export const toHex = (b: Uint8Array) => Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
export const fromHex = (h: string) => Uint8Array.from(h.match(/../g) ?? [], (x) => parseInt(x, 16));

function b64(bytes: Uint8Array): string {
  let s = ''; for (const x of bytes) s += String.fromCharCode(x);
  return btoa(s);
}
function unb64(s: string): Uint8Array {
  const bin = atob(s); return Uint8Array.from(bin, (c) => c.charCodeAt(0));
}

export function publicKeyBase64(privateKey: Uint8Array): string {
  return b64(Uint8Array.from([...SPKI_X25519_PREFIX, ...x25519.getPublicKey(privateKey)]));
}

/** X25519 shared secret, then HKDF-SHA256 (zero salt of 32 bytes) over a context that both sides build the same way. */
export function deriveSessionKey(privateKey: Uint8Array, peerPublicKeyBase64: string, pairingId: string): Uint8Array {
  const spki = unb64(peerPublicKeyBase64);
  if (spki.length !== 44 || SPKI_X25519_PREFIX.some((x, i) => spki[i] !== x)) throw new Error('The other device sent a key that is not valid');
  const shared = x25519.getSharedSecret(privateKey, spki.slice(12));
  const keys = [publicKeyBase64(privateKey), peerPublicKeyBase64].sort();   // base64 text is ASCII, so this is the same order as the Kotlin and Swift code
  const info = te.encode(`axiss-migration-v1|${pairingId}|${keys[0]}|${keys[1]}`);
  return hkdf(sha256, shared, new Uint8Array(32), info, 32);
}

/** Six digits both people compare on screen before anything is sent. */
export function confirmationCode(sessionKey: Uint8Array): string {
  const d = sha256(Uint8Array.from([...te.encode('axiss-confirm-v1'), ...sessionKey]));
  const n = ((d[0] * 2 ** 24) + (d[1] << 16) + (d[2] << 8) + d[3]) % 1_000_000;
  return String(n).padStart(6, '0');
}
