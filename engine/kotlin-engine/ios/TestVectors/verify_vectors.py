"""Rebuilds every value in vectors.json from the written spec using an independent library (cryptography),
not the Kotlin code. If this passes, the spec in ios/PROTOCOL.md is complete enough to implement on another platform."""
import base64, hashlib, json, struct, sys
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

v = json.load(open(sys.argv[1] if len(sys.argv) > 1 else "vectors.json"))
H = bytes.fromhex
SPKI = H("302a300506032b656e032100")  # 12-byte prefix before the 32 raw public key bytes
ok = 0
def eq(name, got, want):
    global ok
    assert got == want, f"{name}\n got  {got}\n want {want}"; ok += 1; print("ok  ", name)

# keys: backend carries base64(SPKI prefix + raw public key)
ka, kb = X25519PrivateKey.from_private_bytes(H(v["priv_a_raw_hex"])), X25519PrivateKey.from_private_bytes(H(v["priv_b_raw_hex"]))
pa, pb = ka.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw), kb.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
eq("public key A (base64 SPKI)", base64.b64encode(SPKI + pa).decode(), v["pub_a_spki_base64"])
eq("public key B (base64 SPKI)", base64.b64encode(SPKI + pb).decode(), v["pub_b_spki_base64"])

# session key: X25519 shared secret -> HKDF-SHA256(salt = 32 zero bytes, info = context, 32 bytes)
shared = ka.exchange(X25519PublicKey.from_public_bytes(pb))
eq("both sides agree on the shared secret", shared, kb.exchange(X25519PublicKey.from_public_bytes(pa)))
sk = sorted([v["pub_a_spki_base64"], v["pub_b_spki_base64"]])
info = f"axiss-migration-v1|{v['pairing_id']}|{sk[0]}|{sk[1]}".encode()
key = HKDF(algorithm=hashes.SHA256(), length=32, salt=bytes(32), info=info).derive(shared)
eq("session key", key.hex(), v["session_key_hex"])

# confirmation code: first 4 bytes of SHA-256("axiss-confirm-v1" + key), big endian, mod 1,000,000, 6 digits
d = hashlib.sha256(b"axiss-confirm-v1" + key).digest()
eq("confirmation code", str(int.from_bytes(d[:4], "big") % 1_000_000).zfill(6), v["confirmation_code"])

# helpers matching the wire format: i32 big endian; string/bytes = i32 length + bytes
i32 = lambda n: struct.pack(">i", n)
s = lambda t: i32(len(t.encode())) + t.encode()
b = lambda x: i32(len(x)) + x

# AAD
eq("chunk aad", (s("chunk") + s(v["chunk_file_id"]) + i32(int(v["chunk_index"]))).hex(), v["chunk_aad_hex"])
eq("meta aad", (s("meta") + s(v["chunk_file_id"])).hex(), v["meta_aad_hex"])

# AES-256-GCM sealed = nonce(12) || ciphertext || tag(16)
aes = AESGCM(key)
sealed = H(v["chunk_sealed_hex"])
eq("chunk sealed layout", sealed[:12].hex(), v["nonce_hex"])
eq("chunk decrypts to plaintext", aes.decrypt(sealed[:12], sealed[12:], H(v["chunk_aad_hex"])).hex(), v["chunk_plain_hex"])
eq("chunk re-encrypts identically", (H(v["nonce_hex"]) + aes.encrypt(H(v["nonce_hex"]), H(v["chunk_plain_hex"]), H(v["chunk_aad_hex"]))).hex(), v["chunk_sealed_hex"])
eq("chunk plaintext sha256", hashlib.sha256(H(v["chunk_plain_hex"])).hexdigest(), v["chunk_plain_sha256"])
ms = H(v["meta_sealed_hex"])
eq("meta decrypts", aes.decrypt(ms[:12], ms[12:], H(v["meta_aad_hex"])).hex(), v["meta_plain_hex"])
eq("meta plaintext = i64 size + string path", (struct.pack(">q", 123456789012) + s("/DCIM/IMG_0001.jpg")).hex(), v["meta_plain_hex"])

# frames (sender -> receiver): type byte, then fields
eq("frame FileStart", (b"\x01" + s("f0") + b(ms)).hex(), v["frame_file_start"])
eq("frame Chunk", (b"\x02" + s("f0") + i32(3) + s(v["chunk_plain_sha256"]) + b(sealed)).hex(), v["frame_chunk"])
eq("frame FileEnd", (b"\x03" + s("f0")).hex(), v["frame_file_end"])
# replies (receiver -> sender)
eq("reply Ack", b"\x01".hex(), v["reply_ack"])
eq("reply Reject", (b"\x02" + s("chunk hash mismatch") + b"\x01").hex(), v["reply_reject_retryable"])
for name, code in (("verified", 0), ("retry", 1), ("failed", 2)):
    eq(f"reply FileResult {name}", (b"\x03" + bytes([code])).hex(), v[f"reply_result_{name}"])
print(f"\nALL {ok} CHECKS PASSED")
