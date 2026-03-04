# Kaspars Strava Sync Server

FastAPI serveris kas saņem Strava webhook notikumus un saglabā aktivitātes.

## Setup soli pa solim

### 1. GitHub repo

1. Ej uz github.com → "New repository"
2. Nosaukums: `strava-sync`
3. Public vai Private — abi der
4. Augšupielādē šos 4 failus: `main.py`, `requirements.txt`, `Procfile`, `README.md`

### 2. Railway setup

1. Ej uz [railway.app](https://railway.app) → "Login with GitHub"
2. "New Project" → "Deploy from GitHub repo" → izvēlies `strava-sync`
3. Railway automātiski pamanīs Procfile un palaiž serveri
4. Pēc deploy → "Settings" → "Domains" → "Generate Domain"
5. Tev iedos URL kā `https://strava-sync-production-xxxx.railway.app`

### 3. Railway Environment Variables

Railway panelī → "Variables" → pievieno šos:

```
STRAVA_CLIENT_ID=148366
STRAVA_CLIENT_SECRET=<tava_secret_no_dev.strava.com>
STRAVA_ATHLETE_ID=15942487
STRAVA_VERIFY_TOKEN=kaspars_verdens_webhook_2026
DB_PATH=/data/activities.db
```

> ⚠️ CLIENT_SECRET nekad neliec kodā vai GitHub!

### 4. Strava app callback URL

Ej uz [dev.strava.com/settings/api](https://www.strava.com/settings/api):
- **Authorization Callback Domain**: `strava-sync-production-xxxx.railway.app` (tavs Railway URL bez https://)

### 5. Autorizācija (pirmo reizi)

Atver pārlūkā:
```
https://strava-sync-production-xxxx.railway.app/auth/login
```
(nomainot URL uz savu Railway URL)

Strava palūgs atļauju → apstiprina → serveris automātiski ielādēs visas aktivitātes.

### 6. Webhook reģistrācija

Ej uz [strava-webhook-tester.vercel.app](https://strava-webhook-tester.vercel.app) vai palaid šo curl komandu (vai lūdz Claude palīdzēt):

```bash
curl -X POST https://www.strava.com/api/v3/push_subscriptions \
  -F client_id=148366 \
  -F client_secret=YOUR_SECRET \
  -F callback_url=https://strava-sync-production-xxxx.railway.app/webhook \
  -F verify_token=kaspars_verdens_webhook_2026
```

### 7. HTML faila atjaunošana

Pievieno HTML failam šo konstanti:
```javascript
const STRAVA_API = 'https://strava-sync-production-xxxx.railway.app';
```

Tad "Sync Strava" poga nolasīs jaunākās aktivitātes no servera.

## API endpoints

- `GET /` — status
- `GET /status` — aktivitāšu skaits, pēdējā aktivitāte
- `GET /activities` — visas aktivitātes (JSON)
- `POST /sync` — manuāla sinhronizācija
- `GET /auth/login` — OAuth autorizācija
- `GET /webhook` — Strava verification
- `POST /webhook` — jaunu aktivitāšu saņemšana
