import { readFileSync } from 'node:fs';
import { publicKeyBase64, deriveSessionKey, confirmationCode, fromHex, toHex } from '../src/pairCrypto.ts';
const v = JSON.parse(readFileSync(new URL('../../../engine/kotlin-engine/ios/TestVectors/vectors.json', import.meta.url), 'utf8'));
const a = fromHex(v.priv_a_raw_hex), b = fromHex(v.priv_b_raw_hex);
const ok = (n, c) => { console.log(c ? 'PASS' : 'FAIL', n); if (!c) process.exitCode = 1; };
ok('public key A matches the Kotlin engine', publicKeyBase64(a) === v.pub_a_spki_base64);
ok('public key B matches the Kotlin engine', publicKeyBase64(b) === v.pub_b_spki_base64);
const ka = deriveSessionKey(a, v.pub_b_spki_base64, v.pairing_id), kb = deriveSessionKey(b, v.pub_a_spki_base64, v.pairing_id);
ok('session key A matches the Kotlin engine', toHex(ka) === v.session_key_hex);
ok('session key B matches the Kotlin engine', toHex(kb) === v.session_key_hex);
ok('confirmation code matches (' + confirmationCode(ka) + ')', confirmationCode(ka) === v.confirmation_code);
try { deriveSessionKey(a, 'AAAA', v.pairing_id); ok('bad key refused', false); } catch { ok('bad key refused', true); }
