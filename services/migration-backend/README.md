# Data migration platform: backend

Control-plane API (FastAPI + MongoDB). It stores metadata only: file names, sizes, hashes, decisions
and audit events. File content travels device to device or device to the customer's cloud and never
reaches this service.

## Run

```
pip install -r requirements.txt
export MONGO_URL=mongodb://localhost:27017
export JWT_SECRET=<long random string>        # required in production
export ANTHROPIC_API_KEY=<key>                # only for /api/assistant/ask
uvicorn app.main:app --reload
```

Interactive docs: `http://localhost:8000/docs`.

## Test

```
pytest
```

Tests run against an in-memory MongoDB stand-in (`mongomock-motor`), so they need no database.
Set `TEST_MONGO_URL=mongodb://localhost:27017` to run the same tests on a real one (each test uses its own throwaway database).

## Migration flow

1. `POST /api/auth/register`, then `POST /api/devices` for each device.
2. `POST /api/pairings` on the source, `POST /api/pairings/claim` on the target.
3. `POST /api/jobs`, then `POST /api/jobs/{id}/manifest` in batches of up to 5,000 files (`final: true` on the last).
4. `POST /api/jobs/{id}/analyze` runs duplicate, stale, large, junk and sensitivity checks, then policy.
5. `GET /api/jobs/{id}/plan` to review; `POST /approve` (admins only when restricted files need approval).
6. `POST /start`, then per file: `POST .../chunks` for each chunk, `POST .../complete` with the target's SHA-256.
   After a disconnect, `GET /api/jobs/{id}/resume` lists exactly which chunks each file still needs.
7. `POST /finish` builds the report: `GET /report` (JSON) or `GET /report.html`.
8. `POST /wipe/authorize`, then `POST /wipe/certificate` after the device reports the erase.

## Connecting clouds and servers

`GET /api/providers` says what the Connect screen can offer and whether this server is set up for it.

| Service | How the person connects | Server needs | Notes |
|---|---|---|---|
| Google Drive, OneDrive, Dropbox | Sign in on the provider's page, allow or deny | `*_CLIENT_ID` / `*_CLIENT_SECRET` | Refresh token stored sealed. Dropbox reports no SHA-256, so scans use `hash_missing` (each file is read once). |
| Amazon S3 | `POST /connections/s3/start` returns a CloudFormation template for a role in the customer's own account, limited to one bucket and trusting only this server's account with a per-connection external ID. The customer sends the RoleArn to `.../verify`. | `AWS_ACCOUNT_ID`, plus AWS credentials for this server's own identity (instance role or env) so it can call STS | No keys are shared. Temporary credentials (1 hour) are fetched for each run and never stored. |
| SFTP, WebDAV | `POST /connections/server` with address and login | nothing | Login is checked first, then stored sealed. SFTP pins the server key on first use. Private/loopback addresses are refused unless `ALLOW_PRIVATE_HOSTS=1`. WebDAV needs https and buffers each upload in a temporary file. |
| iCloud Drive | not possible from a server | | Apple has no sign-in for third parties. Planned: the phone/Mac app reads it on the device. |

A scan lists everything it cannot move (Google Docs that are not converted, unreadable files, paths over 1,024 characters) as `left_out`, and the
report repeats it. Access tokens are renewed during a run, reads are retried after a dropped connection, and a full destination stops the
run with a message instead of waiting.

Google Docs, Sheets and Slides can be converted to Word, Excel and PowerPoint during a move (`export_google_native` on scan and relay, off by default, experimental).

None of the Dropbox, S3, SFTP, WebDAV or export code has been run against the real services, only against simulated ones (moto for S3, an in-process SSH server for SFTP, mock servers for the others).

## Copy on the server (background)

`POST /api/jobs/{id}/cloud/relay/background` starts the copy on the server, so it carries on when the app is closed. `GET` same path shows
status (`running`, `paused_quota`, `cancelling`, `cancelled`, `interrupted`, `failed`, `done`, with verified / failed / remaining counts) and `DELETE` stops it after the
current file. It needs saved connections (not one-off tokens), because access tokens last about an hour and each batch fetches fresh ones.
A provider quota pauses the run and it resumes by itself (waits are capped at one hour per pause). When everything is copied the job is finished and the
report is made. If the server restarts, unfinished runs are marked `interrupted` and the person taps Continue; verified files are not copied again.
One server process only, like the audit chain. The older batch endpoint (`/cloud/relay`) still works for scripts.

## Roles

