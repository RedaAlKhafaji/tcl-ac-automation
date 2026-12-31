# TCL AC Automation

[![CI](https://github.com/RedaAlKhafaji/tcl-ac-automation/actions/workflows/ci.yml/badge.svg)](https://github.com/RedaAlKhafaji/tcl-ac-automation/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)

**[العربية (Arabic Quick Guide)](README.ar.md)**

Automatically switch or throttle **TCL inverter air conditioners** when utility grid power drops and your home moves to a backup generator. Built for regions with unstable grids, where a full-load AC trips a limited-amperage generator.

No custom wiring. Works with **multiple ACs**, **three sensor modes** (Tuya plug, webhook, or local LAN ping) and includes a **mobile status dashboard**.

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/RedaAlKhafaji/tcl-ac-automation)

<p align="center">
  <img src="docs/images/demo.gif" width="300" alt="Dashboard demo: grid drops, both ACs are switched off and verified, grid returns and the ACs come back on">
  &nbsp;&nbsp;
  <img src="docs/images/dashboard.png" width="300" alt="TCL Grid Guard mobile dashboard showing GRID ON and two synced ACs">
</p>
<p align="center"><sub>The phone dashboard during an outage cycle (left) and in normal operation (right). Rendered from the real dashboard code with sample data.</sub></p>

---

## Choose Your Setup Path

| Path | Best For | Extra Accounts Needed | Setup Time |
| --- | --- | --- | --- |
| **1. Render + Webhook** | Non-coders who want to skip Tuya Cloud setup | Free Render + uptime monitor | ~5 min |
| **2. Render + Tuya Plug** | Owners of a Tuya smart plug | Free Render + Tuya IoT project | ~10 min |
| **3. Docker / Raspberry Pi + LAN Ping** | Self-hosters who want no cloud sensor API | A PC / Pi / NAS at home | ~5 min |
| **4. Local Python wizard (`configure.py`)** | Quick testing on Windows / macOS / Linux | Python 3.10+ only | ~3 min |

---

## How It Works

```text
Grid-only power source (NOT backed by the generator)
  ├── Tuya smart plug    ──(active cache-busting ping)──┐
  ├── Spare phone/Shelly ──(POST /webhook)──────────────┼──▶  TCL Grid Guard  ──(AWS IoT Shadow)──▶  TCL AC #1, #2...
  └── Grid-only plug IP  ──(local TCP LAN ping)─────────┘     (+ mobile dashboard on / and /health)
```

### Architecture: the control loop

```mermaid
flowchart TD
    A[Loop tick every POLL_INTERVAL_S<br/>or instantly on webhook / pause] --> B{Read grid sensor}
    B -->|Tuya API error / no answer| U[Grid UNCERTAIN<br/>hold current target]
    B -->|single failed ping| R[Wait OUTAGE_CONFIRM_DELAY_S<br/>and re-check once]
    R -->|still down| OFF[Grid OFF]
    R -->|back up| ON[Grid ON]
    B -->|online| ON
    B -->|offline| OFF
    ON --> T[Set target per AC]
    OFF --> T
    U --> S
    T --> S[Read each AC shadow]
    S --> P{Paused?}
    P -->|yes| H[Hold command]
    P -->|no| M{Shadow matches target?}
    M -->|yes| V[Verified, stop]
    M -->|no| C[Publish desired state<br/>then reinforce:<br/>Grid ON stops after VERIFY_WINDOW_S<br/>Grid OFF keeps retrying]
```

### Engineering Highlights
- **Active Cache-Buster (Tuya mode):** A passive `GET /devices/{id}` can report a plug as `online` for hours after power is gone. Every online reading is confirmed by sending a real `switch_1` command.
- **False-Outage Protection:** A single failed ping is re-checked after `OUTAGE_CONFIRM_DELAY_S` seconds. Tuya API-side errors (tokens, signatures, clock skew, quotas) are never treated as a grid outage.
- **Shadow Verification & Multi-AC Control:** Reads each AC's AWS IoT Thing Shadow before acting and verifies the state was applied. On Grid OFF, retries continue after the first window so an AC that boots late on generator power is still stopped or throttled.
- **Resilience:** Exponential backoff on rejected TCL logins (avoids captcha locks), automatic AWS/Cognito credential refresh, HTTP timeouts, a watchdog that restarts a stalled loop, and a `DRY_RUN=1` safe test mode.
- **Mobile Status Dashboard (`/`):** Grid status, `DRY_RUN` badge, live AC shadow state and an optional token-protected **Pause / Resume** button.

---

## Quick Start

### Option A: One-Click Cloud Hosting (Render)
1. Click **Deploy to Render** above.
2. Fill in the prompted variables. Leave the ones for other sensor modes blank (for example, leave `TUYA_*` blank when `SENSOR_MODE=webhook`). `lan_ping` does not work on Render, because Render cannot see your home network.
3. Keep `DRY_RUN=1` for your first deploy.
4. Follow the [first-run checklist](#first-run-checklist), then set `DRY_RUN=0`.
5. On the free plan, point an uptime monitor (such as UptimeRobot) at `https://<your-service>/health` so the service stays awake.

### Option B: Docker / Raspberry Pi / Home Server
```bash
git clone https://github.com/RedaAlKhafaji/tcl-ac-automation.git
cd tcl-ac-automation
python3 configure.py
docker compose up -d
docker compose logs -f
```
Open `http://<your-server-ip>:10000/` for the dashboard.

### Option C: Local Python (Windows, macOS, Linux)
```bash
git clone https://github.com/RedaAlKhafaji/tcl-ac-automation.git
cd tcl-ac-automation
python3 -m venv .venv
source .venv/bin/activate   # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
python configure.py
python main.py
```
`configure.py` is an interactive wizard that writes your `.env` file. `main.py` loads `.env` automatically and never overrides real environment variables.

---

## First-Run Checklist

1. **Start in dry run.** `DRY_RUN=1` (the wizard's default). Commands are logged, never sent.
2. **Check the logs.** Within one loop (`POLL_INTERVAL_S`, default 2 minutes) you should see:
   - a sensor line: `TUYA SENSOR -> Online: True`, `LAN SENSOR (...) -> Online: True`, or `Webhook received -> grid=ON`
   - one shadow line per AC: `AC 1 SHADOW -> powerSwitch: 1 | workMode: 4 | ...`
   - `[DRY RUN] Would publish to AC 1: {...}` when the AC does not match the target
3. **Test an outage.** Unplug the grid sensor (or send `{"grid": "off"}`). After the re-check you should see `Grid is OFF -> Sending OFF` followed by a `[DRY RUN]` line.
4. **Open the dashboard** at `/` and confirm it shows the right grid state and your AC(s).
5. **Go live.** Set `DRY_RUN=0` and restart (or redeploy on Render). Watch for `Verified ...` lines in the logs.

---

## Setting Up Your Grid Sensor

### Mode 1: `tuya` (Tuya / Smart Life Wi-Fi Plug)
1. Plug a Tuya-compatible Wi-Fi smart plug into a **grid-only** outlet (it must lose power during grid outages). Keep it dedicated, because active pings keep `switch_1` turned ON.
2. Create a Tuya IoT Platform Cloud Project with Smart Home API access and link your Smart Life / Tuya app account.
3. Copy your **Access ID**, **Access Secret**, your data center's **OpenAPI endpoint** (for example `https://openapi.tuyaus.com` for Western America) and the plug's **Device ID**.
4. **API quota tip:** Each online loop uses 2 Tuya requests. At `POLL_INTERVAL_S=120` that is `2 × (86400 / 120) × 31 = 44,640` calls per 31-day month, plus 2 extra calls when confirming a new outage. Increase `POLL_INTERVAL_S` if your Tuya plan is tighter.

### Mode 2: `webhook` (No Tuya API Required)
Set `SENSOR_MODE=webhook` and a long `WEBHOOK_SECRET`. Send authenticated updates to `POST /webhook`:

```bash
curl -X POST https://<your-host>/webhook \
  -H "X-Webhook-Secret: <your-secret>" \
  -H "Content-Type: application/json" \
  -d '{"grid": "off"}'
```

Plain-text bodies (`on` / `off`) and `Authorization: Bearer <secret>` also work.

**Ready-made recipes:**
- [Shelly heartbeat](docs/recipes/shelly.md): a Shelly on a grid-only outlet sends `on` every minute. Silence means the grid is down (`WEBHOOK_STALE_ACTION=off`). About 5 minutes, no wiring.
- [Home Assistant](docs/recipes/home-assistant.md): a REST command plus one automation, using any grid-only plug or voltage sensor you already have.

**Keep the reading fresh.** By default (`WEBHOOK_MAX_AGE_S=0`) the last reading never expires, and the service logs a warning about it at startup. If your sender can go silent (dead phone, Wi-Fi router on grid power), make it repeat its state every few minutes and set `WEBHOOK_MAX_AGE_S` to about 3× that interval. When the reading expires, the grid becomes "uncertain" and the guard holds its current state instead of acting on old data.

**Heartbeat mode.** If your sender sits on grid-only power, it cannot report "off": it just goes silent. Set `WEBHOOK_STALE_ACTION=off` (with a `WEBHOOK_MAX_AGE_S` above 0) so that silence longer than the max age counts as **Grid OFF**. This also applies after a restart if no webhook arrives within the max age. See the [Shelly recipe](docs/recipes/shelly.md).

**Ideas that need no extra subscription:**
- **Spare iPhone on a grid-only charger (iOS Shortcuts):** Two personal automations: *Charger → Is Connected* sends `{"grid": "on"}`, *Is Disconnected* sends `{"grid": "off"}`.
- **Shelly plug / Home Assistant / Node-RED / ESP32:** Call `POST /webhook` whenever utility voltage drops or returns.

### Mode 3: `lan_ping` (Local Network Only)
When running on a Raspberry Pi, PC or NAS at home (with the network on UPS or generator power):
1. Plug a cheap smart plug or spare Wi-Fi router into a **grid-only** outlet and give it a static IP in your router.
2. Set `SENSOR_MODE=lan_ping`, `SENSOR_HOST=<static-ip>` and `SENSOR_PORT=80` (or another open TCP port on that device, such as `6668` on many Tuya plugs).
3. No cloud sensor API and no monthly call limit.

---

## Finding Your TCL AC Details

- **`TCL_EMAIL` / `TCL_PASSWORD`:** your TCL Home app login.
- **Regions:** Defaults target TCL's EU cloud (`eu-central-1`). If your account lives in another region, override `AWS_REGION`, `TCL_LOAD_BALANCE_URL` and `TCL_IOT_ENDPOINT`.

### Find your TCL device ID (`TCL_DEVICE_IDS`)
The device ID is the AC's AWS IoT *thing name*. Use any one of these methods:

1. **TCL Home app.** Open the AC, tap the settings / `⋯` menu and look for *Device information* or *About device*. Some app versions show the device ID there. Copy it exactly (it is case-sensitive).
2. **Home Assistant.** If you use a community TCL Home integration, open *Settings → Devices*, select the AC and copy the device ID from the device details.
3. **HTTPS inspection proxy (advanced).** Run a proxy such as mitmproxy or HTTP Toolkit on your phone, open TCL Home and look for the device list response or for an MQTT topic shaped like `$aws/things/<DEVICE_ID>/shadow/...`.

For several ACs, separate the IDs with commas: `TCL_DEVICE_IDS=ID1,ID2`. On the dashboard they appear as `AC 1`, `AC 2` in the same order, so the IDs are never shown publicly.

**Check it worked:** in dry run, each AC should produce a `SHADOW -> powerSwitch: ...` log line. `Failed to read AC 1 shadow state` with a `ResourceNotFound` error means the ID is wrong.

---

## Configuration Reference

### Core Settings
| Variable | Default | Description |
| --- | --- | --- |
| `SENSOR_MODE` | `tuya` | `tuya`, `webhook` or `lan_ping` |
| `TCL_EMAIL` | *(required)* | TCL Home email |
| `TCL_PASSWORD` | *(required)* | TCL Home password |
| `TCL_DEVICE_IDS` | *(required)* | Comma-separated TCL AC device IDs (`TCL_DEVICE_ID` also accepted) |
| `SEASON_PRESET` | `winter` | `winter` (Heat 30°C), `summer` (Cool 24°C) or `custom` (requires `GRID_ON_WORK_MODE` and `GRID_ON_TEMP`) |
| `GRID_OFF_ACTION` | `off` | `off` shuts the AC down; `generator` applies the amperage limit |
| `GRID_OFF_GENERATOR_MODE` | `2` | TCL generator level when `GRID_OFF_ACTION=generator` |
| `DRY_RUN` | `0` | `1` logs intended AC commands without publishing |
| `DASHBOARD_TOKEN` | *(empty)* | Set a secret to enable Pause/Resume on `/` |

### Required per sensor mode
| Mode | Required variables |
| --- | --- |
| `tuya` | `TUYA_ACCESS_ID`, `TUYA_ACCESS_SECRET`, `TUYA_DEVICE_ID` (+ `TUYA_ENDPOINT` if not Western America) |
| `webhook` | `WEBHOOK_SECRET` (recommended: `WEBHOOK_MAX_AGE_S`; heartbeat senders: `WEBHOOK_STALE_ACTION=off`) |
| `lan_ping` | `SENSOR_HOST` (+ `SENSOR_PORT` if not 80) |

### Optional Sensor & Advanced Overrides
| Variable | Default | Description |
| --- | --- | --- |
| `TUYA_ENDPOINT` | `https://openapi.tuyaus.com` | Match your Tuya IoT data center |
| `TUYA_PING_CODE` | `switch_1` | Smart plug DP code for the active ping |
| `WEBHOOK_MAX_AGE_S` | `0` | Expire a webhook reading after N seconds (`0` = never) |
| `WEBHOOK_STALE_ACTION` | `uncertain` | What an expired reading means: `uncertain` (hold state) or `off` (heartbeat lost = grid OFF; needs `WEBHOOK_MAX_AGE_S` > 0) |
| `SENSOR_HOST` / `SENSOR_PORT` | *(empty)* / `80` | Target host/port for `lan_ping` |
| `GRID_ON_WORK_MODE` / `GRID_ON_TEMP` | preset | `0`=Auto, `1`=Cool, `2`=Dry, `3`=Fan, `4`=Heat |
| `GRID_ON_SWING_V` / `GRID_ON_SWING_H` | `1` / `1` | Swing toggles (`1`=on, `0`=off) |
| `GRID_ON_GENERATOR_MODE` / `GRID_ON_TURBO` | `0` / `1` | Grid ON generator release and turbo |
| `GRID_OFF_WORK_MODE` / `GRID_OFF_TEMP` / `GRID_OFF_TURBO` | ON / ON / `0` | Overrides during generator mode |
| `POLL_INTERVAL_S` | `120` | Seconds between loops |
| `OUTAGE_CONFIRM_DELAY_S` | `10` | Delay before confirming a single-ping outage (`0` disables the re-check) |
| `VERIFY_WINDOW_S` | `900` | Fast reinforcement window (seconds) |
| `RESEND_INTERVAL_S` / `SLOW_RESEND_INTERVAL_S` | `240` / `900` | Reinforcement intervals |
| `STALL_LIMIT_S` | `1200` | Watchdog restart threshold |
| `TCL_TLS_VERIFY` | `1` | Keep `1` so login, token and Cognito TLS stays verified |
| `IOT_TLS_VERIFY` | `0` | Legacy `data.iot.<region>` certificate workaround (see [SECURITY.md](SECURITY.md)) |

---

## API Endpoints

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| `GET` / `HEAD` | `/health` | None | Lightweight JSON health check for Render / UptimeRobot |
| `GET` / `HEAD` | `/` | None | Auto-refreshing mobile dashboard (device IDs masked as `AC 1`, `AC 2`) |
| `POST` | `/webhook` | `X-Webhook-Secret` or Bearer | Push `{"grid": "on"}` / `{"grid": "off"}` |
| `POST` | `/control/pause` | `X-Admin-Token`, Bearer or form | Pause AC commands while monitoring continues |
| `POST` | `/control/resume` | `X-Admin-Token`, Bearer or form | Resume AC automation immediately |

Request bodies are limited to 4 KB (larger ones get `413`). Idle clients are dropped after 15 seconds.

### Exposing it outside your home network
The webhook secret and dashboard token travel in every request. **Only expose the service over HTTPS.**
- **Render** gives you HTTPS automatically.
- **Self-hosted:** keep port `10000` on your LAN, or put it behind an HTTPS reverse proxy (Caddy, Nginx, Cloudflare Tunnel, Tailscale). Never forward port `10000` straight to the internet.
- The read-only dashboard needs no login. It shows whether your grid is on, which can hint whether anyone is home. Keep the URL private if that matters to you.

---

## Troubleshooting

| Log message | What it means | What to do |
| --- | --- | --- |
| `Missing required environment variables: ...` | A required setting is empty | Add the listed variables (see *Required per sensor mode*) |
| `Configuration error: SEASON_PRESET=custom requires ...` | `custom` preset has no mode/temperature | Set `GRID_ON_WORK_MODE` and `GRID_ON_TEMP` |
| `TCL Login Failed: {...}` | TCL refused your email/password | Check credentials in the TCL Home app, then restart |
| `TCL login backing off for Ns ...` | Several rejected logins; waiting to avoid a captcha lock | Fix the credentials; the wait doubles up to 30 min |
| `TCL loadBalance returned no Cognito identity` | Tokens expired or wrong region | Usually self-heals; if it repeats, check `AWS_REGION` / `TCL_LOAD_BALANCE_URL` |
| `Failed to read AC 1 shadow state: ... ResourceNotFound` | Wrong device ID | Re-check `TCL_DEVICE_IDS` ([how to find it](#find-your-tcl-device-id-tcl_device_ids)) |
| `Failed to read AC 1 shadow state: ... SSL` | IoT endpoint certificate check failed | Keep `IOT_TLS_VERIFY=0` (see SECURITY.md) |
| `Tuya API Error (Sensor): ...` | Tuya rejected the status request | Check Access ID/Secret, endpoint region and that the plug is linked to the project |
| `Cache-Buster: Ping rejected by Tuya API (...)` | Token, signature, clock or quota problem | Not treated as an outage. Check your Tuya quota and the server clock |
| `No webhook for over Ns — heartbeat lost, treating grid as OFF.` | Heartbeat mode: the sender went silent | Expected during an outage. If the grid is up, check the sender's script and its internet connection |
| `Grid status uncertain — holding current state.` | No trustworthy sensor reading | Normal briefly; if it persists, check the sensor or the webhook sender |
| `WEBHOOK_MAX_AGE_S=0: the last webhook reading never expires` | Webhook readings never go stale | Make the sender repeat its state and set `WEBHOOK_MAX_AGE_S` |
| `Main loop stalled for Ns — exiting` | Loop hung; watchdog restarted the process | Check earlier errors; the host restarts the service |

### Safety
- Repeated rejected logins back off exponentially (up to 30 min) to avoid TCL captcha locks.
- **Never rely only on cloud software for generator overload protection.** Always use proper physical circuit breakers.

---

## Development

```bash
pip install -r requirements.txt ruff
ruff check .
python -m py_compile main.py configure.py
python -m unittest discover -s tests -v
```

CI runs the same checks on every push and pull request (Python 3.10 – 3.12). See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md) and [CHANGELOG.md](CHANGELOG.md).

---

## Disclaimer & License
Unofficial community project, not affiliated with or endorsed by TCL or Tuya. Released under the [MIT License](LICENSE).
