# Recipe: Shelly heartbeat on a grid-only outlet

**Time:** about 5 minutes. **You need:** a Shelly Gen2 or newer device (Plus, Pro, Mini, Plug S, Gen3, Gen4). Gen1 devices cannot run scripts.

## How it works
The Shelly is plugged into an outlet that is **only** powered by the grid (not the generator).
- Grid up → the Shelly sends `{"grid": "on"}` to Grid Guard every 60 seconds.
- Grid down → the Shelly loses power and goes silent.
- After `WEBHOOK_MAX_AGE_S` seconds of silence, Grid Guard treats the grid as **OFF** and switches or throttles your ACs.
- Grid back → the Shelly boots, sends `on` right away, and the ACs return to normal.

No wiring and no Tuya account.

## 1. Configure Grid Guard
In Render (or your `.env`):

```env
SENSOR_MODE=webhook
WEBHOOK_SECRET=<long random secret>
WEBHOOK_MAX_AGE_S=180
WEBHOOK_STALE_ACTION=off
POLL_INTERVAL_S=30
```

- `WEBHOOK_MAX_AGE_S=180` is 3× the heartbeat, so one or two lost messages never count as an outage.
- `POLL_INTERVAL_S=30` makes Grid Guard notice the silence quickly. Webhook mode has no API quota, so a short interval is fine.
- Worst-case reaction time is about `WEBHOOK_MAX_AGE_S + POLL_INTERVAL_S` (3.5 minutes with these values). Lower both if your generator needs a faster response, but keep `WEBHOOK_MAX_AGE_S` at least 2× the heartbeat.

## 2. Add the script to the Shelly
1. Open the Shelly's web page (its local IP) or the Shelly app → device → **Scripts** → **Create script**.
2. Name it `grid-guard`, paste the contents of [`shelly-heartbeat.js`](shelly-heartbeat.js).
3. Edit the two lines at the top:
   - `url`: your service address ending in `/webhook`, for example `https://my-grid-guard.onrender.com/webhook`
   - `secret`: the same value as `WEBHOOK_SECRET`
4. **Save**, then **Start**.
5. Turn on **Run on startup** for the script. This step is essential: without it the heartbeat stops after the first outage.

## 3. Check it works
- The script console should show no `Grid Guard:` errors.
- Grid Guard logs show `Webhook received -> grid=ON` every minute, and the dashboard shows **GRID ON**.
- Test with `DRY_RUN=1`: unplug the Shelly. Within about 3.5 minutes the logs show `heartbeat lost, treating grid as OFF` and a `[DRY RUN] Would publish ...` line. Plug it back in and the grid returns to ON.

## Things to know
- **Internet outages look like grid outages.** If your router or internet drops while the grid is up, the heartbeat stops too and the ACs are switched off or throttled. That is the safe direction for a generator. They return to normal as soon as messages arrive again.
- **Router on grid power only?** That's fine for this recipe. The Shelly and router lose power together, and silence still means OFF.
- **Use HTTPS.** The secret is sent in every request. Render's URL is already HTTPS. If you self-host, see *Exposing it outside your home network* in the README.
