# Databunk.ai app (React Native, Expo)

One codebase for Android, iOS and web. It talks to the FastAPI backend in `services/migration-backend`.
The coming-soon page in `apps/mobile` is separate and untouched.

## What is here now
- Sign in or create a workspace.
- Connect Google Drive or OneDrive (the provider's own sign-in page opens; the app never sees the password).
- Drive health check: duplicates, same-name files, idle files by age, file types, and how much a migration could skip.

Not built yet: choosing the layout and skip options and approving a plan, transfer progress, report and sharing,
phone-to-phone pairing. The backend already has the endpoints for the plan steps.

## Run it
```
cd apps/app
npm install
EXPO_PUBLIC_API_URL=https://your-api npx expo start --web     # or --android / --ios
npm run typecheck
```

## Backend settings needed for cloud sign-in (server environment, never in the repo)
| Variable | What |
|---|---|
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | OAuth client of type "Web application" |
| `MICROSOFT_CLIENT_ID`, `MICROSOFT_CLIENT_SECRET` | App registration (work and personal accounts) |
| `OAUTH_REDIRECT_BASE` | Public address of the API, e.g. `https://databunk-api.studentalumni.ai` |
| `TOKEN_ENC_KEY` | Key that encrypts saved refresh tokens: `python -c "from cryptography.fernet import Fernet as F;print(F.generate_key().decode())"` |
| `CORS_ORIGINS` | Web origins allowed to call the API, comma separated (web build only) |
| `APP_RETURN_URL` | Optional: where to send people after sign-in (for example the app's address) |

Redirect addresses to register with the providers: `<OAUTH_REDIRECT_BASE>/api/oauth/google/callback` and `<OAUTH_REDIRECT_BASE>/api/oauth/microsoft/callback`.

## Not covered by tests yet
Checked in a browser against the real backend with a simulated Google and Drive. Not run on a phone, and not against real Google or Microsoft.
Phone-to-phone transfer (USB, Wi-Fi Direct) will need native code; the Kotlin engine in `engine/` is the plan for that.
