# TCL Grid Guard

![CI](https://github.com/RedaAlKhafaji/tcl-ac-automation/actions/workflows/ci.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)

**[العربية (Arabic Quick Guide)](README.ar.md)**

Automatically switch or throttle **TCL inverter air conditioners** when utility grid power drops and transfers to a backup generator—built for regions with unstable electricity grids where running full-load AC trips limited-amperage generators.

Works with **no custom wiring**, **multiple ACs**, **three sensor modes** (Tuya plug, Webhook, or local LAN ping), and a built-in **mobile status dashboard**.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/RedaAlKhafaji/tcl-ac-automation)

---

## Choose Your Setup Path

| Path | Best For | Extra Accounts Needed | Setup Time |
| --- | --- | --- | --- |
| **1. Render + Webhook** | Non-coders skipping Tuya Cloud API setup | Free Render + uptime monitor | ~5 min |
| **2. Render + Tuya Plug** | Existing Tuya smart plug owners | Free Render + Tuya IoT project | ~10 min |
| **3. Docker / Raspberry Pi + LAN Ping** | Self-hosters wanting zero cloud sensor APIs | Just your local PC / Pi / NAS | ~5 min |
| **4. Local Python Wizard (`setup.py`)** | Quick testing on Windows / macOS / Linux | Python 3.10+ only | ~3 min |

---

## How It Works

```text
Grid-Only Power Source (not backed by generator)
  ├── Tuya smart plug    ──(active cache-busting ping)──┐
  ├── Spare phone/Shelly ──(POST /webhook)──────────────┼──▶  TCL Grid Guard  ──(AWS IoT Shadow)──▶  TCL AC #1, #2...
  └── Grid-only plug IP  ──(local TCP LAN ping)─────────┘     (+ mobile dashboard on / & /health)
```

### Engineering Highlights
- **Active Cache-Buster (Tuya mode):** Passive `GET /devices/{id}` can report a plug as `online` long after power cuts out. Every online reading is verified by sending a real `switch_1` command.
- **False-Outage Protection:** Single failed pings are re-checked after `OUTAGE_CONFIRM_DELAY_S` seconds, and Tuya API-side errors (tokens, signatures, clock skew, quotas) are never treated as grid outages.
- **Shadow Verification & Multi-AC Control:** Reads each AC's AWS IoT Thing Shadow before acting and verifies the state applied. On Grid OFF, retries continue even after the initial window so late-booting ACs on generator power still get stopped or throttled.
- **Zero-Hassle Resilience:** Exponential backoff on rejected TCL logins (prevents captcha locks), automatic AWS/Cognito token refresh, HTTP timeouts, watchdog restart thread, and `DRY_RUN=1` safe testing mode.
- **Mobile Status Dashboard (`/`):** View Grid status, `DRY_RUN` badge, live AC shadow state, and use an optional token-protected **Pause / Resume** toggle right from your phone.

---

## Quick Start

### Option A: One-Click Cloud Hosting (Render)
1. Click the **Deploy to Render** button at the top of this README.
2. Fill in the prompted environment variables (leave unused sensor variables blank—for example, leave `TUYA_*` blank when using `SENSOR_MODE=webhook`).
3. Keep `DRY_RUN=1` for your first deploy so commands are logged without touching your AC.
4. Check logs and open your service URL (`/`) to see the status dashboard. Once verified, change `DRY_RUN=0` and redeploy.
5. On free hosting, point an uptime monitor (such as UptimeRobot) at `https://<your-service>/health` so the worker stays awake.

### Option B: Docker / Raspberry Pi / Home Server
```bash
git clone https://github.com/RedaAlKhafaji/tcl-ac-automation.git
cd tcl-ac-automation
python3 setup.py
docker compose up -d
docker compose logs -f
```
Open `http://<your-server-ip>:10000/` for the mobile dashboard.

