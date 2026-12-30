"""Interactive wizard that writes .env for TCL Grid Guard. Run: python configure.py"""
import getpass
import os
import secrets
from pathlib import Path


def ask(prompt, default=""):
    suffix = f" [{default}]" if default else ""
    value = input(f"{prompt}{suffix}: ").strip()
    return value or default


def format_env_value(value):
    if any(ch.isspace() or ch in ('#', '"', "'", "\\") for ch in value):
        escaped = value.replace("\\", "\\\\").replace('"', '\\"')
        return f'"{escaped}"'
    return value


def main():
    env_path = Path(".env")
    if env_path.exists():
        overwrite = ask(".env already exists. Overwrite it? (y/n)", "n").lower()
        if not overwrite.startswith("y"):
            print("Aborted — existing .env kept untouched.")
            return

    print("\n=== TCL Grid Guard Setup Wizard ===\n")
    env = {}

    print("Grid sensor mode:")
    print("  1) tuya      — Tuya smart plug via Tuya OpenAPI (with active cache-busting ping)")
    print("  2) webhook   — Push URL (iPhone Shortcuts on old phone, Shelly, Home Assistant)")
    print("  3) lan_ping  — Local Wi-Fi TCP check (Raspberry Pi / PC on same LAN)")
    mode_map = {"1": "tuya", "2": "webhook", "3": "lan_ping"}
    choice = ask("Choose 1, 2, or 3", "1")
    env["SENSOR_MODE"] = mode_map.get(choice, choice if choice in mode_map.values() else "tuya")

    if env["SENSOR_MODE"] == "tuya":
        env["TUYA_ACCESS_ID"] = ask("Tuya Access ID")
        env["TUYA_ACCESS_SECRET"] = getpass.getpass("Tuya Access Secret (hidden): ").strip()
        env["TUYA_DEVICE_ID"] = ask("Tuya grid-sensor plug Device ID")
        env["TUYA_ENDPOINT"] = ask(
            "Tuya OpenAPI endpoint (from your Tuya Cloud project)",
            "https://openapi.tuyaus.com",
        )
        env["TUYA_PING_CODE"] = ask("Plug switch code", "switch_1")
    elif env["SENSOR_MODE"] == "webhook":
        suggested = secrets.token_urlsafe(24)
        env["WEBHOOK_SECRET"] = ask("Webhook secret token", suggested)
        print('  -> POST /webhook with header X-Webhook-Secret and body {"grid": "on"} or {"grid": "off"}')
    else:
        env["SENSOR_HOST"] = ask("Local IP of grid-only Wi-Fi plug or spare router")
        env["SENSOR_PORT"] = ask("TCP port to check (e.g. 80 or 6668)", "80")

    print("\nTCL Home account:")
    env["TCL_EMAIL"] = ask("TCL Home email")
    env["TCL_PASSWORD"] = getpass.getpass("TCL Home password (hidden): ")
    env["TCL_DEVICE_IDS"] = ask("TCL AC Device ID(s), comma-separated for multiple ACs")

    preset = ask("Season preset (winter / summer / custom)", "winter").lower()
    env["SEASON_PRESET"] = preset if preset in ("winter", "summer", "custom") else "winter"
    if env["SEASON_PRESET"] == "custom":
        env["GRID_ON_WORK_MODE"] = ask("Work mode (0=Auto, 1=Cool, 2=Dry, 3=Fan, 4=Heat)", "4")
        env["GRID_ON_TEMP"] = ask("Target temperature (°C)", "30")

    off_action = ask("When grid drops: 'off' or 'generator'?", "off").lower()
    env["GRID_OFF_ACTION"] = "generator" if off_action == "generator" else "off"
    if env["GRID_OFF_ACTION"] == "generator":
        env["GRID_OFF_GENERATOR_MODE"] = ask("Generator amperage limit level (e.g. 2 or 3)", "2")

    dash = ask("Enable Pause/Resume button on mobile dashboard? (y/n)", "y").lower()
    env["DASHBOARD_TOKEN"] = secrets.token_urlsafe(18) if dash.startswith("y") else ""

    env["DRY_RUN"] = "1" if ask("Start safely in DRY_RUN mode first? (y/n)", "y").lower().startswith("y") else "0"

    lines = [f"{k}={format_env_value(v)}" for k, v in env.items()]
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass

    print(f"\nSaved {env_path.resolve()} (mode 600 where supported).")
    if env["DASHBOARD_TOKEN"]:
        print("Your DASHBOARD_TOKEN has been saved inside .env (copy it when using Pause/Resume).")
    print("Next step: run 'python main.py' or 'docker compose up -d'.\n")


if __name__ == "__main__":
    main()
