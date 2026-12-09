# Databunk — Coming Soon

A production-ready "coming soon" page with a real full stack:

- **Frontend** — React Native app built with [Expo](https://expo.dev). The same code runs on iOS, Android and in the browser.
- **Backend** — Node.js + [Express 5](https://expressjs.com) REST API (TypeScript).
- **Database** — PostgreSQL 16 via [Prisma](https://www.prisma.io).
- **Deployment** — one `docker-compose.yml` built for [Dokploy](https://dokploy.com) on a VPS.

The page shows the brand, a launch countdown, a live "people waiting" counter and an
email waitlist. Every signup is stored in PostgreSQL.

<p>
  <img src="docs/screenshot-desktop.png" alt="Databunk coming soon page on desktop" width="620" />
  <img src="docs/screenshot-mobile.png" alt="Databunk coming soon page on mobile" width="210" />
</p>

```
Browser / phone
      │
      ▼
┌──────────────┐   /api/*    ┌──────────────┐   SQL    ┌──────────────┐
│  web (nginx) │ ──────────► │  api (Express│ ───────► │  db (Postgres│
│  Expo web    │             │  + Prisma)   │          │  16)         │
└──────────────┘             └──────────────┘          └──────────────┘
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
├─ docker-compose.yml       # what Dokploy runs (db + api + web)
├─ .env.example
└─ package.json             # convenience scripts
```

## Local development

### Option A — everything in Docker (closest to production)

```bash
cp .env.example .env          # then edit POSTGRES_PASSWORD
docker compose up --build
open http://localhost:8080
```

The API runs migrations automatically on boot. The waitlist is stored in the
`db-data` Docker volume.

### Option B — run the API and app separately (fast iteration)

1. **Start PostgreSQL** (any local instance works), then:

```bash
cd apps/api
cp .env.example .env          # point DATABASE_URL at your local Postgres
npm install
npx prisma migrate deploy
npm run dev                   # http://localhost:3000
```

2. **Start the app** in another terminal:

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

| Variable            | Where        | Default        | Notes                                            |
| ------------------- | ------------ | -------------- | ------------------------------------------------ |
| `POSTGRES_USER`     | db / compose | `databunk`     |                                                  |
| `POSTGRES_PASSWORD` | db / compose | **required**   | Keep it URL-safe; it is embedded in `DATABASE_URL` |
| `POSTGRES_DB`       | db / compose | `databunk`     |                                                  |
| `WEB_PORT`          | compose      | `8080`         | Localhost-only debug port on the VPS             |
| `CORS_ORIGIN`       | api          | `*`            | Comma-separated origins, or `*`                  |
| `TRUST_PROXY`       | api          | `1`            | Needed for correct client IPs behind Traefik     |
| `EXPO_PUBLIC_API_URL` | web build  | `/api`         | Baked in at build time                           |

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

### 3. Create the service in Dokploy

1. **Projects → Create Project** (e.g. `databunk`).
2. **Create Service → Compose**.
3. **Provider → GitHub**, install the Dokploy GitHub App if prompted, then pick
   `kktejas07/databunk` and branch `main`.
4. **Compose Path**: `docker-compose.yml`.

### 4. Add environment variables

Open the service's **Environment** tab and paste:

```env
POSTGRES_USER=databunk
POSTGRES_DB=databunk
POSTGRES_PASSWORD=<a long random password>
WEB_PORT=8080
CORS_ORIGIN=*
TRUST_PROXY=1
```

Save. (Never commit the real `.env`.)

### 5. Add your domain

**Domains → Add Domain**:

- **Domain**: `databunk.com` (or `www.databunk.com`)
- **Service**: `web`
- **Container Port**: `80`
- **HTTPS**: on, certificate provider **Let's Encrypt**

Point the domain's DNS `A` record at the VPS IP first so the certificate can be issued.

### 6. Deploy

Hit **Deploy**. Dokploy builds the images, starts Postgres, runs
`prisma migrate deploy` and serves the site through its Traefik reverse proxy.

Verify:

```bash
curl https://databunk.com/api/health
# {"status":"ok","database":"up","uptimeSeconds":12}
```

Every push to `main` can redeploy automatically (enable **Auto Deploy** and copy
the webhook URL into GitHub → Settings → Webhooks if you prefer that over the
GitHub App).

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

# open a psql shell
docker compose exec db psql -U databunk -d databunk

# how many signups?
docker compose exec db psql -U databunk -d databunk \
  -c 'select count(*) from waitlist_entries;'

# export the waitlist
docker compose exec db psql -U databunk -d databunk \
  -c "copy (select email, created_at from waitlist_entries order by created_at) to stdout with csv header" \
  > waitlist.csv

# apply new migrations after changing prisma/schema.prisma
cd apps/api && npx prisma migrate dev --name my_change
# commit prisma/migrations/, push, redeploy
```

Database data lives in the `db-data` Docker volume and survives redeploys.
`docker compose down -v` deletes it.

## Troubleshooting

**Build runs out of memory on a small VPS.** Expo's web build is the heavy step.
Use at least 2 GB RAM or add swap:

```bash
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
```

**`POSTGRES_PASSWORD` is required.** Compose refuses to start without it; set it
in Dokploy's Environment tab (or your local `.env`).

**Password causes a connection error.** Special characters like `@`, `:`, `/`
must be percent-encoded in `DATABASE_URL`. The easiest fix is a password made of
letters, numbers, `-` and `_`.

**Site loads but the counter/form fails.** Check `https://your-domain/api/health`.
If that fails, the `api` container is unhealthy — look at `docker compose logs api`;
the usual cause is a bad `DATABASE_URL` or a failed migration.

**A migration failed halfway.** Fix the schema, then redeploy. For a disposable
sample database you can also wipe the volume and start over (this deletes signups).

## License

Sample project — use it however you like.
