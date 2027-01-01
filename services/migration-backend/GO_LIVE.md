# Go live: your part, in order

Everything here is done in a web page you control. Secrets (anything marked SECRET) go only into Dokploy's **Environment** tab. Never paste them in chat or commit them.

**Start with Google's review (section 3).** It takes weeks, and without it only 100 people you list by hand can connect a Google Drive.

Replace `app-api.studentalumni.ai` with your real backend address if it differs.

## 1. Rotate the old database password
The Postgres password for the coming-soon site was pasted in chat earlier. In Dokploy, change it on the database service, update the same value in the site's Environment tab, redeploy the site.

## 2. Create the backend in Dokploy
1. Create Service > **Compose**, repository `kktejas07/databunk`, branch `main`, compose path `services/migration-backend/docker-compose.yml`.
2. Domain: service `backend`, port `8000`, host `app-api.studentalumni.ai`, HTTPS on.
   Keep Dokploy's own Traefik in front with its standard settings, and never publish port 8000 directly. The limit on wrong passwords goes by the caller's address, which Traefik writes in `X-Forwarded-For` in place of anything the caller sent. The server believes that header only from private networks (`FORWARDED_ALLOW_IPS` in the Dockerfile). If you put another proxy in front, such as Cloudflare, set up Traefik to trust that proxy's addresses; otherwise many people look like one caller.
3. Environment tab (SECRET values are random, make them yourself):

| Name | Value |
|---|---|
| `MONGO_PASSWORD` | SECRET, long random |
| `JWT_SECRET` | SECRET, long random (64+ characters) |
| `TOKEN_ENC_KEY` | SECRET, from `python -c "from cryptography.fernet import Fernet as F;print(F.generate_key().decode())"`. **Keep a copy somewhere safe**: without it saved cloud sign-ins cannot be read |
| `OAUTH_REDIRECT_BASE` | `https://app-api.studentalumni.ai` (no slash at the end) |
| `CORS_ORIGINS` | the web app's address, for example `https://app.studentalumni.ai` |
| `APP_RETURN_URLS` | `https://app.studentalumni.ai/,databunk://auth` (the web app's address **with** a slash at the end, then a comma) |

   `APP_RETURN_URLS` must be set before the web app is used: without it nobody can connect a cloud account or sign in with Google.

4. Deploy this server **before** the web app, now and at every update. If the build fails, send me the build log.
5. Check `https://app-api.studentalumni.ai/api/health` answers.

### The web app
The app people sign in to is a second service:
1. Create Service > **Application**, same repository and branch, build type **Dockerfile**, build path `/apps/app`.
2. **Build Time Arguments**: `EXPO_PUBLIC_API_URL=https://app-api.studentalumni.ai` (no `/api`, no slash at the end). It is fixed at build time, so redeploy after changing it.
3. Domain: port `80`, host `app.studentalumni.ai`, HTTPS on.

## 3. Google (Drive and sign-in with Google)
1. Google Cloud Console > create or pick a project > **APIs & Services** > enable **Google Drive API**.
2. **OAuth consent screen**: app name, support email, your email as developer. While in Testing, add every person who will try it under **Test users**. Two things to know while in Testing:
   - At most 100 test users, and each Drive connection **stops after 7 days** and has to be connected again (same account, same access; do not press Disconnect, so stopped moves can continue). That is Google's rule, not a fault.
   - Leaving Testing needs Google's review. Both the read-only and the full Drive permission are **restricted** scopes (Google's strictest level), and because files pass through our server Google also asks for a security assessment by an outside assessor, repeated every 12 months. Google says the review "can potentially take several weeks". See [Restricted scope verification](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification).
3. **Credentials** > Create > **OAuth client ID** > type **Web application**.
4. **Authorised redirect URIs**, add both:
   - `https://app-api.studentalumni.ai/api/oauth/google/callback`
   - `https://app-api.studentalumni.ai/api/auth/google/callback`
5. Send me the **client ID** (not secret). Put the **client secret** into Dokploy as `GOOGLE_CLIENT_SECRET` and the ID as `GOOGLE_CLIENT_ID`, then redeploy.

