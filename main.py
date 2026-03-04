import os
import json
import sqlite3
import httpx
from datetime import datetime
from fastapi import FastAPI, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

app = FastAPI()

# Allow HTML file to call this API from anywhere
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── CONFIG (set these in Railway Environment Variables) ──
CLIENT_ID     = os.environ.get("STRAVA_CLIENT_ID", "148366")
CLIENT_SECRET = os.environ.get("STRAVA_CLIENT_SECRET", "YOUR_SECRET_HERE")
ATHLETE_ID    = int(os.environ.get("STRAVA_ATHLETE_ID", "15942487"))
VERIFY_TOKEN  = os.environ.get("STRAVA_VERIFY_TOKEN", "kaspars_verdens_webhook_2026")
DB_PATH       = os.environ.get("DB_PATH", "activities.db")

# ── DATABASE SETUP ──
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS activities (
            id INTEGER PRIMARY KEY,
            strava_id INTEGER UNIQUE,
            date TEXT,
            name TEXT,
            type TEXT,
            dist_m REAL,
            moving_sec INTEGER,
            avg_hr REAL,
            max_hr REAL,
            elev_m REAL,
            calories REAL,
            avg_speed REAL,
            created_at TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS tokens (
            athlete_id INTEGER PRIMARY KEY,
            access_token TEXT,
            refresh_token TEXT,
            expires_at INTEGER
        )
    """)
    conn.commit()
    conn.close()

init_db()

# ── TOKEN MANAGEMENT ──
def get_token():
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM tokens WHERE athlete_id = ?", (ATHLETE_ID,)
    ).fetchone()
    conn.close()
    return dict(row) if row else None

def save_token(access_token, refresh_token, expires_at):
    conn = get_db()
    conn.execute("""
        INSERT OR REPLACE INTO tokens (athlete_id, access_token, refresh_token, expires_at)
        VALUES (?, ?, ?, ?)
    """, (ATHLETE_ID, access_token, refresh_token, expires_at))
    conn.commit()
    conn.close()

async def get_valid_token():
    token = get_token()
    if not token:
        return None

    # Refresh if expired
    if token["expires_at"] < datetime.now().timestamp():
        async with httpx.AsyncClient() as client:
            r = await client.post("https://www.strava.com/oauth/token", data={
                "client_id": CLIENT_ID,
                "client_secret": CLIENT_SECRET,
                "grant_type": "refresh_token",
                "refresh_token": token["refresh_token"],
            })
            if r.status_code == 200:
                data = r.json()
                save_token(data["access_token"], data["refresh_token"], data["expires_at"])
                return data["access_token"]
            return None

    return token["access_token"]

# ── SAVE ACTIVITY TO DB ──
def save_activity(a: dict):
    conn = get_db()
    try:
        conn.execute("""
            INSERT OR REPLACE INTO activities
            (strava_id, date, name, type, dist_m, moving_sec, avg_hr, max_hr, elev_m, calories, avg_speed, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            a.get("id"),
            a.get("start_date_local", "")[:10],
            a.get("name", ""),
            a.get("type", ""),
            a.get("distance", 0),
            a.get("moving_time", 0),
            a.get("average_heartrate") or 0,
            a.get("max_heartrate") or 0,
            a.get("total_elevation_gain") or 0,
            a.get("calories") or 0,
            a.get("average_speed") or 0,
            datetime.now().isoformat(),
        ))
        conn.commit()
    except Exception as e:
        print(f"Error saving activity {a.get('id')}: {e}")
    finally:
        conn.close()

# ── ROUTES ──

@app.get("/")
def root():
    return {"status": "ok", "service": "Kaspars Strava Sync", "athlete": ATHLETE_ID}

# Strava webhook verification (GET)
@app.get("/webhook")
def webhook_verify(
    hub_mode: str = None,
    hub_verify_token: str = None,
    hub_challenge: str = None,
):
    if hub_mode == "subscribe" and hub_verify_token == VERIFY_TOKEN:
        return {"hub.challenge": hub_challenge}
    raise HTTPException(status_code=403, detail="Invalid verify token")