### Option C: Local Python (Windows, macOS, Linux)
```bash
git clone https://github.com/RedaAlKhafaji/tcl-ac-automation.git
cd tcl-ac-automation
python3 -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python setup.py
python main.py
```
`main.py` automatically loads `.env` without overriding real environment variables.

---

## Setting Up Your Grid Sensor

### Mode 1: `tuya` (Tuya / Smart Life Wi-Fi Plug)
1. Plug a Tuya-compatible Wi-Fi smart plug into a **grid-only** outlet (must lose power during grid outages). Leave it dedicated—active pings keep `switch_1` turned ON.
2. Create a Tuya IoT Platform Cloud Project with Smart Home API access and link your Smart Life / Tuya app account.
3. Copy your **Access ID**, **Access Secret**, your data center's **OpenAPI endpoint** (e.g., `https://openapi.tuyaus.com` for Western America), and the plug's **Device ID**.
4. **API quota tip:** Each online loop uses 2 Tuya requests. At `POLL_INTERVAL_S=120`, that is `2 × (86400 / 120) × 31 = 44,640` calls per 31-day month (plus 2 extra calls when confirming a new outage). Increase `POLL_INTERVAL_S` if your Tuya plan has a tighter limit.

### Mode 2: `webhook` (Zero Tuya API Required)
Set `SENSOR_MODE=webhook` and generate a long `WEBHOOK_SECRET`. Send authenticated updates to `POST /webhook`:

```bash
curl -X POST https://<your-host>/webhook \
  -H "X-Webhook-Secret: <your-secret>" \
  -H "Content-Type: application/json" \
  -d '{"grid": "off"}'
```

Plain-text bodies (`on` / `off`) and `Authorization: Bearer <secret>` also work.

**Easy ideas with zero extra subscriptions:**
- **Spare iPhone on grid-only charger (iOS Shortcuts):** Create two personal automations (*Charger → Is Connected* sends `{"grid": "on"}`; *Is Disconnected* sends `{"grid": "off"}`).
- **Shelly plug / Home Assistant / Node-RED / ESP32:** Trigger `POST /webhook` whenever utility voltage drops or restores.

### Mode 3: `lan_ping` (Local Network Only)
When running on a Raspberry Pi, PC, or NAS on your home Wi-Fi (backed by UPS/generator):
1. Plug a cheap smart plug or spare Wi-Fi router into a **grid-only** outlet and assign it a static local IP on your router.
2. Set `SENSOR_MODE=lan_ping`, `SENSOR_HOST=<static-ip>`, and `SENSOR_PORT=80` (or the open TCP port on that device, such as `6668` on many local Tuya plugs).
3. Zero cloud sensor APIs, zero monthly call limits.

---

## Finding Your TCL AC Details
- **`TCL_EMAIL` / `TCL_PASSWORD`:** Your TCL Home app login credentials.
- **`TCL_DEVICE_IDS`:** One or more AC `thingName` / device IDs separated by commas (for example, `ID1,ID2`). You can inspect the device list returned by TCL's cloud API (or use an existing Home Assistant TCL Home integration / local HTTPS inspection proxy while opening your TCL Home app).
- **Regions:** Defaults target TCL's EU cloud (`eu-central-1`). If your account routes to another region, override `AWS_REGION`, `TCL_LOAD_BALANCE_URL`, and `TCL_IOT_ENDPOINT`.

---

## Configuration Reference

### Core Settings
| Variable | Default | Description |
| --- | --- | --- |
| `SENSOR_MODE` | `tuya` | `tuya`, `webhook`, or `lan_ping` |
| `TCL_EMAIL` | *(required)* | TCL Home email |
| `TCL_PASSWORD` | *(required)* | TCL Home password |
| `TCL_DEVICE_IDS` | *(required)* | Comma-separated TCL AC device IDs (`TCL_DEVICE_ID` also accepted) |
| `SEASON_PRESET` | `winter` | `winter` (Heat 30°C), `summer` (Cool 24°C), or `custom` |
| `GRID_OFF_ACTION` | `off` | `off` shuts AC down; `generator` applies amperage limit |
| `GRID_OFF_GENERATOR_MODE` | `2` | TCL generator level when `GRID_OFF_ACTION=generator` |
| `DRY_RUN` | `0` | `1` logs intended AC commands without publishing |
| `DASHBOARD_TOKEN` | *(empty)* | Set a secret to enable Pause/Resume controls on `/` |

