# Changelog

All notable changes to this project are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed
- Renamed the setup wizard from `setup.py` to `configure.py`, so Python packaging tools no longer treat it as a package install script.
- `SEASON_PRESET=custom` now requires `GRID_ON_WORK_MODE` and `GRID_ON_TEMP`. Before, it silently behaved like `winter`.
- Invalid configuration now stops with a clear `Configuration error: ...` message instead of a stack trace.
- Oversized request bodies return `413` instead of `400`.
- CI runs on every push and pull request, adds a `ruff` lint job and tests Python 3.10, 3.11 and 3.12.

### Added
- `WEBHOOK_STALE_ACTION=off` heartbeat mode: a silent grid-only sender counts as Grid OFF after `WEBHOOK_MAX_AGE_S`.
- Ready-to-copy recipes: [Shelly heartbeat script](docs/recipes/shelly.md) and [Home Assistant](docs/recipes/home-assistant.md).
- Dashboard screenshot and demo GIF in the README.
- Security headers on every HTTP response, plus a 15-second timeout for idle HTTP clients.
- Startup warning when `SENSOR_MODE=webhook` and `WEBHOOK_MAX_AGE_S=0`.
- `GRID_ON_WORK_MODE` validation (0–4).
- Tests for webhook auth and body limits, pause/resume, dashboard headers, Tuya and LAN outage re-checks, and config validation.
- `SECURITY.md`, `CHANGELOG.md`, `REVIEW.md`, issue and pull request templates.
- README: architecture diagram, first-run checklist, device ID walkthrough, troubleshooting table, HTTPS guidance.
- Render blueprint lists every variable for each sensor mode.

## [1.0.0]

### Added
- First public release: Tuya, webhook and LAN-ping sensor modes; multiple ACs; season presets; generator throttle mode; mobile dashboard with pause/resume; dry run; setup wizard; Docker and Render support; Arabic guide; unit tests.
