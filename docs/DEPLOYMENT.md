# Deployment

The app splits into a static frontend and an API that launches a real Chromium
for every scan, recording and live pane. That second part drives the topology:

| Part | Host | Why |
| --- | --- | --- |
| `frontend/` (Vite SPA) | Vercel | Static build, no server |
| `backend/` (FastAPI) | Container host (Railway, Fly, Render, Cloud Run…) | Needs Chromium and its shared libraries, a writable disk, and requests longer than a serverless cap |

Running the API on Vercel alone is possible for non-browser features only; see
§3 for the exact limitation.

## Local development (one command)

```bash
./scripts/dev.sh
```

It picks a free port, starts `backend/.venv/bin/python serve.py` on it, waits for
`/api/health` to answer, then starts Vite with `BACKEND_PROXY_URL` pointing at
that port. The SPA keeps calling `/api` on its own origin, so the dev proxy
makes the hop: no `VITE_BACKEND_URL` and no `CORS_ORIGINS` edit are needed.
Ctrl-C stops both processes.

- `API_PORT=8000 ./scripts/dev.sh` pins the API port instead of picking a free one.
- The API log path is printed at startup and kept at
  `${TMPDIR:-/tmp}/appshowcase-dev-api.log`.
- Vite takes 3000 or the next free port and prints the URL to use.
- Settings come from `backend/.env`; the script clears `VITE_BACKEND_URL` so a
  stale value cannot send the SPA to a remote API. Set it yourself only when
  you want that.
- Expect `Refusing job claims: APP_ENV=development with remote MongoDB` in the
  log: a local process deliberately does not consume production jobs.

Manual equivalent, when you want each half in its own terminal:

```bash
cd backend && PORT=8000 .venv/bin/python serve.py
cd frontend && BACKEND_PROXY_URL=http://127.0.0.1:8000 npm start
```

### Demo in a box

```bash
./scripts/demo.sh
```

Seeds a finished six-step sample project (“AppShowcase product tour”), then runs
exactly what `./scripts/dev.sh` runs and opens `/share/demo-appshowcase` in the
browser. Nothing is recorded and no sign-in is needed: the seeder draws its own
screenshots with Pillow, uploads them through the normal storage layer (S3/R2,
or the local fallback), and writes the `published` snapshot the share page reads.

- `backend/.venv/bin/python scripts/seed_demo.py --verify` reads the demo back
  (row, published snapshot, every screenshot) and exits non-zero if a part is
  missing. It writes nothing, so it is safe on any store.
- `/demo` in the running app forwards to the seeded tour, so a visitor can watch
  it without an account.
- `NO_OPEN=1 ./scripts/demo.sh` boots without launching a browser.
- `./scripts/demo.sh --reseed` replaces the demo project without starting the stack.
- `backend/.venv/bin/python scripts/seed_demo.py --remove` deletes it; the uploaded
  images stay in the bucket.
- It writes under the fixed project id `prj_demo_tour`, so re-seeding replaces one
  row rather than piling up projects.
- It refuses to run against what looks like production: `APP_ENV=production`, an
  Atlas/`mongodb.net` `MONGO_URL`, or a non-local `S3_BUCKET`. Point
  `backend/.env` at a local database, or pass `--allow-remote`
  (`ALLOW_DEMO_SEED=1`) when you really mean that store. The refusal names only
  hosts, never credentials.
- Once seeded, the dashboard shows a **Sample tour** card (`GET /api/demo`) that
  opens `/share/<share-id>`; the demo belongs to no account, so it never appears
  in anyone's project list.

## 1. Frontend on Vercel

1. Import the repository and set **Root Directory** to `frontend`.
2. Framework preset **Vite**. Build `npm run build`, output `build` — both are
   pinned in `frontend/vercel.json`, so the dashboard defaults do not matter.
3. Environment variables (Production and Preview):
   - `VITE_BACKEND_URL=https://api.example.com` — the API origin.
     `frontend/src/lib/api.js` appends `/api` itself and strips a pasted
     trailing `/api`, so either form works. Leave it unset only if the SPA and
     API share an origin through a proxy.
   - `VITE_CLERK_PUBLISHABLE_KEY=pk_live_…`
4. Deploy. `frontend/vercel.json` rewrites unmatched paths to `index.html`, so
   deep links such as `/studio`, `/help` and `/share/:id` survive a refresh
   (hashed assets are still served from the static build first).

CLI equivalent:

```bash
npm i -g vercel
cd frontend
vercel link
vercel env add VITE_BACKEND_URL production
vercel env add VITE_CLERK_PUBLISHABLE_KEY production
vercel --prod
```

## 2. API on a container host (recommended)

`backend/Dockerfile` builds on `mcr.microsoft.com/playwright/python:v1.65.0-noble`,
which contains Chromium and every shared library it links against. The pinned
`playwright==1.65.0` in `requirements.txt` and `pyproject.toml` must keep
matching the image tag — bump the three together.

```bash
cd backend
docker build -t appshowcase-api .
docker run --rm -p 8080:8080 --env-file .env appshowcase-api
curl -s localhost:8080/api/health
curl -s localhost:8080/api/ready     # includes the `browser` probe
```

The image's default command is `python serve.py`: it binds IPv4 *and* IPv6 on
`$PORT` and hands both sockets to one uvicorn server. `--host 0.0.0.0` answers
IPv4 only, so a platform that healthchecks the container's private IPv6 address
fails with `connect: connection refused` while the app is perfectly healthy;
`--host ::` is not a fix either, because it is IPv6-only where the kernel sets
`ipv6.bindv6only=1` (macOS). No bind settings are needed.

