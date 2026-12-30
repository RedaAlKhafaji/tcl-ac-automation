# TCL Grid Guard: Review of the Private Script vs. the Public Project

Reviewed: December 2026. Scope: the original single-file private script and the public `tcl-ac-automation` repo (commit `b95a68c`, plus the fixes in this change set).

## Verdict

**Ready to publish and submit, once the Tuya keys are rotated (see C1).**

The public project is a careful generalization of the private script. Every safety behavior that made the original reliable survived. The hardcoded secrets are gone. Configuration, docs, tests and CI are at a level reviewers expect from a serious open-source project. The findings below were mostly about polish, safe defaults and docs. All critical, high and medium items are fixed or have a clear action for you.

The control logic and its timings are unchanged.

---

## 1. Side-by-side comparison

| Area | Original private script | Public project |
| --- | --- | --- |
| Secrets | Tuya Access ID, Secret and Device ID hardcoded as fallbacks | Env vars / `.env` only, nothing hardcoded |
| AC device | One hardcoded ID (`AC1`) | `TCL_DEVICE_IDS`, any number of ACs, each with its own controller |
| Grid sensor | Tuya plug only | `tuya`, `webhook` (phone, Shelly, Home Assistant), `lan_ping` |
| Grid ON state | Fixed: Heat 30°C, swing, turbo | `winter` / `summer` / `custom` presets plus per-field overrides |
| Grid OFF action | Power off only | `off`, or `generator` (keep running with an amperage limit) |
| Region | EU endpoints hardcoded | `AWS_REGION`, `TCL_LOAD_BALANCE_URL`, `TCL_IOT_ENDPOINT`, `TUYA_ENDPOINT` |
| Timings | Constants in code | Same defaults, overridable, with minimums |
| HTTP server | `/` health only | `/health`, mobile dashboard `/`, `/webhook`, `/control/pause` and `/control/resume` |
| Safe testing | None | `DRY_RUN=1` |
| Manual override | None | Token-protected pause / resume |
| Setup | Edit code, set Render env | Setup wizard, `.env.example`, Render blueprint, Docker, Compose |
| Loop wake-up | Fixed sleep | Sleep, or wake instantly on webhook / pause |
| Docs | Comments | English README, Arabic guide, contributing guide |
| Tests / CI | None | 29 unit tests, lint, CI on Python 3.10–3.12 |
| TLS warnings | Disabled globally | Disabled only when a TLS check is actually off |

## 2. Safety behavior parity

Every protection from the original was traced into `main.py`:

| Original behavior | Public location | Kept? |
| --- | --- | --- |
| Active cache-buster: confirm "online" with a real `switch_1` command | `probe_tuya_plug` (code configurable via `TUYA_PING_CODE`) | Yes |
| Re-check once before acting on a single failed ping | `read_grid_status`, Tuya **and** the new LAN mode | Yes (setting `OUTAGE_CONFIRM_DELAY_S=0` now disables the re-check; documented) |
| Tuya API errors never read as an outage | `TUYA_API_ERROR_CODES` / `_HINTS`, `_is_tuya_api_failure` | Yes, identical lists |
| Uncertain grid holds the current state, verification continues | Main loop + `ACController.reconcile` | Yes |
| Read the shadow before every command | `reconcile` | Yes |
| Grid ON: reinforce for 15 min, then respect manual changes | `verify_window_s` | Yes |
| Grid OFF: keep retrying forever (late-booting AC on generator) | `reconcile` | Yes, also for generator mode |
| Hold resends while the AC is silent, with a slow fallback | `RESEND_INTERVAL_S` / `SLOW_RESEND_INTERVAL_S` | Yes |
| Release `generatorMode` when the grid returns | `is_ac_in_target_state` | Yes (configurable) |
| `powerSwitch` sent as an integer | `grid_off_state` | Yes |
| Exponential backoff on rejected logins (captcha lock) | `TCLCloud._login` | Yes |
| Re-login when loadBalance rejects tokens | `TCLCloud.connect` | Yes |
| Credential refresh ≤ 50 min, retry once on IoT failure | `connect`, `_call_iot` | Yes |
| Timeouts on every outbound request, incl. `tuya_connector` | `HTTP_TIMEOUT`, `TimeoutSession`, `AWS_CLIENT_OPTIONS` | Yes |
| Watchdog exits when the loop stalls | `run_watchdog` | Yes |
| Tokens removed from logs | `_loggable` | Yes |
| TLS verified for login / token / Cognito; off only for legacy IoT | `TCL_TLS_VERIFY`, `IOT_TLS_VERIFY` | Yes |

---

## 3. Findings

Severity: **Critical** = could cause real harm now. **High** = likely to bite users. **Medium** = quality or safety-in-depth. **Low** = polish.

### Critical