### Optional Sensor & Advanced Overrides
| Variable | Default | Description |
| --- | --- | --- |
| `TUYA_ENDPOINT` | `https://openapi.tuyaus.com` | Match your Tuya IoT data center |
| `TUYA_PING_CODE` | `switch_1` | Smart plug DP code for active ping |
| `WEBHOOK_MAX_AGE_S` | `0` | Expire webhook reading after N seconds (`0` = never) |
| `SENSOR_HOST` / `SENSOR_PORT` | *(empty)* / `80` | Target host/port for `lan_ping` |
| `GRID_ON_WORK_MODE` / `GRID_ON_TEMP` | preset | `0`=Auto, `1`=Cool, `2`=Dry, `3`=Fan, `4`=Heat |
| `GRID_ON_SWING_V` / `GRID_ON_SWING_H` | `1` / `1` | Swing toggles (`1`=on, `0`=off) |
| `GRID_ON_GENERATOR_MODE` / `GRID_ON_TURBO` | `0` / `1` | Grid ON generator release & turbo |
| `GRID_OFF_WORK_MODE` / `GRID_OFF_TEMP` / `GRID_OFF_TURBO` | ON / ON / `0` | Overrides during generator mode |
| `POLL_INTERVAL_S` | `120` | Seconds between loops |
| `OUTAGE_CONFIRM_DELAY_S` | `10` | Delay before confirming a single-ping outage |
| `VERIFY_WINDOW_S` | `900` | Fast reinforcement window (seconds) |
| `RESEND_INTERVAL_S` / `SLOW_RESEND_INTERVAL_S` | `240` / `900` | Reinforcement intervals |
| `STALL_LIMIT_S` | `1200` | Watchdog restart threshold |
| `TCL_TLS_VERIFY` | `1` | Keep `1` so login/token/Cognito TLS stays verified |
| `IOT_TLS_VERIFY` | `0` | Legacy `data.iot.<region>` certificate workaround |

---

## API Endpoints

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` / `HEAD` | `/health` | None | Lightweight JSON health check for Render / UptimeRobot |
| `GET` / `HEAD` | `/` | None | Auto-refreshing mobile status dashboard (masks device IDs) |
| `POST` | `/webhook` | `X-Webhook-Secret` or Bearer | Push `{"grid": "on"}` / `{"grid": "off"}` |
| `POST` | `/control/pause` | `X-Admin-Token`, Bearer, or form | Pause AC commands while monitoring continues |
| `POST` | `/control/resume` | `X-Admin-Token`, Bearer, or form | Resume AC automation immediately |

---

## Troubleshooting & Safety
- **TCL login backoff:** Repeated rejected logins back off exponentially (up to 30 min) to avoid captcha locks. Fix bad credentials in env vars before restarting.
- **TLS note:** Credential/token endpoints (`TCL_TLS_VERIFY=1`) verify TLS certificates by default. Only the legacy AWS IoT data endpoint uses `IOT_TLS_VERIFY=0` where standard CA bundles reject the chain; test `IOT_TLS_VERIFY=1` if your region's chain is updated.
- **Physical safety:** Never rely solely on cloud software for generator overload protection—always use proper physical circuit breakers.

---

## Running Tests
```bash
python -m py_compile main.py setup.py
python -m unittest discover -s tests -v
```

---

## Disclaimer & License
Unofficial community project—not affiliated with or endorsed by TCL or Tuya. Released under the [MIT License](LICENSE).