**One service is enough**: the embedded worker loop runs by default, so that
service processes its own queued recordings. A separate worker is optional — set
`EMBEDDED_WORKER=false` on the API and run `python worker.py` from the same image
in its own service when you want renders and exports off the request path (see
`docs/PRODUCTION.md` §4). Leaving `EMBEDDED_WORKER=false` with no worker service
is the one configuration where everything looks healthy but runs never move.

Health checks: `GET /api/health` for liveness, `GET /api/ready` for Mongo,
storage and the browser. Give the API at least 1 GB of memory; Chromium is the
largest consumer in the process.

Environment: start from `backend/.env.example`. Production minimum:
`APP_ENV=production`, `JWT_SECRET`, `VAULT_MASTER_KEY`,
`CORS_ORIGINS=https://<frontend-domain>`, `MONGO_URL`, `S3_BUCKET` + `AWS_*`
(object storage, never local disk), the `CLERK_*` set with
`CLERK_AUTHORIZED_PARTIES` containing the frontend origin, and
`OPENAI_API_KEY`. Keep `PLAYWRIGHT_SESSION_SECONDS=0` and
`LIVE_RENEW_SECONDS=0` unless you deliberately want the reconnect/replay path
that a capped browser session required.

`PLAYWRIGHT_CHROMIUM_EXECUTABLE` can point at another Chromium build; leave it
empty to use the one in the image.

### Railway

Railway builds with the `Dockerfile` automatically when it finds one, so the
service just needs Root Directory `backend` and the variables from
`backend/.env.example`.

- Listen port: leave `PORT` undeclared. Railway injects `PORT=8080` at runtime
  and healthchecks that same port; `serve.py` reads it and falls back to 8080 when
  it is empty. Only declare `PORT` if you also point the generated domain's
  target port at that value — a mismatch is the usual "Application failed to
  respond".
- Healthcheck path: `/api/health` in Settings → Deploy (Railway's config-as-code
  file is deprecated and stops working on 2026-12-01, so use the dashboard).
- Memory: at least 1 GB. Chromium plus a recording page is the peak consumer; a
  512 MB replica gets OOM-killed mid-run.
- Volume: not needed for recordings or exports — they go to S3. Never point
  `S3_BUCKET` at a local path on a host with an ephemeral disk.
- A `connection refused` healthcheck line while the replica is still booting is
  normal — the check is retried until `Application startup complete`. Repeated
  failures after that are either the port mismatch above or a client that only
  speaks IPv6, which `serve.py` now covers.

## 3. API on Vercel: works without the browser

`backend/app.py` and `backend/pyproject.toml` already target Vercel (Root
Directory `backend`, `[tool.vercel] entrypoint = "app:app"`, `maxDuration` 300
in `backend/vercel.json`). Everything that does not launch a browser — auth,
projects, scripts, AI, exports of existing assets — deploys normally:

```bash
cd backend
vercel link
vercel env add MONGO_URL production
vercel --prod
```

Then set the rest of `backend/.env.example` in Project Settings →
Environment Variables. On Vercel, `app.py` sets `EMBEDDED_WORKER=true` and the
Studio SSE stream claims and runs its job inside the 300 s request.

**Recordings, scans, the live pane and the Settings browser probe do not work
there.** The Python runtime is Amazon Linux 2023: it lacks `libnss3`, `atk`,
`gtk3`, `libgbm`, `libxkbcommon` and the rest of Chromium's dependencies, the
build user has no root to install them, and `/tmp` is the only writable path —
which is why `engine.py` sets `PLAYWRIGHT_BROWSERS_PATH=/tmp/ms-playwright` when
it detects `VERCEL`. A `playwright install chromium` build step leaves a binary
that cannot start, and every browser call fails with "The recording browser is
not available on this server."

Making it work inside Vercel means bringing a serverless Chromium build (the
`@sparticuz/chromium` AL2023 archive), extracting it into `/tmp` on cold start,
and pointing `PLAYWRIGHT_CHROMIUM_EXECUTABLE` at it, with those NSS libraries
on `LD_LIBRARY_PATH` (`engine.py` only prepends `backend/native/lib`). It fits
the 500 MB Python bundle limit but adds cold-start extraction and still ends a
recording at the function duration cap.

## 4. After the first deploy

1. `GET /api/ready` → `browser.ready` true and the Mongo/storage probes green.
2. Settings → *Test recording browser* passes (it launches and closes Chromium).
3. One short recording end to end, then the published share link and a
   password-protected review link. If the run stays `queued`, no worker is
   claiming it: check `EMBEDDED_WORKER` (see §2) and `APP_ENV`.
4. Confirm `CORS_ORIGINS` and `CLERK_AUTHORIZED_PARTIES` name the deployed
   frontend origin exactly — a mismatch shows up as a failed sign-in or a CORS
   error only in production. A missing origin looks like `Response to preflight
   request doesn't pass access control check` / `No 'Access-Control-Allow-Origin'
   header` on a request the backend answers with `400 Disallowed CORS origin`:
   append the origin to `CORS_ORIGINS` (`https://host[:port]`, comma-separated,
   no path or trailing slash) and redeploy. The parsed list is logged at startup
   as `CORS allowlist (from CORS_ORIGINS): [...]` — read it first when debugging.