**C1. Tuya credentials hardcoded in the original script** — *Action needed by you*
The private script contains a real Tuya Access ID, Access Secret and Device ID as fallbacks.
- **Public repo:** clean. The whole git history (all branches, every commit) was searched for the Access ID, Secret, Tuya Device ID and the TCL AC ID from the original. **None were found.** The only real email in history is the commit author address (see L1). `.gitignore` blocks `.env` and `.env.*`, with `.env.example` allowed.
- **But:** you pasted the script, keys included, into this chat. Treat the keys as exposed and rotate them:
  1. Go to [iot.tuya.com](https://iot.tuya.com) → **Cloud → Development** → your project → **Overview**.
  2. Reset the **Access Secret** if the console offers it. If not, create a new cloud project, link your Smart Life account to it, then delete the old project.
  3. Update `TUYA_ACCESS_ID` / `TUYA_ACCESS_SECRET` on Render (or in `.env`) and redeploy.
  4. Remove the hardcoded fallbacks from your private copy, or replace it with the public version.
- Note: this scan covers the repo history in this workspace. If your GitHub repo has extra branches or forks, check them with `git log --all -S"<old access id>"` before going public. If a secret ever turns up, rotate it first. Rewriting history (`git filter-repo --replace-text`) is optional and only useful after rotation, because forks and caches keep old copies.

### High

**H1. `custom` preset was an exact copy of `winter`** — *Fixed*
Choosing `custom` without overrides silently heated to 30°C. It now refuses to start unless `GRID_ON_WORK_MODE` and `GRID_ON_TEMP` are set, and `GRID_ON_WORK_MODE` must be 0–4. The wizard already asks for both values.

**H2. Webhook readings never expire by default** — *Mitigated*
With `WEBHOOK_MAX_AGE_S=0`, a sender that goes silent (phone battery dead, or a router on grid power that cannot pass the "off" message) leaves the last reading active forever. The default stays `0` so existing setups keep working. The service now logs a clear warning at startup, and the README explains how to set a heartbeat and a max age.

**H3. Secrets travel in plain HTTP when self-hosted** — *Documented*
The webhook secret and dashboard token are sent with every request. Render adds HTTPS, but Docker / Pi users could forward port 10000 directly. The README and SECURITY.md now say: keep it on the LAN, or put it behind an HTTPS reverse proxy or tunnel.

### Medium

**M1. Wizard named `setup.py`** — *Fixed*. Renamed to `configure.py`. `pip`, IDEs and packaging tools treat `setup.py` as a package installer. All docs, CI and the Arabic guide are updated.

**M2. No security headers on dashboard and API** — *Fixed*. `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and a strict CSP are on every response, including the pause/resume redirect. Nothing visible changes.

**M3. No timeout for idle HTTP clients** — *Fixed*. A slow or idle client could hold a server thread forever. The handler now drops it after 15 s.

**M4. Oversized body returned 400** — *Fixed*. It now returns `413 Payload Too Large`. Invalid lengths still return 400.

**M5. Bad config crashed with a stack trace** — *Fixed*. It now exits with `Configuration error: ...`.

**M6. Render blueprint was incomplete** — *Fixed*. It now includes `TUYA_PING_CODE`, `WEBHOOK_MAX_AGE_S`, `GRID_ON_WORK_MODE`, `GRID_ON_TEMP` and a header comment listing what each mode needs. It also notes that `lan_ping` cannot work on Render.

**M7. Newcomer docs gaps** — *Fixed*. Added: device ID walkthrough, first-run checklist, "required per mode" table, troubleshooting table of real log messages, architecture diagram.

**M8. Test coverage of the HTTP layer and sensors** — *Fixed*. Tests went from 9 to 29: webhook auth and body limits, pause/resume (JSON and form), disabled endpoints, security headers, Tuya re-check paths, API errors treated as "uncertain", LAN re-check, config validation.

### Low

**L1. Personal Gmail address in commit metadata** — *Left alone, optional*. Commit `b95a68c` is authored with a personal Gmail address. That is normal on GitHub, but if you prefer privacy, enable *Settings → Emails → Keep my email address private* and use the `@users.noreply.github.com` address for future commits. Rewriting the existing commit is not worth it.

**L2. CI only ran on `main`, no lint** — *Fixed*. CI now runs on every push and PR, adds a `ruff` job and tests Python 3.10, 3.11 and 3.12. The README badge links to this workflow.

**L3. Public read-only dashboard shows grid state** — *Left by design*. It is meant to be opened quickly from a phone. It never shows device IDs, emails or tokens. The README notes that grid state can hint at whether anyone is home.

**L4. Every webhook wakes the loop instantly** — *Left alone*. Each call triggers a shadow read per AC. The endpoint is authenticated, so only the owner can trigger it.

**L5. MD5 password hashing at login** — *Left alone*. This is what TCL's API requires. It always goes over verified TLS. Documented in SECURITY.md.

**L6. `IOT_TLS_VERIFY=0` by default** — *Documented*. The reason and the exact exposure are explained in SECURITY.md.

**L7. Workspace-only files** — *Check before pushing*. The `plan/` folder holds this review's planning note. It is not part of the project, so you can delete it before publishing.

---

## 4. What was verified

- `ruff check .` passes. `py_compile` passes for `main.py` and `configure.py`.
- 32 / 32 unit tests pass (29 at review time, 3 added with heartbeat mode).
- Startup smoke test: webhook mode in dry run starts, logs the max-age warning, and `/health` returns all security headers. A bad `custom` preset exits with a clean error.
- **Not verified:** nothing was run against a real TCL account, AC or Tuya plug. The first live check is yours: follow the README's first-run checklist.

## 5. Suggestions for the Claude open-source application

- Lead with the problem (grid outages, generators tripping) and the cache-buster insight. It is the most original part.
- Link this review, the CI badge and the test count. They show the project is maintained with care.
- Already added after this review: dashboard screenshot and demo GIF, Shelly and Home Assistant recipes, `WEBHOOK_STALE_ACTION=off` heartbeat mode. Next idea: a reverse-proxy example for self-hosters.
