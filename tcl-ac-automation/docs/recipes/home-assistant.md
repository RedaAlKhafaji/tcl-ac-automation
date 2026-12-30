# Recipe: Home Assistant

**Time:** about 10 minutes. **You need:** Home Assistant running on power that survives a grid outage (UPS or generator), and one entity that tells grid power from generator power.

## How it works
Home Assistant decides whether the grid is up and tells Grid Guard:
- right away whenever the grid changes, and
- every 2 minutes as a heartbeat, so Grid Guard knows the reading is fresh.

If Home Assistant itself goes quiet, Grid Guard marks the grid as *uncertain* and **holds** the current state. It does not guess.

## 1. Configure Grid Guard

```env
SENSOR_MODE=webhook
WEBHOOK_SECRET=<long random secret>
WEBHOOK_MAX_AGE_S=360
WEBHOOK_STALE_ACTION=uncertain
```

`WEBHOOK_MAX_AGE_S=360` is 3× the 2-minute heartbeat.

## 2. Store the secret
Add to `secrets.yaml`:

```yaml
grid_guard_secret: "<same value as WEBHOOK_SECRET>"
```

## 3. Add the REST command
Add to `configuration.yaml`:

```yaml
rest_command:
  grid_guard:
    url: "https://YOUR-SERVICE.onrender.com/webhook"
    method: POST
    headers:
      X-Webhook-Secret: !secret grid_guard_secret
      Content-Type: application/json
    payload: '{"grid": "{{ grid }}"}'
    timeout: 10
```

## 4. Create a "Grid power" sensor
Pick the option that matches your hardware and add it to `configuration.yaml`.

**Option A: a smart plug on a grid-only outlet** (any brand Home Assistant supports). The plug becomes `unavailable` when it loses power:

```yaml
template:
  - binary_sensor:
      - name: "Grid power"
        unique_id: grid_guard_grid_power
        device_class: power
        state: "{{ not is_state('switch.grid_only_plug', 'unavailable') }}"
        delay_off: "00:01:00"
```

Replace `switch.grid_only_plug` with your plug's entity ID. `delay_off` ignores Wi-Fi blips shorter than a minute.

**Option B: a voltage sensor on the grid line** (Shelly EM, PZEM, etc.):

```yaml
template:
  - binary_sensor:
      - name: "Grid power"
        unique_id: grid_guard_grid_power
        device_class: power
        state: "{{ states('sensor.grid_voltage') | float(0) > 180 }}"
        delay_off: "00:00:30"
```

Replace `sensor.grid_voltage` with your entity ID. Use about 90 instead of 180 on 110–120 V grids.

Restart Home Assistant, then check **Developer tools → States** for `binary_sensor.grid_power`.

## 5. Add the automation
**Settings → Automations → Create → ⋮ → Edit in YAML**, paste:

```yaml
alias: "Grid Guard: report grid state"
description: "Sends grid on/off to TCL Grid Guard on every change and every 2 minutes."
mode: queued
triggers:
  - trigger: state
    entity_id: binary_sensor.grid_power
  - trigger: time_pattern
    minutes: "/2"
  - trigger: homeassistant
    event: start
conditions:
  - condition: template
    value_template: "{{ states('binary_sensor.grid_power') in ['on', 'off'] }}"
actions:
  - action: rest_command.grid_guard
    data:
      grid: "{{ states('binary_sensor.grid_power') }}"
```

The condition stops Home Assistant from sending `off` while the sensor is still `unknown` right after a restart.

## 6. Check it works
- Run the automation once from its menu. Grid Guard's logs show `Webhook received -> grid=ON`.
- With `DRY_RUN=1`, unplug the grid-only plug (or switch the grid off). After the `delay_off` you should see `grid=OFF` and a `[DRY RUN] Would publish ...` line.
- If the call fails, look at **Settings → System → Logs** for `rest_command`. `401` means the secret does not match.
