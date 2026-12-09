# Databunk — Coming Soon

A production-ready "coming soon" page with a real full stack:

- **Frontend** — React Native app built with [Expo](https://expo.dev). The same code runs on iOS, Android and in the browser.
- **Backend** — Node.js + [Express 5](https://expressjs.com) REST API (TypeScript).
- **Database** — PostgreSQL via [Prisma](https://www.prisma.io). Use the database you created in Dokploy (or any Postgres).
- **Deployment** — `docker-compose.yml` with two services (`api` + `web`) for [Dokploy](https://dokploy.com); the database is a Dokploy-managed service.

The page shows the brand, a launch countdown, a live "people waiting" counter and an
email waitlist. Every signup is stored in PostgreSQL.

<p>
  <img src="docs/screenshot-desktop.png" alt="Databunk coming soon page on desktop" width="620" />
  <img src="docs/screenshot-mobile.png" alt="Databunk coming soon page on mobile" width="210" />
</p>

```
             Browser / phone
              │          │
        page  │          │  /api/*
              ▼          ▼
   ┌──────────────┐  ┌──────────────┐   SQL    ┌──────────────────┐
   │ web (nginx)  │  │ api (Express │ ───────► │ Postgres         │
   │ Expo web     │  │  + Prisma)   │          │ (Dokploy-managed)│
   └──────────────┘  └──────────────┘          └──────────────────┘
```

## Repository layout

```
.
├─ apps/
│  ├─ api/                  # Express + Prisma API
│  │  ├─ prisma/            # schema + SQL migrations
│  │  ├─ src/               # app.ts, index.ts, routes, config
│  │  └─ Dockerfile
│  └─ mobile/               # Expo app (iOS / Android / web)
│     ├─ App.tsx            # the coming-soon page
│     ├─ src/content.ts     # ← all page copy lives here
│     ├─ src/components/    # BrandMark, Countdown, WaitlistForm, WaitingCount
│     ├─ nginx.conf         # serves the web build and proxies /api
│     └─ Dockerfile
├─ docker-compose.yml       # what Dokploy runs (api + web; uses your Postgres)
├─ .env.example
└─ package.json             # convenience scripts
```

## Local development

### Option A — API and app with npm (recommended)

1. **Start PostgreSQL** however you like. Easiest with Docker:

```bash
docker run -d --name databunk-local-db -p 5432:5432 \
  -e POSTGRES_USER=databunk -e POSTGRES_PASSWORD=databunk \
  -e POSTGRES_DB=databunk postgres:16-alpine
```

2. **Start the API**:

```bash
cd apps/api
cp .env.example .env          # DATABASE_URL=postgresql://databunk:databunk@localhost:5432/databunk?schema=public
npm install
npx prisma migrate deploy
npm run dev                   # http://localhost:3000
```

3. **Start the app** in another terminal:

```bash
cd apps/mobile
cp .env.example .env          # EXPO_PUBLIC_API_URL=http://localhost:3000/api
npm install
npm run web                   # http://localhost:8081
# or: npm run ios / npm run android
```

> Running on a real phone? `localhost` points at the phone. Set
> `EXPO_PUBLIC_API_URL` to your machine's LAN IP (e.g. `http://192.168.1.20:3000/api`)
> or to the deployed URL. The API has CORS open by default for this reason.

### Option B — full Docker stack (production-like)

The compose file targets the server: it expects an external `dokploy-network`
and a `DATABASE_URL` reachable from containers. To try it locally:

```bash
docker network create dokploy-network 2>/dev/null || true
# macOS: host.docker.internal reaches a Postgres running on your machine
DATABASE_URL='postgresql://databunk:databunk@host.docker.internal:5432/databunk' \
  docker compose up --build
open http://localhost:8080
```

## API

| Method | Path                   | Description                                                  |
| ------ | ---------------------- | ------------------------------------------------------------ |
| GET    | `/api/health`          | Liveness + database check                                    |
| GET    | `/api/waitlist/stats`  | `{ "count": 42 }`                                            |
| POST   | `/api/waitlist`        | `{ "email": "a@b.com" }` → `201 joined` / `200 already_joined` |

Emails are trimmed, lowercased and unique. The endpoint is rate-limited to 10
attempts per IP per 10 minutes.

Try it:

```bash
curl http://localhost:3000/api/health
curl -X POST http://localhost:3000/api/waitlist \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com"}'
```

## Customising the page

Almost everything is in **`apps/mobile/src/content.ts`**:

```ts
export const content = {
  brand: 'Databunk',
  badge: 'Private beta',
  eyebrow: 'Launching soon',
  headline: 'Something big is coming.',
  headlineAccent: 'big',            // rendered in the accent colour
  description: '...',
  launchDate: '2027-02-01T17:00:00.000Z',  // ISO date, countdown target
  formTitle: 'Get early access',
  inputPlaceholder: 'you@company.com',
  buttonLabel: 'Join waitlist',
  footnote: '...',
  email: 'hello@databunk.com',
  footer: '© 2026 Databunk. All rights reserved.',
};
```

Colours and fonts are in `apps/mobile/src/theme.ts`.

## Environment variables

| Variable              | Where       | Default      | Notes                                                     |
| --------------------- | ----------- | ------------ | --------------------------------------------------------- |
| `DATABASE_URL`        | api         | **required** | Postgres connection string (Dokploy's "Internal Connection") |
| `WEB_PORT`            | compose     | `8080`       | Localhost-only debug port on the VPS                      |
| `CORS_ORIGIN`         | api         | `*`          | Frontend origin(s) allowed to call the API                |
| `TRUST_PROXY`         | api         | `1`          | Needed for correct client IPs behind Traefik              |
| `EXPO_PUBLIC_API_URL` | web build   | `/api`       | Baked in at build time; use the full API URL for split domains |

---

## Deploy on a VPS with Dokploy

### 1. Install Dokploy

On a fresh Ubuntu VPS (2 GB RAM recommended):

```bash
curl -sSL https://dokploy.com/install.sh | sh
```

Open `http://<your-vps-ip>:3000`, create the admin account, then point a DNS
record (e.g. `dokploy.yourdomain.com`) at the VPS if you want HTTPS for the panel.

### 2. Push this repo to GitHub

```bash
git add .
git commit -m "Coming soon page: Expo + Express + Prisma + Postgres"
git branch -M main
git remote add origin https://github.com/kktejas07/databunk.git
git push -u origin main
```

### 3. Create the Postgres database

**Databases → Create Database → PostgreSQL**. Give it a name (e.g. `databunk`).
When it is ready, open it and copy the **Internal Connection** string:

```text
postgresql://databunk-user:<password>@databunk-app-xxxxx:5432/databunk-db
```

That hostname only resolves inside Dokploy's network, which is exactly how the
API reaches it. (Use the external connection only from your laptop.)

### 4. Create the Compose service

1. **Projects → Create Project** (e.g. `databunk`).
2. **Create Service → Docker Compose** — not *Application*, because there is no
   root `Dockerfile`; this repo deploys as a compose stack.
3. **Provider → GitHub**, install the Dokploy GitHub App if prompted, then pick
   `kktejas07/databunk` and branch `main`.
4. **Compose Path**: `docker-compose.yml`.

### 5. Add environment variables

Open the service's **Environment** tab and paste your database URL:

```env
DATABASE_URL=postgresql://databunk-user:<password>@databunk-app-1mnejo:5432/databunk-db
EXPO_PUBLIC_API_URL=https://databunk-api.studentalumni.ai/api
CORS_ORIGIN=https://databunk.studentalumni.ai
WEB_PORT=8080
TRUST_PROXY=1
```

Save. (Never commit the real values.) If the password contains special characters
like `@`, `:`, `/`, `?` or `#`, percent-encode them in the URL.

`EXPO_PUBLIC_API_URL` is compiled into the Expo bundle, so changing it needs a
new deploy (Dokploy rebuilds the image).

### 6. Add your domains

**Domains → Add Domain** twice:

| Domain | Service | Container Port | HTTPS |
| ------ | ------- | -------------- | ----- |
| `databunk.studentalumni.ai` | `web` | `80` | Let's Encrypt |
| `databunk-api.studentalumni.ai` | `api` | `3000` | Let's Encrypt |

Create a DNS `A` record for **both** hostnames at the VPS IP before enabling
HTTPS so the certificates can be issued.

### 7. Deploy

Hit **Deploy**. Dokploy builds the `api` and `web` images, runs
`prisma migrate deploy` against your database and routes both domains through
Traefik. The API joins `dokploy-network`, so it can resolve the database
hostname; the browser loads the Expo web app from `databunk.studentalumni.ai`
and calls the API at `databunk-api.studentalumni.ai/api`.

> If other apps on this Dokploy instance also use service names like `api` or
> `web`, enable **Isolated Deployments** on the Compose service.

Verify:

```bash
curl https://databunk-api.studentalumni.ai/api/health
# {"status":"ok","database":"up","uptimeSeconds":12}

open https://databunk.studentalumni.ai
```

Every push to `main` can redeploy automatically (enable **Auto Deploy** and copy
the webhook URL into GitHub → Settings → Webhooks if you prefer that over the
GitHub App).

## Alternative: two Applications (separate domains)

If you prefer `databunk.studentalumni.ai` (web) and
`databunk-api.studentalumni.ai` (API) as two separate Dokploy services, create
two **Application** services from the same repo instead of the Compose service.

### Frontend Application

| Setting           | Value                                                    |
| ----------------- | -------------------------------------------------------- |
| Build Type        | Dockerfile                                               |
| Build Path        | `/apps/mobile`                                           |
| Dockerfile        | `Dockerfile`                                             |
| Docker Context Path | *(empty — defaults to the Dockerfile's folder)*        |
| Domain port       | `80`                                                     |

Then in **Environment → Build Time Arguments** add:

```env
EXPO_PUBLIC_API_URL=https://databunk-api.studentalumni.ai/api
```

This has to be a **build argument**, not a runtime variable: Expo bakes the API
URL into the static bundle during `expo export`. Changing it requires a redeploy.

### Backend Application

| Setting           | Value                                                    |
| ----------------- | -------------------------------------------------------- |
| Build Type        | Dockerfile                                               |
| Build Path        | `/apps/api`                                              |
| Dockerfile        | `Dockerfile`                                             |
| Docker Context Path | *(empty — defaults to the Dockerfile's folder)*        |
| Domain port       | `3000`                                                   |

Runtime **Environment**:

```env
DATABASE_URL=postgresql://databunk-user:<password>@databunk-app-1mnejo:5432/databunk-db
CORS_ORIGIN=https://databunk.studentalumni.ai
TRUST_PROXY=1
```

The API container runs `prisma migrate deploy` on start. Both Applications are
attached to `dokploy-network` automatically, so the API can resolve the Dokploy
database hostname.

> **Build error: `COPY ... "/package-lock.json": not found`** means the Build
> Path is still `/`. It must be `/apps/mobile` for the frontend and `/apps/api`
> for the backend; each of those folders has its own `package-lock.json`,
> `Dockerfile` and (for the frontend) `nginx.conf`.

### Rebuilding after copy changes

`content.ts` is compiled into the web bundle, so editing copy needs a rebuild:
push to `main` and press **Deploy** (or let auto-deploy do it). The API does not
need rebuilding for copy changes.

---

## Operations

```bash
# logs
docker compose logs -f api
docker compose logs -f web

# psql against the Dokploy database (run on the VPS)
docker run --rm -it --network dokploy-network postgres:16-alpine \
  psql "$DATABASE_URL"

# how many signups?
docker run --rm --network dokploy-network postgres:16-alpine \
  psql "$DATABASE_URL" -c 'select count(*) from waitlist_entries;'

# export the waitlist
docker run --rm --network dokploy-network postgres:16-alpine \
  psql "$DATABASE_URL" \
  -c "copy (select email, created_at from waitlist_entries order by created_at) to stdout with csv header" \
  > waitlist.csv

# apply new migrations after changing prisma/schema.prisma
cd apps/api && npx prisma migrate dev --name my_change
# commit prisma/migrations/, push, redeploy
```

The waitlist lives in your Dokploy Postgres service, not in the compose stack.
Use Dokploy's **Backups** tab on that database for scheduled dumps.

## Troubleshooting

**Build runs out of memory on a small VPS.** Expo's web build is the heavy step.
Use at least 2 GB RAM or add swap:

```bash
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
```

**`DATABASE_URL` is required.** Compose refuses to start without it; set it in
Dokploy's Environment tab (or your local `.env`).

**API can't reach the database.** Use the **Internal Connection** hostname
(`databunk-app-...`), not `localhost` or the external host. Both the API and the
database must be on `dokploy-network`; the compose file declares it, and Dokploy
attaches the database automatically.

**Password causes a connection error.** Special characters like `@`, `:`, `/`,
`?` and `#` must be percent-encoded in `DATABASE_URL`. The easiest fix is to
regenerate the password using letters, numbers, `-` and `_`.

**Site loads but the counter/form fails.** Check
`https://databunk-api.studentalumni.ai/api/health`. If that fails, the `api`
container is unhealthy — look at `docker compose logs api`; the usual cause is a
bad `DATABASE_URL` or a failed migration.

**Browser console shows a CORS error.** `CORS_ORIGIN` must exactly match the
frontend origin (including `https://`, no trailing slash). To allow several,
comma-separate them: `CORS_ORIGIN=https://databunk.studentalumni.ai,https://www.databunk.studentalumni.ai`.

**A migration failed halfway.** Fix the schema, then redeploy. For a disposable
sample database you can also reset the Postgres service in Dokploy (this deletes
signups).

## License

Sample project — use it however you like.

## Also in this repo

| Folder | What it is | How to test |
| --- | --- | --- |
| `brand/` | Databunk.ai logo, favicon and icon files (SVG, PNG, ICO) with the colours and fonts | Open the files |
| `services/migration-backend/` | Python FastAPI backend for the migration product: jobs, policies, audit log, report sharing, cloud-to-cloud copy, and the Bunk agent (MCP and A2A endpoints) | `pip install -r requirements.txt && pytest` (49 tests; they use an in-memory MongoDB stand-in) |
| `engine/kotlin-engine/` | Kotlin transfer engine (encryption, chunking, pairing, scanner), the Android app and the iOS Swift package | See its `README.md` (23 JVM tests). The Android and iOS code has not been built on a device yet |

These are separate from the coming-soon page: `docker-compose.yml` does not build or deploy them, and they do not use the Postgres database.
