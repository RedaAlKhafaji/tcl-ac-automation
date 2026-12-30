import hashlib
import hmac
import html
import json
import logging
import os
import socket
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import boto3
import requests
import urllib3
from botocore import UNSIGNED
from botocore.config import Config

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

MODE_NAMES = {0: "Auto", 1: "Cool", 2: "Dry", 3: "Fan", 4: "Heat"}
SEASON_PRESETS = {
    "winter": {"workMode": 4, "targetTemperature": 30, "verticalDirection": 1, "horizontalDirection": 1, "turbo": 1},
    "summer": {"workMode": 1, "targetTemperature": 24, "verticalDirection": 1, "horizontalDirection": 1, "turbo": 1},
    # custom has no mode or temperature of its own: GRID_ON_WORK_MODE and GRID_ON_TEMP are required.
    "custom": {"workMode": None, "targetTemperature": None, "verticalDirection": 1, "horizontalDirection": 1, "turbo": 1},
}

HTTP_TIMEOUT = (10, 20)
CLOCK_SKEW_S = 5
CREDS_MAX_AGE_S = 3000
LOGIN_BACKOFF_MAX_S = 1800
MAX_REQUEST_BODY_BYTES = 4096
HTTP_HANDLER_TIMEOUT_S = 15

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
}

AWS_CLIENT_OPTIONS = {
    "connect_timeout": 10,
    "read_timeout": 20,
    "retries": {"max_attempts": 2, "mode": "standard"},
}

TUYA_API_ERROR_CODES = {1004, 1010, 1011, 1012, 1013, 1110, 28841002, 28841004}
TUYA_API_ERROR_HINTS = (
    "token", "sign invalid", "request time", "quota", "subscription", "frequent", "over limit",
)


def _parse_env_value(raw):
    val = raw.strip()
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
        quote = val[0]
        inner = val[1:-1]
        if quote == '"':
            inner = inner.replace('\\"', '"').replace("\\\\", "\\")
        return inner
    return val


def load_dotenv(path=".env"):
    """Loads key=value pairs from .env without overwriting existing environment variables."""
    env_file = Path(path)
    if not env_file.is_file():
        return
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key:
            os.environ.setdefault(key, _parse_env_value(value))


def _env_int(env, name, default):
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw.strip())
    except ValueError:
        raise ValueError(f"Environment variable {name} must be an integer, got: {raw!r}") from None


def _env_bool(env, name, default):
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() not in ("0", "false", "no", "off")


def parse_device_ids(env):
    raw = env.get("TCL_DEVICE_IDS") or env.get("TCL_DEVICE_ID") or ""
    seen = set()
    ids = []
    for part in raw.split(","):
        device_id = part.strip()
        if device_id and device_id not in seen:
            seen.add(device_id)
            ids.append(device_id)
    return ids


def parse_grid_value(raw):
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, int) and raw in (0, 1):
        return raw == 1
    if isinstance(raw, str):
        norm = raw.strip().lower()
        if norm in ("on", "true", "1", "online"):
            return True
        if norm in ("off", "false", "0", "offline"):
            return False
    raise ValueError(f"Unrecognized grid value: {raw!r}. Use 'on' or 'off'.")


def auth_ok(expected_secret, provided_secret):
    if not expected_secret or not provided_secret:
        return False
    return hmac.compare_digest(expected_secret.encode("utf-8"), provided_secret.encode("utf-8"))


