# iPhone side

UNVERIFIED: there is no Swift toolchain, Mac or Xcode in the build sandbox, so none of the Swift here has been compiled or run.
What IS verified: the protocol itself. `TestVectors/vectors.json` was produced by the tested Kotlin engine, and
`python3 TestVectors/verify_vectors.py` rebuilds every value from the written spec using an independent library (21 checks pass).
`Tests/MigrationCoreTests/VectorTests.swift` asserts the Swift code produces the same values. On a Mac, run `swift test` first:
if it passes, an iPhone and an Android phone can talk to each other.

## What is here
- `Sources/MigrationCore`: wire format, AES-256-GCM (CryptoKit), X25519 + HKDF session key, confirmation code, Sender (port of the Kotlin one), TCP link (Network.framework).
- `App/PhotoScanner.swift`: Photos-library scan and hashing.
- `Receiver.swift`, `TcpServer.swift`, `ApiClient.swift` (URLSession, pairing, scan upload, plan, finish, share with PIN, Keychain helper), `App/FlowView.swift` (SwiftUI screens, same flow as Android).
- Still missing: the transfer step in the screen only shows a TODO (starting Sender or TcpServer+Receiver), Keychain is not yet used for the private key, MultipeerConnectivity, background handling, file-picker scanning, and cloud upload for the 30+ GB iPhone-to-cloud case.

## Protocol (all integers big endian)
- Key pair: X25519. Backend carries `base64(30 2a 30 05 06 03 2b 65 6e 03 21 00 || 32 raw public key bytes)`.
- Session key = HKDF-SHA256(ikm = X25519 shared secret, salt = 32 zero bytes, info = UTF-8 `axiss-migration-v1|<pairingId>|<keyA>|<keyB>`, 32 bytes), where keyA and keyB are the two base64 public keys sorted bytewise.
- Confirmation code = first 4 bytes of SHA-256(`axiss-confirm-v1` || sessionKey) as unsigned int, mod 1,000,000, 6 digits with leading zeros.
- Seal: AES-256-GCM, random 12-byte nonce, 16-byte tag; stored as nonce || ciphertext || tag. AAD for a chunk = str("chunk") str(fileId) i32(index); for file details = str("meta") str(fileId).
- Primitives: u8; i32; i64; bytes = i32 length + data; str = bytes of UTF-8.
- Frames, sender to receiver: 1 FileStart = str(fileId) bytes(sealed file details); 2 Chunk = str(fileId) i32(index) str(sha256 hex of plain chunk) bytes(sealed chunk); 3 FileEnd = str(fileId). File details plaintext = i64(size) str(path).
- Replies: 1 Ack; 2 Reject = str(reason) u8(retryable); 3 FileResult = u8(0 verified, 1 retry, 2 failed).
- On the link each message is i32(length) followed by the frame or reply; refuse lengths over 64 MB + 4 KB.

## What iOS can and cannot do (the reason this is a smaller product than on Android)
- No whole-storage access. Each app sees only its own sandbox. We can read the Photos library (PhotoKit) and files the user picks in the Files picker. We cannot read other apps' data, messages, or app files.
- "Optimize iPhone Storage": many originals live only in iCloud. Reading them downloads them first, which needs network, time and free space.
- Limited background time. A transfer of tens of GB must keep the app in the foreground with the screen on, or use a background URLSession (works for uploads to cloud, not for the phone-to-phone link). Plan for resume (already built) rather than uninterrupted runs.
- Phone-to-phone: iOS has no Wi-Fi Direct. Use MultipeerConnectivity or a shared Wi-Fi network (the TCP link works over LAN) and a Local Network permission prompt (NSLocalNetworkUsageDescription, NSBonjourServices).
- iPhone to cloud (the 30+ GB case) does not use this engine: use the cloud provider's resumable upload from the app, with the same backend job, manifest and audit. The Google Drive limit of 750 GB per day and Apple's Photos permissions still apply.
- Distribution: needs an Apple developer account and App Store review; an app that moves user data off the device needs a privacy label and clear permission text.