### 3b. The pages Google asks for
1. In the **coming-soon site** (the compose service from the repository root), Environment tab, set `EXPO_PUBLIC_LEGAL_NAME` (the person or company that runs Databunk) and `EXPO_PUBLIC_LEGAL_CONTACT` (an email address you read), then redeploy. This publishes `/privacy` and `/terms`. Without both values the pages stay unpublished. **Read them first** (`apps/mobile/legal/`), and have a lawyer check them.
2. In the **web app**, add the build argument `EXPO_PUBLIC_SITE_URL` (the coming-soon site's address), so the sign-up form links to them, and `EXPO_PUBLIC_CONTACT` (the same contact address), which the "Forgot your password?" text shows.
3. Then work through [GOOGLE_REVIEW.md](GOOGLE_REVIEW.md): the answers to paste and the script for the video.

## 4. Optional clouds (each needs the same pattern)
- **OneDrive**: Microsoft Entra > App registrations > New, platform Web, redirect `https://app-api.studentalumni.ai/api/oauth/microsoft/callback`, add delegated permissions `Files.Read.All` and `offline_access`, create a client secret. Set `MICROSOFT_CLIENT_ID` and `MICROSOFT_CLIENT_SECRET`.
- **Dropbox**: Dropbox App Console > Create app (scoped access, full Dropbox), redirect `https://app-api.studentalumni.ai/api/oauth/dropbox/callback`, permissions `files.metadata.read`, `files.content.read`, `account_info.read`. Set `DROPBOX_CLIENT_ID` and `DROPBOX_CLIENT_SECRET`.
- **Amazon S3**: set `AWS_ACCOUNT_ID` (the account that runs this server) and give the server an AWS identity (instance role or environment keys) that may call STS AssumeRole.
- **SFTP, WebDAV**: nothing to set up.

## 5. First test: move files between two Google Drives
Use two Google accounts of your own, both listed as test users. The first is only read; the second gets new files.
1. In the first Drive make a small folder: a few files, two files with the same name, one name with a `/` in it, a Google Doc, and one file over 100 MB.
2. Sign in on the web app. Connect the first account with read access and the second with full access. On Google's page, **tick the Google Drive box**.
3. Run the health check on the first Drive.
4. Build a plan from the first to the second. The Google Doc must be listed under "Cannot be moved" unless you chose to convert it.
5. Approve. Close the browser tab during the copy, then come back: it must have carried on.
6. The report must say 0 failed and 0 checksum differences. Open a few files in the second Drive.

If anything fails, send me the message on screen.

## 6. First phone test
Take `databunk-debug-apk` from the latest **Checks** run on GitHub (Actions > Checks > Artifacts) and install it on two Android phones on the same Wi-Fi. Android 8 or newer.
Use copies of files you can afford to lose. Known limits today:
- On Android 13 and newer the app can only see photos and videos, not documents.
- Files arrive in the app's own folder on the new phone. **Uninstalling the app deletes them**, and the photo gallery does not show them.
- Keep both phones on the transfer screen's Wi-Fi network. If the link drops, press the button again; finished parts are not sent twice.

## 7. Not tested anywhere yet
Real Google, Microsoft, Dropbox and AWS accounts, and the Android and iOS apps on phones. Expect a first-run fix or two.
The Docker images, a real MongoDB and a move between two **simulated** Google Drives are tested on every change.

## 8. The invited beta
Only people with an invitation can create a workspace (`SIGNUP` is `invite` unless you change it). You need one too: use the second command in step 3 for your own address.

**Google's limit counts accounts, not people.** A move from one Drive to another uses two Google accounts, so 100 places are about 50 people. Google says the limit covers the project's whole lifetime and cannot be reset, so invite in small groups.

1. Sign in to the server (SSH). `docker ps` shows the exact container names; use them for `DATABASE` (the coming-soon site's Postgres) and `BACKEND` below.
2. Save the waitlist, oldest first:
   `docker exec DATABASE psql -U <user> -d <database> --csv -c "SELECT email FROM waitlist_entries ORDER BY created_at" > waitlist.csv`
3. Write the drafts. **This sends nothing**. Use a new file name each time, so that links you have not sent yet are not overwritten:
   `docker exec -i BACKEND python -m app.beta invite --limit 10 < waitlist.csv > drafts-1.csv`
   For one person: `docker exec BACKEND python -m app.beta invite --again person@example.com > drafts-2.csv`
4. Read the drafts, send them from your own mail server, then delete the files. The drafts hold personal invitation links.
5. When someone replies with their Google accounts, add those under **Test users** at Google and tell them it is done.

Running step 3 again takes the next people on the list. The waitlist page promises "One email when we launch", so an invitation is that one email: do not write to people who do not answer it.

Every second day during the beta: `docker exec BACKEND python -m app.beta reconnect > drafts.csv` (connections that Google ends within two days).
After the first moves: `docker exec BACKEND python -m app.beta feedback > drafts.csv` (people who finished a move, each only once).

**When someone forgets their password:** they write to you from the address they sign in with. Check that it is that address, then `docker exec BACKEND python -m app.beta reset person@example.com > drafts-3.csv` and send the draft to that same address only. The link works once and ends after 24 hours.

**When someone asks to be deleted:** `docker exec BACKEND python -m app.beta forget person@example.com` shows what would go; add `--yes` to delete it. This cannot be undone. Also remove them from the waitlist: `DELETE FROM waitlist_entries WHERE email = 'person@example.com';`