class AppConfig:
    def __init__(self, env=None):
        env = os.environ if env is None else env

        self.sensor_mode = env.get("SENSOR_MODE", "tuya").strip().lower()
        if self.sensor_mode not in ("tuya", "webhook", "lan_ping"):
            raise ValueError(f"SENSOR_MODE must be 'tuya', 'webhook', or 'lan_ping', got: {self.sensor_mode!r}")

        self.tuya_access_id = env.get("TUYA_ACCESS_ID", "").strip()
        self.tuya_access_secret = env.get("TUYA_ACCESS_SECRET", "").strip()
        self.tuya_device_id = env.get("TUYA_DEVICE_ID", "").strip()
        self.tuya_endpoint = env.get("TUYA_ENDPOINT", "https://openapi.tuyaus.com").strip()
        self.tuya_ping_code = env.get("TUYA_PING_CODE", "switch_1").strip() or "switch_1"

        self.webhook_secret = env.get("WEBHOOK_SECRET", "").strip()
        self.webhook_max_age_s = _env_int(env, "WEBHOOK_MAX_AGE_S", 0)
        self.webhook_stale_action = env.get("WEBHOOK_STALE_ACTION", "uncertain").strip().lower()
        if self.webhook_stale_action not in ("uncertain", "off"):
            raise ValueError(f"WEBHOOK_STALE_ACTION must be 'uncertain' or 'off', got: {self.webhook_stale_action!r}")
        if self.webhook_stale_action == "off" and self.webhook_max_age_s <= 0:
            raise ValueError("WEBHOOK_STALE_ACTION=off requires WEBHOOK_MAX_AGE_S greater than 0.")

        self.sensor_host = env.get("SENSOR_HOST", "").strip()
        self.sensor_port = _env_int(env, "SENSOR_PORT", 80)

        self.tcl_email = env.get("TCL_EMAIL", "").strip()
        self.tcl_password = env.get("TCL_PASSWORD", "")
        self.tcl_device_ids = parse_device_ids(env)

        self.aws_region = env.get("AWS_REGION", "eu-central-1").strip()
        self.tcl_app_id = env.get("TCL_APP_ID", "wx6e1af3fa84fbe523").strip()
        self.tcl_load_balance_url = env.get(
            "TCL_LOAD_BALANCE_URL",
            "https://eu-api-prod.aws.tcljd.com/v1/auth/service/loadBalance",
        ).strip()
        self.tcl_iot_endpoint = env.get(
            "TCL_IOT_ENDPOINT",
            f"https://data.iot.{self.aws_region}.amazonaws.com",
        ).strip()

        self.tcl_tls_verify = _env_bool(env, "TCL_TLS_VERIFY", True)
        self.iot_tls_verify = _env_bool(env, "IOT_TLS_VERIFY", False)

        preset_name = env.get("SEASON_PRESET", "winter").strip().lower()
        if preset_name not in SEASON_PRESETS:
            raise ValueError(f"SEASON_PRESET must be 'winter', 'summer', or 'custom', got: {preset_name!r}")
        self.season_preset = preset_name
        preset = SEASON_PRESETS[preset_name]

        on_mode = _env_int(env, "GRID_ON_WORK_MODE", preset["workMode"])
        on_temp = _env_int(env, "GRID_ON_TEMP", preset["targetTemperature"])
        on_swing_v = _env_int(env, "GRID_ON_SWING_V", preset["verticalDirection"])
        on_swing_h = _env_int(env, "GRID_ON_SWING_H", preset["horizontalDirection"])
        on_gen_mode = _env_int(env, "GRID_ON_GENERATOR_MODE", 0)
        on_turbo = _env_int(env, "GRID_ON_TURBO", preset["turbo"])
        if on_mode is None or on_temp is None:
            raise ValueError("SEASON_PRESET=custom requires GRID_ON_WORK_MODE and GRID_ON_TEMP to be set.")
        if on_mode not in MODE_NAMES:
            raise ValueError(f"GRID_ON_WORK_MODE must be one of 0-4 (0=Auto, 1=Cool, 2=Dry, 3=Fan, 4=Heat), got: {on_mode}")

        self.grid_on_state = {
            "powerSwitch": 1,
            "power": "on",
            "workMode": on_mode,
            "targetTemperature": on_temp,
            "verticalDirection": on_swing_v,
            "horizontalDirection": on_swing_h,
            "generatorMode": on_gen_mode,
            "turbo": on_turbo,
        }

        self.grid_off_action = env.get("GRID_OFF_ACTION", "off").strip().lower()
        if self.grid_off_action not in ("off", "generator"):
            raise ValueError(f"GRID_OFF_ACTION must be 'off' or 'generator', got: {self.grid_off_action!r}")

        if self.grid_off_action == "generator":
            self.grid_off_state = {
                "powerSwitch": 1,
                "power": "on",
                "workMode": _env_int(env, "GRID_OFF_WORK_MODE", on_mode),
                "targetTemperature": _env_int(env, "GRID_OFF_TEMP", on_temp),
                "generatorMode": _env_int(env, "GRID_OFF_GENERATOR_MODE", 2),
                "turbo": _env_int(env, "GRID_OFF_TURBO", 0),
            }
        else:
            # TCL firmware ignores "power" unless powerSwitch is sent as an integer.
            self.grid_off_state = {"powerSwitch": 0, "power": "off"}

        self.dashboard_token = env.get("DASHBOARD_TOKEN", "").strip()
        self.dry_run = _env_bool(env, "DRY_RUN", False)
        self.poll_interval_s = max(5, _env_int(env, "POLL_INTERVAL_S", 120))
        self.outage_confirm_delay_s = max(0, _env_int(env, "OUTAGE_CONFIRM_DELAY_S", 10))
        self.verify_window_s = max(60, _env_int(env, "VERIFY_WINDOW_S", 900))
        self.resend_interval_s = max(30, _env_int(env, "RESEND_INTERVAL_S", 240))
        self.slow_resend_interval_s = max(60, _env_int(env, "SLOW_RESEND_INTERVAL_S", 900))
        self.stall_limit_s = max(120, _env_int(env, "STALL_LIMIT_S", 1200))
        self.port = _env_int(env, "PORT", 10000)

    def validate_required(self):
        missing = []
        if not self.tcl_email:
            missing.append("TCL_EMAIL")
        if not self.tcl_password:
            missing.append("TCL_PASSWORD")
        if not self.tcl_device_ids:
            missing.append("TCL_DEVICE_IDS (or TCL_DEVICE_ID)")

        if self.sensor_mode == "tuya":
            if not self.tuya_access_id:
                missing.append("TUYA_ACCESS_ID")
            if not self.tuya_access_secret:
                missing.append("TUYA_ACCESS_SECRET")
            if not self.tuya_device_id:
                missing.append("TUYA_DEVICE_ID")
        elif self.sensor_mode == "webhook":
            if not self.webhook_secret:
                missing.append("WEBHOOK_SECRET")
        elif self.sensor_mode == "lan_ping":
            if not self.sensor_host:
                missing.append("SENSOR_HOST")

        if missing:
            raise SystemExit(f"Missing required environment variables: {', '.join(missing)}")


