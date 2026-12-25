# Go live: your part, in order

Everything here is done in a web page you control. Secrets (anything marked SECRET) go only into Dokploy's **Environment** tab. Never paste them in chat or commit them.

Replace `app-api.studentalumni.ai` with your real backend address if it differs.

## 1. Rotate the old database password
The Postgres password for the coming-soon site was pasted in chat earlier. In Dokploy, change it on the database service, update the same value in the site's Environment tab, redeploy the site.

## 2. Create the backend in Dokploy
1. Create Service > **Compose**, repository `kktejas07/databunk`, branch `main`, compose path `services/migration-backend/docker-compose.yml`.
2. Domain: service `backend`, port `8000`, host `app-api.studentalumni.ai`, HTTPS on.
3. Environment tab (SECRET values are random, make them yourself):

| Name | Value |
|---|---|
| `MONGO_PASSWORD` | SECRET, long random |
| `JWT_SECRET` | SECRET, long random (64+ characters) |
| `TOKEN_ENC_KEY` | SECRET, from `python -c "from cryptography.fernet import Fernet as F;print(F.generate_key().decode())"`. **Keep a copy somewhere safe**: without it saved cloud sign-ins cannot be read |
| `OAUTH_REDIRECT_BASE` | `https://app-api.studentalumni.ai` (no slash at the end) |
| `CORS_ORIGINS` | the web app's address, for example `https://app.studentalumni.ai` |
| `APP_RETURN_URLS` | the web app's address and `databunk://auth` |

4. Deploy. If the build fails, send me the build log.
5. Check `https://app-api.studentalumni.ai/api/health` answers.

## 3. Google (Drive and sign-in with Google)
1. Google Cloud Console > create or pick a project > **APIs & Services** > enable **Google Drive API**.
2. **OAuth consent screen**: app name, support email, your email as developer. While in Testing, add every person who will try it under **Test users**. Read-only Drive access is a sensitive scope, so a public launch needs Google's verification later.
3. **Credentials** > Create > **OAuth client ID** > type **Web application**.
4. **Authorised redirect URIs**, add both:
   - `https://app-api.studentalumni.ai/api/oauth/google/callback`
   - `https://app-api.studentalumni.ai/api/auth/google/callback`
5. Send me the **client ID** (not secret). Put the **client secret** into Dokploy as `GOOGLE_CLIENT_SECRET` and the ID as `GOOGLE_CLIENT_ID`, then redeploy.

## 4. Optional clouds (each needs the same pattern)
- **OneDrive**: Microsoft Entra > App registrations > New, platform Web, redirect `https://app-api.studentalumni.ai/api/oauth/microsoft/callback`, add delegated permissions `Files.Read.All` and `offline_access`, create a client secret. Set `MICROSOFT_CLIENT_ID` and `MICROSOFT_CLIENT_SECRET`.
- **Dropbox**: Dropbox App Console > Create app (scoped access, full Dropbox), redirect `https://app-api.studentalumni.ai/api/oauth/dropbox/callback`, permissions `files.metadata.read`, `files.content.read`, `account_info.read`. Set `DROPBOX_CLIENT_ID` and `DROPBOX_CLIENT_SECRET`.
- **Amazon S3**: set `AWS_ACCOUNT_ID` (the account that runs this server) and give the server an AWS identity (instance role or environment keys) that may call STS AssumeRole.
- **SFTP, WebDAV**: nothing to set up.

## 5. First test
Sign in on the web app, press **Connect a service**, choose Google Drive, allow. Then the health check on the drive, then a small move to a second folder. If anything fails, send me the message on screen.

## 6. Not tested anywhere yet
Real Google, Microsoft, Dropbox and AWS accounts; the Docker image; a real MongoDB; the Android and iOS apps on phones. Expect a first-run fix or two.
