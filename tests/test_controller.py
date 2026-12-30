import os
import tempfile
import time
import unittest
from pathlib import Path

import main as app


class FakeCloud:
    def __init__(self, shadow=None):
        self.shadow = shadow
        self.sent = []

    def get_ac_state(self, device_id, label):
        return self.shadow

    def set_mode(self, device_id, label, is_grid_on):
        self.sent.append((device_id, is_grid_on))


class TestTCLGridGuard(unittest.TestCase):
    def test_parse_grid_value(self):
        for truthy in ("on", "ON", "true", "1", "online", True, 1):
            self.assertTrue(app.parse_grid_value(truthy))
        for falsy in ("off", "OFF", "false", "0", "offline", False, 0):
            self.assertFalse(app.parse_grid_value(falsy))
        with self.assertRaises(ValueError):
            app.parse_grid_value("maybe")

    def test_presets_overrides_and_multi_ac(self):
        cfg = app.AppConfig({
            "SEASON_PRESET": "summer",
            "GRID_ON_TEMP": "22",
            "TCL_DEVICE_IDS": "ac-1, ac-2 , ac-1",
            "GRID_OFF_ACTION": "generator",
            "GRID_OFF_GENERATOR_MODE": "3",
        })
        self.assertEqual(cfg.grid_on_state["workMode"], 1)
        self.assertEqual(cfg.grid_on_state["targetTemperature"], 22)
        self.assertEqual(cfg.tcl_device_ids, ["ac-1", "ac-2"])
        self.assertEqual(cfg.grid_off_state["powerSwitch"], 1)
        self.assertEqual(cfg.grid_off_state["generatorMode"], 3)

    def test_is_ac_in_target_state_modes(self):
        cfg_off = app.AppConfig({"SEASON_PRESET": "winter", "GRID_OFF_ACTION": "off"})
        self.assertFalse(app.is_ac_in_target_state({"powerSwitch": 1, "workMode": 4, "targetTemperature": 30, "generatorMode": 2}, True, cfg_off))
        self.assertTrue(app.is_ac_in_target_state({"powerSwitch": 1, "workMode": 4, "targetTemperature": 30, "generatorMode": 0}, True, cfg_off))
        self.assertTrue(app.is_ac_in_target_state({"powerSwitch": 0}, False, cfg_off))

        cfg_gen = app.AppConfig({"SEASON_PRESET": "winter", "GRID_OFF_ACTION": "generator", "GRID_OFF_GENERATOR_MODE": "2"})
        self.assertTrue(app.is_ac_in_target_state({"powerSwitch": 1, "workMode": 4, "targetTemperature": 30, "generatorMode": 2}, False, cfg_gen))
        self.assertFalse(app.is_ac_in_target_state({"powerSwitch": 1, "workMode": 4, "targetTemperature": 30, "generatorMode": 0}, False, cfg_gen))

    def test_tuya_api_error_detection(self):
        self.assertTrue(app._is_tuya_api_failure({"code": 1010, "msg": "token invalid"}))
        self.assertTrue(app._is_tuya_api_failure({"code": 9999, "msg": "quota exceeded"}))
        self.assertFalse(app._is_tuya_api_failure({"code": 2001, "msg": "device is offline"}))

    def test_controller_skips_redundant_and_verifies(self):
        cfg = app.AppConfig({"SEASON_PRESET": "winter", "GRID_OFF_ACTION": "off"})
        on_state = {"powerSwitch": 1, "workMode": 4, "targetTemperature": 30, "generatorMode": 0}
        cloud = FakeCloud({"reported": on_state, "last_reported_ts": time.time()})
        ctrl = app.ACController(cloud, cfg, "dev-1", "AC 1")
        ctrl.set_target(True)
        ctrl.reconcile()
        self.assertEqual(cloud.sent, [])
        self.assertFalse(ctrl.pending)

        ctrl.set_target(False)
        ctrl.reconcile()
        self.assertEqual(cloud.sent, [("dev-1", False)])
        self.assertTrue(ctrl.pending)

        cloud.shadow = {"reported": {"powerSwitch": 0}, "last_reported_ts": time.time()}
        ctrl.reconcile()
        self.assertFalse(ctrl.pending)

    def test_controller_grid_on_expires_grid_off_persists(self):
        cfg = app.AppConfig({"VERIFY_WINDOW_S": "60", "SLOW_RESEND_INTERVAL_S": "60"})
        cloud = FakeCloud({"reported": {"powerSwitch": 0}, "last_reported_ts": 0})
        ctrl = app.ACController(cloud, cfg, "dev-1", "AC 1")

        ctrl.set_target(True)
        ctrl.reconcile()
        ctrl.first_command_time = time.time() - 120
        ctrl.last_command_time = time.time() - 120
        ctrl.reconcile()
        self.assertFalse(ctrl.pending)

        cloud.sent.clear()
        cloud.shadow = {"reported": {"powerSwitch": 1}, "last_reported_ts": 0}
        ctrl.set_target(False)
        ctrl.reconcile()
        ctrl.first_command_time = time.time() - 120
        ctrl.last_command_time = time.time() - 120
        ctrl.reconcile()
        self.assertEqual(len(cloud.sent), 2)
        self.assertTrue(ctrl.pending)

    def test_controller_respects_pause(self):
        cfg = app.AppConfig({})
        cloud = FakeCloud({"reported": {"powerSwitch": 1}, "last_reported_ts": time.time()})
        ctrl = app.ACController(cloud, cfg, "dev-1", "AC 1")
        ctrl.set_target(False)
        ctrl.reconcile(paused=True)
        self.assertEqual(cloud.sent, [])
        self.assertTrue(ctrl.pending)
        ctrl.reconcile(paused=False)
        self.assertEqual(cloud.sent, [("dev-1", False)])

    def test_auth_and_webhook_staleness(self):
        self.assertTrue(app.auth_ok("secret-123", "secret-123"))
        self.assertFalse(app.auth_ok("secret-123", "wrong"))
        self.assertFalse(app.auth_ok("", "anything"))

        st = app.AppState()
        self.assertIsNone(st.get_webhook_grid())
        st.set_webhook_grid(True)
        self.assertTrue(st.get_webhook_grid(max_age_s=60))
        st._webhook_updated_at = time.time() - 120
        self.assertIsNone(st.get_webhook_grid(max_age_s=60))

    def test_load_dotenv_and_no_override(self):
        key_new = "TCL_GUARD_TEST_KEY_NEW"
        key_existing = "TCL_GUARD_TEST_KEY_EXISTING"
        os.environ[key_existing] = "from-env"
        os.environ.pop(key_new, None)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / ".env"
            p.write_text(f'# comment\n{key_new}="hello # \\"world\\""\n{key_existing}=from-file\n', encoding="utf-8")
            try:
                app.load_dotenv(p)
                self.assertEqual(os.environ[key_new], 'hello # "world"')
                self.assertEqual(os.environ[key_existing], "from-env")
            finally:
                os.environ.pop(key_new, None)
                os.environ.pop(key_existing, None)


if __name__ == "__main__":
    unittest.main()