class AppState:
    """Thread-safe shared state between the main control loop and HTTP server."""

    def __init__(self):
        self._lock = threading.Lock()
        self.wake_event = threading.Event()
        self._last_tick = time.monotonic()
        self._paused = False
        self._grid_online = None
        self._uncertain_since = None
        self._webhook_grid = None
        self._webhook_updated_at = None
        self._started_at = time.time()
        self._ac_snapshots = []

    def tick(self):
        with self._lock:
            self._last_tick = time.monotonic()

    def heartbeat_age(self):
        with self._lock:
            return time.monotonic() - self._last_tick

    def is_paused(self):
        with self._lock:
            return self._paused

    def set_paused(self, paused):
        with self._lock:
            self._paused = bool(paused)
        self.wake_event.set()

    def set_webhook_grid(self, is_online):
        with self._lock:
            self._webhook_grid = bool(is_online)
            self._webhook_updated_at = time.time()
        self.wake_event.set()

    def get_webhook_grid(self, max_age_s=0):
        with self._lock:
            if self._webhook_grid is None or self._webhook_updated_at is None:
                return None
            if max_age_s > 0 and (time.time() - self._webhook_updated_at) > max_age_s:
                return None
            return self._webhook_grid

    def webhook_silent_for(self):
        """Seconds since the last webhook, or since startup if none has arrived yet."""
        with self._lock:
            return time.time() - (self._webhook_updated_at or self._started_at)

    def update_grid(self, is_online):
        with self._lock:
            self._grid_online = is_online
            if is_online is None:
                self._uncertain_since = self._uncertain_since or time.time()
            else:
                self._uncertain_since = None

    def update_ac_snapshots(self, snapshots):
        with self._lock:
            self._ac_snapshots = list(snapshots)

    def snapshot(self):
        with self._lock:
            return {
                "last_loop_age_s": int(time.monotonic() - self._last_tick),
                "paused": self._paused,
                "grid_online": self._grid_online,
                "uncertain_for_s": int(time.time() - self._uncertain_since) if self._uncertain_since else 0,
                "webhook_updated_at": self._webhook_updated_at,
                "ac_snapshots": list(self._ac_snapshots),
            }


def _describe_state(is_grid_on, config):
    if is_grid_on:
        st = config.grid_on_state
        mode = MODE_NAMES.get(st["workMode"], f"Mode {st['workMode']}")
        return f"ON ({mode} {st['targetTemperature']}°C, gen={st['generatorMode']})"
    if config.grid_off_action == "generator":
        st = config.grid_off_state
        mode = MODE_NAMES.get(st["workMode"], f"Mode {st['workMode']}")
        return f"GENERATOR ({mode} {st['targetTemperature']}°C, gen={st['generatorMode']})"
    return "OFF"