# Strava webhook events (POST)
@app.post("/webhook")
async def webhook_event(request: Request):
    data = await request.json()
    print(f"Webhook event: {data}")

    # Only process activity creates/updates for our athlete
    if (data.get("object_type") == "activity" and
        data.get("owner_id") == ATHLETE_ID and
        data.get("aspect_type") in ("create", "update")):

        activity_id = data.get("object_id")
        access_token = await get_valid_token()

        if access_token:
            async with httpx.AsyncClient() as client:
                r = await client.get(
                    f"https://www.strava.com/api/v3/activities/{activity_id}",
                    headers={"Authorization": f"Bearer {access_token}"}
                )
                if r.status_code == 200:
                    save_activity(r.json())
                    print(f"Saved activity {activity_id}")

    return {"status": "ok"}

# OAuth callback — Strava redirects here after user authorizes
@app.get("/auth/callback")
async def auth_callback(code: str, scope: str = ""):
    async with httpx.AsyncClient() as client:
        r = await client.post("https://www.strava.com/oauth/token", data={
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "code": code,
            "grant_type": "authorization_code",
        })
        if r.status_code == 200:
            data = r.json()
            save_token(
                data["access_token"],
                data["refresh_token"],
                data["expires_at"]
            )
            # Sync last 100 activities immediately after auth
            access_token = data["access_token"]
            await sync_all_activities(access_token, pages=5)
            return {"status": "authorized", "athlete": data.get("athlete", {}).get("firstname", "")}
        raise HTTPException(status_code=400, detail=f"OAuth error: {r.text}")

async def sync_all_activities(access_token: str, pages: int = 10):
    async with httpx.AsyncClient() as client:
        for page in range(1, pages + 1):
            r = await client.get(
                "https://www.strava.com/api/v3/athlete/activities",
                headers={"Authorization": f"Bearer {access_token}"},
                params={"per_page": 200, "page": page}
            )
            if r.status_code != 200:
                break
            acts = r.json()
            if not acts:
                break
            for a in acts:
                save_activity(a)
            print(f"Synced page {page}: {len(acts)} activities")

# Manual sync trigger
@app.post("/sync")
async def manual_sync():
    access_token = await get_valid_token()
    if not access_token:
        raise HTTPException(status_code=401, detail="Not authorized. Visit /auth/login first.")
    await sync_all_activities(access_token, pages=10)
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
    conn.close()
    return {"status": "ok", "total_activities": count}

# Auth login redirect
@app.get("/auth/login")
def auth_login():
    url = (
        f"https://www.strava.com/oauth/authorize"
        f"?client_id={CLIENT_ID}"
        f"&redirect_uri=https://YOUR_RAILWAY_URL/auth/callback"
        f"&response_type=code"
        f"&scope=activity:read_all"
    )
    from fastapi.responses import RedirectResponse
    return RedirectResponse(url)

# ── ACTIVITIES API (called by HTML) ──
@app.get("/activities")
def get_activities(limit: int = 1700):
    conn = get_db()
    rows = conn.execute("""
        SELECT strava_id as id, date, name, type, dist_m, moving_sec,
               avg_hr, max_hr, elev_m, calories, avg_speed
        FROM activities
        ORDER BY date DESC
        LIMIT ?
    """, (limit,)).fetchall()
    conn.close()

    activities = []
    for r in rows:
        a = dict(r)
        # Add pace_sec_km
        a["pace_sec_km"] = round(1000 / a["avg_speed"]) if a.get("avg_speed", 0) > 0 else 0
        activities.append(a)

    return {"activities": activities, "count": len(activities)}

@app.get("/status")
def status():
    conn = get_db()
    count = conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
    latest = conn.execute("SELECT date, type FROM activities ORDER BY date DESC LIMIT 1").fetchone()
    has_token = conn.execute("SELECT COUNT(*) FROM tokens WHERE athlete_id = ?", (ATHLETE_ID,)).fetchone()[0]
    conn.close()
    return {
        "activities": count,
        "latest": dict(latest) if latest else None,
        "authorized": bool(has_token),
        "athlete_id": ATHLETE_ID,
    }
