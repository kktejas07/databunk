# Migration engine (Kotlin)

Phase 1 transfer engine: chunked, resumable, encrypted, hash-verified. File content goes device to device; the backend only gets metadata.

- `src/commonMain`: engine (stdlib only). Wire format, `Sender`, `Receiver`, interfaces for backend, storage, hashing, crypto.
- `src/jvmMain`: SHA-256, AES-256-GCM, X25519 + HKDF session key, file source/sink with path-traversal protection.
- `src/jvmMain/.../TcpTransport.kt`: length-prefixed TCP link (`TcpPeer`, `TcpPeerServer`) that Wi-Fi Direct, LAN and USB tethering all use.
- `src/androidMain`: `WifiDirectLink` (discovery, connect). **Written but never compiled or run.**
- `src/jvmTest`: 20 tests (plain main runner). `src/jvmE2E`: runs the engine against the real Python backend.
- `e2e/`: server.py (backend + in-memory MongoDB stand-in), setup.py, verify.py.

Verified here: compiled with Kotlin 2.0.21 via `tools/ktc.sh`; 16/20 tests pass; end-to-end run against the backend with a cable drop and a corrupted chunk: all planned files byte-identical, backend `completed`, audit chain intact.

Not done: Gradle build (files are unbuilt), Android/iOS code, Android app UI, foreground service, permission prompts, and any real-phone test of Wi-Fi Direct; USB (OTG) transport, Ktor control-plane client (test client uses java.net.http), X25519 needs Android 13+ (older needs BouncyCastle/libsodium), backend not run on real MongoDB, key exchange is not yet wired to the pairing API.

## Android app (`android-app/`)
UNVERIFIED: written but never built or run. Gradle project, manifest (permissions, dataSync foreground service), `HttpControlPlane` (HttpURLConnection + org.json), `TransferService`, and a plain Compose screen. Open `android-app/` in Android Studio, fix version mismatches, and test on two phones.
Known shortcuts: the old phone types the new phone's address (the job id is now found automatically); whole-storage scanning/manifest creation on the phone is not written; no Wi-Fi Direct wiring in the UI yet; the receiver is not tied to the paired device.

Update: `Manifest.kt` + `JvmScan.kt` add the phone-side scanner (walk, hash, batched upload; symlinks never followed). Tested on JVM and end to end (scan, upload, analyse, transfer, verify). The Android version of the upload call and the screen button to start a scan are written but unverified.

Update: pairing through the backend is done and tested end to end (`Pairing.kt`, `PairingFlow.kt`): X25519 keys relayed by the backend, same session key on both phones, plus a 6-digit confirmation code both people compare before sending. Backend gained `GET /api/pairings/{id}` (27 tests). The app screen still has the manual key field; replace it with this flow. Android pairing client is unverified. The backend relays the public keys, so a compromised backend could swap them; the confirmation code is what catches that, so the UI must make users compare it.

Update: `MainActivity.kt` now has the full screen flow (sign in, old/new phone, pairing code, confirmation-number check, scan, plan review, approve, transfer). UNVERIFIED: never compiled or run. Shared engine code was re-compiled and all 23 tests still pass. Still manual: the old phone types the new phone's IP address and the new phone types the job id; Wi-Fi Direct discovery/connect (`WifiDirectLink`) is not hooked into the screen; the plan review shows only a one-line summary.

Update: plan review screen now lists counts per decision/flag with example files (read-only; the backend has no per-file override yet). UNVERIFIED on Android. Approving plans with restricted files needs an admin account.

Update: after a transfer the old phone can finish the job and share the audit report: 1/7/30-day link, PIN on by default (server-generated 8 digits, shown once, link locks after 5 wrong tries); only the link goes into the Android share sheet, the PIN stays on screen. UNVERIFIED on Android; the backend side is tested (29 tests).

Update: the Android app builds and passes Android lint. Fixed by reading and lint, still not run on a phone: pairing on Android 12 and older (BouncyCastle), the scan stopping at `Android/data`, a crash starting the transfer on Android 8 and 9, losing the pairing when the phone is turned, and buttons under the status bar on Android 15. First phone test: `services/migration-backend/GO_LIVE.md`, section 6.

iOS: see `ios/README.md`. Swift package and tests written but never compiled; the protocol is verified by shared test vectors (`ios/TestVectors`, `verify_vectors.py` passes 21/21 using an independent Python implementation). `SessionKeyPair.fromRawPrivateKey` and `SPKI_X25519_PREFIX` were added to the Kotlin engine for this.

Update: the new phone no longer asks for a job id. After the numbers match it waits, checks the backend every 2 seconds for an approved job aimed at its own device (`pickIncomingJob`, 3 JVM tests, 26 total), and starts receiving as soon as the old phone approves. UNVERIFIED on Android: the screen change and `listJobs()` were never compiled or run.