def build_dashboard_html(config, snap):
    grid = snap["grid_online"]
    if grid is True:
        grid_label, grid_cls = "GRID ON", "ok"
    elif grid is False:
        grid_label, grid_cls = "GRID OFF", "off"
    else:
        grid_label, grid_cls = "UNCERTAIN", "warn"

    badges = []
    if config.dry_run:
        badges.append('<span class="badge warn">DRY RUN</span>')
    if snap["paused"]:
        badges.append('<span class="badge warn">PAUSED</span>')
    else:
        badges.append('<span class="badge ok">ACTIVE</span>')

    ac_rows = []
    for item in snap["ac_snapshots"]:
        reported = item.get("reported") or {}
        power = reported.get("powerSwitch")
        power_txt = "ON" if power == 1 else ("OFF" if power == 0 else "?")
        mode_val = reported.get("workMode")
        mode_txt = MODE_NAMES.get(mode_val, "—") if isinstance(mode_val, int) else "—"
        temp = reported.get("targetTemperature")
        temp_txt = f"{temp}°C" if temp is not None else "—"
        gen_mode = reported.get("generatorMode", 0)
        ts = item.get("last_reported_ts") or 0
        age_txt = f"{max(0, int(time.time() - ts))}s ago" if ts else "No report yet"
        sync_txt = "Pending" if item.get("pending") else "Synced"
        ac_rows.append(
            f"<div class='ac-card'>"
            f"<div class='ac-head'><strong>{html.escape(item['label'])}</strong>"
            f"<span class='chip'>{html.escape(sync_txt)}</span></div>"
            f"<div class='meta'>Power: <b>{html.escape(power_txt)}</b> · "
            f"Mode: <b>{html.escape(mode_txt)}</b> · "
            f"Temp: <b>{html.escape(temp_txt)}</b> · "
            f"Gen: <b>{html.escape(str(gen_mode))}</b></div>"
            f"<div class='sub'>Last check-in: {html.escape(age_txt)}</div>"
            f"</div>"
        )

    ac_html = "".join(ac_rows) or "<div class='ac-card sub'>Waiting for first AC shadow reading...</div>"

    control_html = ""
    if config.dashboard_token:
        action = "/control/resume" if snap["paused"] else "/control/pause"
        btn_label = "Resume Automation" if snap["paused"] else "Pause Automation"
        control_html = (
            f"<form method='post' action='{action}' class='ctrl'>"
            f"<input type='password' name='token' placeholder='Admin token' required>"
            f"<button type='submit'>{btn_label}</button>"
            f"</form>"
        )

    target_note = html.escape(_describe_state(False, config))
    on_note = html.escape(_describe_state(True, config))
    sensor_note = html.escape(config.sensor_mode)
    age_s = int(snap["last_loop_age_s"])

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="30">
<title>TCL Grid Guard</title>
<style>
  :root {{ color-scheme: dark; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
  body {{ margin: 0; padding: 16px; background: #0f172a; color: #f8fafc; }}
  .wrap {{ max-width: 520px; margin: 0 auto; display: flex; flex-direction: column; gap: 12px; }}
  .top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }}
  h1 {{ font-size: 1.2rem; margin: 0; }}
  .badges {{ display: flex; gap: 6px; }}
  .badge {{ font-size: 0.72rem; font-weight: 700; padding: 4px 8px; border-radius: 999px; }}
  .badge.ok, .hero.ok {{ background: #14532d; color: #bbf7d0; }}
  .badge.warn, .hero.warn {{ background: #78350f; color: #fde68a; }}
  .hero.off {{ background: #7f1d1d; color: #fecaca; }}
  .hero {{ border-radius: 14px; padding: 18px; text-align: center; }}
  .hero .big {{ font-size: 1.8rem; font-weight: 800; letter-spacing: 0.04em; }}
  .card, .ac-card {{ background: #1e293b; border-radius: 12px; padding: 12px 14px; }}
  .ac-head {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; }}
  .chip {{ font-size: 0.75rem; background: #334155; padding: 2px 8px; border-radius: 999px; }}
  .meta {{ font-size: 0.9rem; line-height: 1.45; }}
  .sub {{ font-size: 0.78rem; color: #94a3b8; margin-top: 4px; }}
  .ctrl {{ display: flex; gap: 8px; margin-top: 4px; }}
  input {{ flex: 1; min-width: 0; padding: 10px 12px; border-radius: 10px; border: 1px solid #334155; background: #0f172a; color: #f8fafc; }}
  button {{ padding: 10px 14px; border: 0; border-radius: 10px; background: #38bdf8; color: #082f49; font-weight: 700; cursor: pointer; }}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <h1>TCL Grid Guard</h1>
    <div class="badges">{''.join(badges)}</div>
  </div>
  <div class="hero {grid_cls}">
    <div class="big">{grid_label}</div>
    <div class="sub" style="color:inherit;opacity:0.85;">Sensor: {sensor_note} · Last loop: {age_s}s ago</div>
  </div>
  <div class="card">
    <div class="meta"><b>Grid ON:</b> {on_note}<br><b>Grid OFF:</b> {target_note}</div>
  </div>
  {ac_html}
  {control_html}
</div>
</body>
</html>"""


def _extract_bearer(header_value):
    if header_value and header_value.lower().startswith("bearer "):
        return header_value[7:].strip()
    return ""


class PayloadTooLarge(ValueError):
    pass


def make_http_handler(config, state):
    class GuardHandler(BaseHTTPRequestHandler):
        # Drops slow or idle clients so they cannot tie up server threads.
        timeout = HTTP_HANDLER_TIMEOUT_S

        def _send_security_headers(self):
            self.send_header("Cache-Control", "no-store")
            for name, value in SECURITY_HEADERS.items():
                self.send_header(name, value)

        def _send_bytes(self, status, body, content_type, head_only=False):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self._send_security_headers()
            self.end_headers()
            if not head_only:
                self.wfile.write(body)

        def _send_json(self, status, payload, head_only=False):
            body = json.dumps(payload).encode("utf-8")
            self._send_bytes(status, body, "application/json", head_only=head_only)

        def _read_body(self):
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                return b""
            try:
                length = int(raw_len)
            except ValueError:
                raise ValueError("Invalid Content-Length") from None
            if length < 0:
                raise ValueError("Invalid Content-Length")
            if length > MAX_REQUEST_BODY_BYTES:
                raise PayloadTooLarge("Request body too large")
            return self.rfile.read(length) if length else b""

        def _handle_read(self, head_only):
            path = self.path.split("?", 1)[0]
            snap = state.snapshot()
            if path == "/health":
                self._send_json(200, {
                    "status": "ok",
                    "last_loop_age_s": snap["last_loop_age_s"],
                    "paused": snap["paused"],
                    "dry_run": config.dry_run,
                    "sensor_mode": config.sensor_mode,
                }, head_only=head_only)
                return
            if path == "/":
                page = build_dashboard_html(config, snap).encode("utf-8")
                self._send_bytes(200, page, "text/html; charset=utf-8", head_only=head_only)
                return
            self._send_json(404, {"error": "not found"}, head_only=head_only)

        def do_GET(self):
            self._handle_read(False)

        def do_HEAD(self):
            self._handle_read(True)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            try:
                raw_body = self._read_body()
            except PayloadTooLarge as e:
                self._send_json(413, {"error": str(e)})
                return
            except ValueError as e:
                self._send_json(400, {"error": str(e)})
                return

            if path == "/webhook":
                if not config.webhook_secret:
                    self._send_json(503, {"error": "WEBHOOK_SECRET is not configured"})
                    return
                provided = self.headers.get("X-Webhook-Secret", "").strip() or _extract_bearer(
                    self.headers.get("Authorization", "")
                )
                if not auth_ok(config.webhook_secret, provided):
                    self._send_json(401, {"error": "unauthorized"})
                    return
                text = raw_body.decode("utf-8", errors="replace").strip()
                try:
                    try:
                        payload = json.loads(text)
                        if isinstance(payload, dict) and "grid" in payload:
                            is_online = parse_grid_value(payload["grid"])
                        else:
                            is_online = parse_grid_value(payload)
                    except json.JSONDecodeError:
                        is_online = parse_grid_value(text)
                except ValueError as e:
                    self._send_json(400, {"error": str(e)})
                    return

                state.set_webhook_grid(is_online)
                logging.info(f"Webhook received -> grid={'ON' if is_online else 'OFF'}")
                self._send_json(200, {"status": "ok", "grid": "on" if is_online else "off"})
                return

            if path in ("/control/pause", "/control/resume"):
                if not config.dashboard_token:
                    self._send_json(503, {"error": "DASHBOARD_TOKEN is not configured"})
                    return
                ctype = self.headers.get("Content-Type", "").lower()
                is_form = "application/x-www-form-urlencoded" in ctype
                form_token = ""
                if is_form:
                    parsed = urllib.parse.parse_qs(raw_body.decode("utf-8", errors="replace"))
                    form_token = (parsed.get("token") or [""])[0].strip()
                provided = (
                    self.headers.get("X-Admin-Token", "").strip()
                    or _extract_bearer(self.headers.get("Authorization", ""))
                    or form_token
                )
                if not auth_ok(config.dashboard_token, provided):
                    self._send_json(401, {"error": "unauthorized"})
                    return
                paused = path.endswith("/pause")
                state.set_paused(paused)
                logging.info(f"Automation {'PAUSED' if paused else 'RESUMED'} via control endpoint.")
                if is_form:
                    self.send_response(303)
                    self.send_header("Location", "/")
                    self.send_header("Content-Length", "0")
                    self._send_security_headers()
                    self.end_headers()
                    return
                self._send_json(200, {"status": "ok", "paused": paused})
                return

            self._send_json(404, {"error": "not found"})

        def log_message(self, format, *args):
            return

    return GuardHandler


def run_watchdog(config, state):
    while True:
        time.sleep(30)
        age = state.heartbeat_age()
        if age > config.stall_limit_s:
            logging.critical(f"Main loop stalled for {int(age)}s — exiting so host restarts the service.")
            os._exit(1)


class TimeoutSession(requests.Session):
    """Applies HTTP_TIMEOUT to libraries (such as tuya_connector) that omit request timeouts."""

    def request(self, method, url, **kwargs):
        kwargs.setdefault("timeout", HTTP_TIMEOUT)
        return super().request(method, url, **kwargs)


class TCLRejected(RuntimeError):
    """TCL answered, but refused the login or token exchange."""


def _tcl_json(method, url, tls_verify, **kwargs):
    resp = requests.request(method, url, timeout=HTTP_TIMEOUT, verify=tls_verify, **kwargs)
    try:
        return resp.json()
    except ValueError:
        raise RuntimeError(f"TCL returned non-JSON (HTTP {resp.status_code}) from {url}") from None


def _loggable(resp):
    if not isinstance(resp, dict):
        return type(resp).__name__
    return {k: v for k, v in resp.items() if "token" not in k.lower() and not isinstance(v, (dict, list))}


def fetch_tcl_tokens(email, password, app_id, tls_verify=True):
    pw_md5 = hashlib.md5(password.encode("utf-8")).hexdigest()
    headers = {
        "th_platform": "android",
        "th_version": "4.8.1",
        "th_appbulid": "830",
        "user-agent": "Android",
        "content-type": "application/json; charset=UTF-8",
    }

    login_payload = {
        "equipment": 2, "password": pw_md5, "osType": 1, "username": email,
        "clientVersion": "4.8.1", "osVersion": "6.0", "deviceModel": "Android",
        "captchaRule": 2, "channel": "app",
    }
    login_resp = _tcl_json(
        "POST",
        "https://pa.account.tcl.com/account/login?clientId=54148614",
        tls_verify,
        json=login_payload,
        headers=headers,
    )
    if login_resp.get("status") != 1:
        raise TCLRejected(f"TCL Login Failed: {_loggable(login_resp)}")

    sso_token = login_resp.get("token")
    user_id = (login_resp.get("user") or {}).get("username")
    if not sso_token or not user_id:
        raise TCLRejected(f"TCL login response missing token or user_id: {_loggable(login_resp)}")

    urls_resp = _tcl_json(
        "POST",
        "https://prod-center.aws.tcljd.com/v3/global/cloud_url_get",
        tls_verify,
        json={"ssoId": user_id, "ssoToken": sso_token},
        headers=headers,
    )
    cloud_url = (urls_resp.get("data") or {}).get("cloud_url")
    if not cloud_url:
        raise TCLRejected(f"Failed to fetch cloud_url: {_loggable(urls_resp)}")

    ref_resp = _tcl_json(
        "POST",
        f"{cloud_url}/v3/auth/refresh_tokens",
        tls_verify,
        json={"userId": user_id, "ssoToken": sso_token, "appId": app_id},
        headers=headers,
    )
    saas_token = (ref_resp.get("data") or {}).get("saasToken")
    if not saas_token:
        raise TCLRejected(f"Failed to fetch saasToken: {_loggable(ref_resp)}")

    return sso_token, saas_token


def _latest_timestamp(meta):
    if isinstance(meta, dict):
        ts = meta.get("timestamp")
        if isinstance(ts, (int, float)):
            return ts
        return max((_latest_timestamp(v) for v in meta.values()), default=0)
    if isinstance(meta, list):
        return max((_latest_timestamp(v) for v in meta), default=0)
    return 0


class TCLCloud:
    def __init__(self, config):
        self.config = config
        self.iot = None
        self.creds_refresh_at = 0
        self.sso_token = None
        self.at_token = None
        self.login_rejections = 0
        self.next_login_at = 0

    def ensure_connected(self):
        if not self.iot or time.time() >= self.creds_refresh_at:
            self.connect()

    def _login(self):
        wait = self.next_login_at - time.time()
        if wait > 0:
            raise RuntimeError(
                f"TCL login backing off for {int(wait)}s after {self.login_rejections} rejected attempt(s)."
            )
        try:
            self.sso_token, self.at_token = fetch_tcl_tokens(
                self.config.tcl_email,
                self.config.tcl_password,
                self.config.tcl_app_id,
                tls_verify=self.config.tcl_tls_verify,
            )
        except TCLRejected:
            self.login_rejections += 1
            delay = min(LOGIN_BACKOFF_MAX_S, self.config.poll_interval_s * 2 ** (self.login_rejections - 1))
            self.next_login_at = time.time() + delay
            raise
        self.login_rejections = 0
        self.next_login_at = 0

    def _load_balance(self):
        headers = {"appid": self.config.tcl_app_id, "ssotoken": self.sso_token, "accesstoken": self.at_token}
        resp = _tcl_json("GET", self.config.tcl_load_balance_url, self.config.tcl_tls_verify, headers=headers)
        data = resp.get("data") or {}
        if data.get("cognitoId") and data.get("cognitoToken"):
            return data
        logging.warning(f"TCL loadBalance returned no Cognito identity: {_loggable(resp)}")
        return None

    def connect(self):
        logging.info("Connecting to TCL AWS IoT...")
        if not self.sso_token or not self.at_token:
            self._login()

        data = self._load_balance()
        if data is None:
            logging.warning("TCL tokens expired during load balancing. Re-authenticating...")
            self.sso_token = self.at_token = None
            self._login()
            data = self._load_balance()
            if data is None:
                raise RuntimeError("TCL loadBalance rejected freshly issued tokens.")

        cognito = boto3.client(
            "cognito-identity",
            region_name=self.config.aws_region,
            verify=None if self.config.tcl_tls_verify else False,
            config=Config(signature_version=UNSIGNED, **AWS_CLIENT_OPTIONS),
        )
        creds = cognito.get_credentials_for_identity(
            IdentityId=data["cognitoId"],
            Logins={"cognito-identity.amazonaws.com": data["cognitoToken"]},
        )["Credentials"]

        self.iot = boto3.client(
            "iot-data",
            region_name=self.config.aws_region,
            endpoint_url=self.config.tcl_iot_endpoint,
            verify=self.config.iot_tls_verify,
            config=Config(**AWS_CLIENT_OPTIONS),
            aws_access_key_id=creds["AccessKeyId"],
            aws_secret_access_key=creds["SecretKey"],
            aws_session_token=creds["SessionToken"],
        )
        now = time.time()
        expiration = creds.get("Expiration")
        lifetime = expiration.timestamp() - now if expiration else 3600
        self.creds_refresh_at = now + min(CREDS_MAX_AGE_S, max(60, lifetime - 600))

    def _call_iot(self, call):
        self.ensure_connected()
        try:
            return call(self.iot)
        except Exception as e:
            logging.warning(f"AWS IoT call failed ({e}). Refreshing credentials and retrying once...")
            self.iot = None
            self.connect()
            return call(self.iot)

    def get_ac_state(self, device_id, label):
        try:
            resp = self._call_iot(lambda iot: iot.get_thing_shadow(thingName=device_id))
            shadow = json.loads(resp["payload"].read().decode("utf-8"))
            reported = shadow.get("state", {}).get("reported", {})
            last_reported_ts = _latest_timestamp(shadow.get("metadata", {}).get("reported", {}))
            age = int(time.time() - last_reported_ts) if last_reported_ts else -1
            logging.info(
                f"{label} SHADOW -> powerSwitch: {reported.get('powerSwitch')} | "
                f"workMode: {reported.get('workMode')} | "
                f"targetTemp: {reported.get('targetTemperature')}°C | "
                f"genMode: {reported.get('generatorMode', 0)} | Last Report: {age}s ago"
            )
            return {"reported": reported, "last_reported_ts": last_reported_ts}
        except Exception as e:
            logging.error(f"Failed to read {label} shadow state: {e}")
            self.iot = None
            return None

    def set_mode(self, device_id, label, is_grid_on):
        desired_state = self.config.grid_on_state if is_grid_on else self.config.grid_off_state
        if self.config.dry_run:
            logging.info(f"[DRY RUN] Would publish to {label}: {desired_state}")
            return
        payload = json.dumps({"state": {"desired": desired_state}}).encode("utf-8")
        self._call_iot(
            lambda iot: iot.publish(topic=f"$aws/things/{device_id}/shadow/update", qos=1, payload=payload)
        )


def is_ac_in_target_state(reported, is_grid_on, config):
    if not reported:
        return False
    if is_grid_on:
        st = config.grid_on_state
        return (
            reported.get("powerSwitch") == 1
            and reported.get("workMode") == st["workMode"]
            and reported.get("targetTemperature") == st["targetTemperature"]
            and reported.get("generatorMode", 0) == st["generatorMode"]
        )
    if config.grid_off_action == "generator":
        st = config.grid_off_state
        return (
            reported.get("powerSwitch") == 1
            and reported.get("workMode") == st["workMode"]
            and reported.get("targetTemperature") == st["targetTemperature"]
            and reported.get("generatorMode", 0) == st["generatorMode"]
        )
    return reported.get("powerSwitch") == 0


def _is_tuya_api_failure(response):
    msg = str(response.get("msg", "")).lower()
    return response.get("code") in TUYA_API_ERROR_CODES or any(hint in msg for hint in TUYA_API_ERROR_HINTS)


def create_tuya_api(config):
    from tuya_connector import TuyaOpenAPI

    api = TuyaOpenAPI(config.tuya_endpoint, config.tuya_access_id, config.tuya_access_secret)
    api.session = TimeoutSession()
    return api


def probe_tuya_plug(openapi, config):
    """Returns (is_online, inferred_from_ping). is_online is None if Tuya gave no trustworthy answer."""
    try:
        if not openapi.is_connect():
            openapi.connect()

        response = openapi.get(f"/v1.0/devices/{config.tuya_device_id}")
        if not response or not response.get("success"):
            logging.error(f"Tuya API Error (Sensor): {response.get('msg') if response else 'no response'}")
            return None, False

        result = response["result"]
        is_online = result.get("online", False)
        inferred_from_ping = False

        # Passive GET /devices/{id} stays cached as online after sudden power loss; ping actively.
        if is_online:
            ping_body = {"commands": [{"code": config.tuya_ping_code, "value": True}]}
            ping_resp = openapi.post(f"/v1.0/devices/{config.tuya_device_id}/commands", ping_body)
            if not ping_resp or not ping_resp.get("success"):
                err_msg = ping_resp.get("msg", "Unknown error") if ping_resp else "no response"
                if not ping_resp or _is_tuya_api_failure(ping_resp):
                    logging.warning(
                        f"Cache-Buster: Ping rejected by Tuya API ({err_msg}) — not treating as an outage."
                    )
                    return None, False
                is_online = False
                inferred_from_ping = True
                logging.info(f"Cache-Buster: Plug ping failed ({err_msg}). Assuming physically OFFLINE.")

        logging.info(f"TUYA SENSOR -> Online: {is_online}")
        return is_online, inferred_from_ping
    except Exception as e:
        logging.error(f"Failed to fetch Tuya sensor status: {e}")
        return None, False


def probe_lan_host(host, port, timeout=3):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def read_grid_status(config, state, tuya_api, last_known_state):
    if config.sensor_mode == "webhook":
        reading = state.get_webhook_grid(config.webhook_max_age_s)
        # Heartbeat senders live on grid power: silence past the max age is the outage signal.
        if reading is None and config.webhook_stale_action == "off" and state.webhook_silent_for() > config.webhook_max_age_s:
            logging.warning(f"No webhook for over {config.webhook_max_age_s}s — heartbeat lost, treating grid as OFF.")
            return False
        return reading

    if config.sensor_mode == "lan_ping":
        is_online = probe_lan_host(config.sensor_host, config.sensor_port)
        if not is_online and last_known_state is not False and config.outage_confirm_delay_s > 0:
            logging.info(f"LAN probe failed — re-checking in {config.outage_confirm_delay_s}s.")
            time.sleep(config.outage_confirm_delay_s)
            is_online = probe_lan_host(config.sensor_host, config.sensor_port)
            if is_online:
                logging.warning("LAN outage not confirmed on re-check — ignoring blip.")
        logging.info(f"LAN SENSOR ({config.sensor_host}:{config.sensor_port}) -> Online: {is_online}")
        return is_online

    is_online, inferred_from_ping = probe_tuya_plug(tuya_api, config)
    if (
        is_online is False
        and inferred_from_ping
        and last_known_state is not False
        and config.outage_confirm_delay_s > 0
    ):
        logging.info(
            f"Outage inferred from a single failed ping — re-checking in {config.outage_confirm_delay_s}s."
        )
        time.sleep(config.outage_confirm_delay_s)
        is_online, _ = probe_tuya_plug(tuya_api, config)
        if is_online is not False:
            logging.warning("Outage was not confirmed on re-check — ignoring failed ping.")
    return is_online


class ACController:
    """Drives a single TCL AC toward the target state implied by the confirmed grid reading."""

    def __init__(self, tcl_cloud, config, device_id, label):
        self.tcl_cloud = tcl_cloud
        self.config = config
        self.device_id = device_id
        self.label = label
        self.target = None
        self.pending = False
        self.first_command_time = 0
        self.last_command_time = 0
        self.last_shadow = None

    def set_target(self, is_grid_on):
        if is_grid_on == self.target:
            if not self.pending:
                logging.info(f"{self.label}: Power state unchanged and verified. Skipping.")
            return
        self.target = is_grid_on
        self.pending = True
        self.first_command_time = 0
        self.last_command_time = 0

    def _send(self):
        self.tcl_cloud.set_mode(self.device_id, self.label, self.target)
        now = time.time()
        self.last_command_time = now
        self.first_command_time = self.first_command_time or now

    def snapshot(self):
        shadow = self.last_shadow or {}
        return {
            "label": self.label,
            "pending": self.pending,
            "reported": shadow.get("reported") or {},
            "last_reported_ts": shadow.get("last_reported_ts") or 0,
        }

    def reconcile(self, paused=False):
        ac_state = self.tcl_cloud.get_ac_state(self.device_id, self.label)
        self.last_shadow = ac_state

        if self.target is None:
            return

        if paused:
            self.first_command_time = 0
            self.last_command_time = 0
            if self.pending:
                logging.info(f"{self.label}: Paused — holding command until resumed.")
            return

        if not self.pending:
            return

        if ac_state and is_ac_in_target_state(ac_state["reported"], self.target, self.config):
            if self.first_command_time:
                logging.info(f"{self.label}: Verified {_describe_state(self.target, self.config)}.")
            else:
                logging.info(f"{self.label}: Already in target state — skipping redundant command.")
            self.pending = False
            return

        if not self.first_command_time:
            logging.info(
                f"{self.label}: Grid is {'ON' if self.target else 'OFF'} -> Sending "
                f"{_describe_state(self.target, self.config)}"
            )
            self._send()
            return

        now = time.time()
        in_window = now - self.first_command_time <= self.config.verify_window_s

        # Grid ON stops after the window so manual overrides are respected.
        # Grid OFF keeps retrying so late-booting ACs on generator power still get stopped/throttled.
        if self.target and not in_window:
            logging.warning(f"{self.label}: Verification window expired — stopping reinforcement.")
            self.pending = False
            return

        since_command = now - self.last_command_time
        ac_reported_since_command = (
            bool(ac_state) and ac_state["last_reported_ts"] >= self.last_command_time - CLOCK_SKEW_S
        )

        if ac_reported_since_command:
            due = in_window or since_command >= self.config.resend_interval_s
            reason = "AC online with mismatched state"
        else:
            due = since_command >= (
                self.config.resend_interval_s if in_window else self.config.slow_resend_interval_s
            )
            reason = "periodic fallback"

        if due:
            logging.info(f"{self.label}: Reinforcement ({reason}) -> {_describe_state(self.target, self.config)}")
            self._send()
        elif ac_state is None:
            logging.warning(f"{self.label}: Could not read shadow — retrying next cycle.")
        else:
            logging.info(f"{self.label}: Waiting for check-in or fallback timer.")


def main():
    load_dotenv()
    try:
        config = AppConfig()
    except ValueError as e:
        raise SystemExit(f"Configuration error: {e}") from None
    config.validate_required()

    if config.sensor_mode == "webhook" and config.webhook_max_age_s == 0:
        logging.warning(
            "WEBHOOK_MAX_AGE_S=0: the last webhook reading never expires. If your sender goes silent "
            "(dead phone, lost Wi-Fi), the guard keeps acting on that old reading. Make the sender repeat "
            "its state every few minutes and set WEBHOOK_MAX_AGE_S to about 3x that interval."
        )

    if not config.tcl_tls_verify or not config.iot_tls_verify:
        urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

    if config.sensor_mode == "tuya" and config.poll_interval_s < 110:
        est_calls = int(2 * (86400 / config.poll_interval_s) * 31)
        logging.warning(
            f"POLL_INTERVAL_S={config.poll_interval_s} uses ~{est_calls} Tuya calls/month "
            "(watch your Tuya Cloud monthly quota)."
        )

    if config.dry_run:
        logging.info("Starting in DRY_RUN mode — AC commands will be logged only.")

    state = AppState()
    handler_cls = make_http_handler(config, state)
    server = ThreadingHTTPServer(("0.0.0.0", config.port), handler_cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=run_watchdog, args=(config, state), daemon=True).start()
    logging.info(
        f"HTTP server listening on 0.0.0.0:{config.port} "
        f"(mode={config.sensor_mode}, ACs={len(config.tcl_device_ids)})"
    )

    tcl_cloud = TCLCloud(config)
    tuya_api = create_tuya_api(config) if config.sensor_mode == "tuya" else None
    controllers = [
        ACController(tcl_cloud, config, device_id, f"AC {idx + 1}")
        for idx, device_id in enumerate(config.tcl_device_ids)
    ]
    last_known_grid = None

    try:
        while True:
            state.tick()
            try:
                is_grid_online = read_grid_status(config, state, tuya_api, last_known_grid)
                state.update_grid(is_grid_online)

                if is_grid_online is None:
                    logging.warning("Grid status uncertain — holding current state.")
                else:
                    last_known_grid = is_grid_online
                    for controller in controllers:
                        controller.set_target(is_grid_online)

                paused = state.is_paused()
                for controller in controllers:
                    controller.reconcile(paused=paused)

                state.update_ac_snapshots([c.snapshot() for c in controllers])
            except Exception as e:
                logging.error(f"Loop error: {e}")

            state.tick()
            state.wake_event.wait(timeout=config.poll_interval_s)
            state.wake_event.clear()
    except KeyboardInterrupt:
        logging.info("Shutting down cleanly.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