owner, admin, operator, user: run migrations, using the cloud accounts that an owner or admin connected. auditor: read-only, can read moves, reports and the audit log.
Only owner and admin manage users and policy, and approve plans that include restricted files.

Team: `GET /api/org/users`, `PATCH /api/org/users/{id}/role`, `DELETE /api/org/users/{id}` (plus `POST /api/org/users` to add). The owner's role is fixed, nobody changes their own access, only the owner can make or change an admin, and a removed person's sign-in stops at once. All changes are in the audit chain.

## Known limits

- The audit chain is written by one process at a time. Running several API workers needs a MongoDB
  transaction or a single audit-writer service so two events never take the same sequence number.
- Sensitive-file detection by file name is a hint. Content scanning for ID and card numbers runs on the
  device, which reports its result as `device_label`.
- The wipe certificate records that the device app reported an erase; the backend cannot verify the erase itself.
- The Kotlin clients (Android, iOS, desktop, web) are not built yet.

PDF report: GET /api/jobs/{id}/report.pdf renders the HTML report with wkhtmltopdf (install on the server: apt install wkhtmltopdf); returns 503 if missing. Same org scoping as the other report endpoints.

Report sharing (app/routers/sharing.py): admins create a read-only link to one job's report (`POST /api/jobs/{id}/report/share`, 1 to 30 days, default 7), list (`GET .../report/shares`) and revoke (`DELETE .../report/share/{share_id}`). The link (`/api/shared/report/{token}` and `.../pdf`) needs no login, is shown only once at creation, is stored hashed, answers identically for unknown/expired/revoked tokens, is sent with no-store and noindex headers, and every create/view/revoke is in the audit chain. Not done: rate limiting on the public endpoint (tokens are 256-bit random, so guessing is not realistic, but add limits at the proxy), and no Android or web button for it yet.

Share links can require a PIN (default on): 8 random digits generated by the server, shown once, stored as a scrypt hash. The link opens a PIN form; 5 wrong PINs lock the link for good (an attacker holding only the link can therefore lock it, in which case an admin creates a new one). PIN is checked by POST (form field 'pin') on the link and on /pdf. Failures are audited.

Agent: renamed to Bunk. See BUNK_SECURITY_POLICY.md. New controls in code with tests: read-only fixed tool list, untrusted-text cleaning and marking, per-user rate limit (429), audit of limits, public agent card at /.well-known/agent-card.json. Not built: accepting A2A tasks, an MCP server, cloud connectors.

See [GO_LIVE.md](GO_LIVE.md) for the step-by-step setup.

## Deploy on Dokploy
`docker-compose.yml` here runs the backend with its own MongoDB. Create it as a separate Compose application from the one that
serves the coming-soon site (compose path `services/migration-backend/docker-compose.yml`), add a domain for service `backend`
on port 8000, and set the environment values listed at the top of that file. MongoDB has no published port and is not on the shared
network. Back up the `mongo-data` volume, and keep a safe copy of `TOKEN_ENC_KEY`: without it, saved cloud sign-ins cannot be read.
(Written but not yet built or run: the sandbox I used has no Docker daemon.)

## Upload from this device

A job with `source_type: "local"` sends files from the person's phone or computer into a connected cloud or server.

1. The app reads each file in pieces, makes its SHA-256, and posts the manifest (`/jobs/{id}/manifest`). Plan, organize, approve and start work as for any other job.
2. `POST /jobs/{id}/local/begin` with `target_connection_id` and `confirm_server_relay=true` picks the destination.
3. `PUT /jobs/{id}/local/files/{file_id}/chunks/{index}` sends one chunk (raw bytes) in order. Chunk 0 starts the file over; repeating the chunk just stored is harmless.
4. `POST /jobs/{id}/local/files/{file_id}/finish` closes the upload and compares the destination's hash (or the hash of the bytes received) with the SHA-256 the app declared. A mismatch is retried, then marked failed.

Bytes pass through server memory one chunk at a time and are never stored or logged. Upload sessions live in the server process, so a restart makes the app start the current file again from chunk 0. Uploads are not resumable after the app is closed, because the files must be picked again.

## Moves list

`GET /api/moves` lists the workspace's copies (newest first, readable by everyone in the workspace) with files and bytes verified, pending and failed, plus the server copy's status. `POST /api/jobs/{id}/cloud/relay/background/continue` continues a stopped, failed or interrupted copy with the accounts it was started with. "Stop" is checked between files, so it takes effect after the file being copied, not after a whole batch.
