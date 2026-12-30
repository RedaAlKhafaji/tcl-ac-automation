import http.client
import json
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

import main as app

BASE_ENV = {"TCL_EMAIL": "a@b.c", "TCL_PASSWORD": "pw", "TCL_DEVICE_IDS": "ac-1"}


class GuardServer:
    def __init__(self, env):
        self.config = app.AppConfig({**BASE_ENV, **env})
        self.state = app.AppState()
        handler = app.make_http_handler(self.config, self.state)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        resp = conn.getresponse()
        data = resp.read()
        conn.close()
        return resp, data

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class TestWebhookEndpoint(unittest.TestCase):
    def setUp(self):
        self.srv = GuardServer({"SENSOR_MODE": "webhook", "WEBHOOK_SECRET": "hook-secret"})

    def tearDown(self):
        self.srv.close()

    def test_rejects_missing_or_wrong_secret(self):
        resp, _ = self.srv.request("POST", "/webhook", '{"grid": "on"}')
        self.assertEqual(resp.status, 401)
        resp, _ = self.srv.request("POST", "/webhook", '{"grid": "on"}', {"X-Webhook-Secret": "nope"})
        self.assertEqual(resp.status, 401)
        self.assertIsNone(self.srv.state.get_webhook_grid())

    def test_accepts_header_bearer_and_plain_text(self):
        resp, data = self.srv.request("POST", "/webhook", '{"grid": "off"}', {"X-Webhook-Secret": "hook-secret"})
        self.assertEqual(resp.status, 200)
        self.assertEqual(json.loads(data)["grid"], "off")
        self.assertFalse(self.srv.state.get_webhook_grid())

        resp, _ = self.srv.request("POST", "/webhook", "on", {"Authorization": "Bearer hook-secret"})
        self.assertEqual(resp.status, 200)
        self.assertTrue(self.srv.state.get_webhook_grid())

    def test_bad_value_and_oversized_body(self):
        resp, _ = self.srv.request("POST", "/webhook", '{"grid": "maybe"}', {"X-Webhook-Secret": "hook-secret"})
        self.assertEqual(resp.status, 400)
        big = "x" * (app.MAX_REQUEST_BODY_BYTES + 1)
        resp, _ = self.srv.request("POST", "/webhook", big, {"X-Webhook-Secret": "hook-secret"})
        self.assertEqual(resp.status, 413)

    def test_webhook_disabled_without_secret(self):
        srv = GuardServer({"SENSOR_MODE": "tuya"})
        try:
            resp, _ = srv.request("POST", "/webhook", "on", {"X-Webhook-Secret": "anything"})
            self.assertEqual(resp.status, 503)
        finally:
            srv.close()


class TestControlAndDashboard(unittest.TestCase):
    def setUp(self):
        self.srv = GuardServer({"SENSOR_MODE": "webhook", "WEBHOOK_SECRET": "s", "DASHBOARD_TOKEN": "admin-tok"})

    def tearDown(self):
        self.srv.close()

    def test_pause_resume_requires_token(self):
        resp, _ = self.srv.request("POST", "/control/pause")
        self.assertEqual(resp.status, 401)
        resp, _ = self.srv.request("POST", "/control/pause", headers={"X-Admin-Token": "wrong"})
        self.assertEqual(resp.status, 401)
        self.assertFalse(self.srv.state.is_paused())

    def test_pause_resume_json_and_form(self):
        resp, data = self.srv.request("POST", "/control/pause", headers={"X-Admin-Token": "admin-tok"})
        self.assertEqual(resp.status, 200)
        self.assertTrue(json.loads(data)["paused"])
        self.assertTrue(self.srv.state.is_paused())

        form_headers = {"Content-Type": "application/x-www-form-urlencoded"}
        resp, _ = self.srv.request("POST", "/control/resume", "token=admin-tok", form_headers)
        self.assertEqual(resp.status, 303)
        self.assertEqual(resp.getheader("Location"), "/")
        self.assertFalse(self.srv.state.is_paused())

    def test_control_disabled_without_token(self):
        srv = GuardServer({"SENSOR_MODE": "webhook", "WEBHOOK_SECRET": "s"})
        try:
            resp, _ = srv.request("POST", "/control/pause", headers={"X-Admin-Token": "x"})
            self.assertEqual(resp.status, 503)
        finally:
            srv.close()

    def test_dashboard_health_and_security_headers(self):
        resp, data = self.srv.request("GET", "/")
        self.assertEqual(resp.status, 200)
        self.assertIn(b"TCL Grid Guard", data)
        for name in app.SECURITY_HEADERS:
            self.assertEqual(resp.getheader(name), app.SECURITY_HEADERS[name])

        resp, data = self.srv.request("GET", "/health")
        self.assertEqual(resp.status, 200)
        self.assertEqual(json.loads(data)["sensor_mode"], "webhook")

        resp, _ = self.srv.request("GET", "/nope")
        self.assertEqual(resp.status, 404)


class FakeTuya:
    def __init__(self, gets, posts):
        self.gets = list(gets)
        self.posts = list(posts)

    def is_connect(self):
        return True

    def get(self, path):
        return self.gets.pop(0)

    def post(self, path, body):
        return self.posts.pop(0)


ONLINE = {"success": True, "result": {"online": True, "name": "plug"}}
PING_OK = {"success": True}
PING_DEVICE_OFFLINE = {"success": False, "code": 2001, "msg": "device is offline"}
PING_API_ERROR = {"success": False, "code": 1010, "msg": "token invalid"}


@mock.patch("main.time.sleep")
class TestTuyaOutageRecheck(unittest.TestCase):
    def setUp(self):
        self.cfg = app.AppConfig({"SENSOR_MODE": "tuya", "TUYA_DEVICE_ID": "plug", "OUTAGE_CONFIRM_DELAY_S": "1"})
        self.state = app.AppState()

    def read(self, tuya, last_known):
        return app.read_grid_status(self.cfg, self.state, tuya, last_known)

    def test_online_ping_ok(self, sleep):
        tuya = FakeTuya([ONLINE], [PING_OK])
        self.assertTrue(self.read(tuya, True))
        sleep.assert_not_called()

    def test_single_failed_ping_is_rechecked_and_ignored(self, sleep):
        tuya = FakeTuya([ONLINE, ONLINE], [PING_DEVICE_OFFLINE, PING_OK])
        self.assertTrue(self.read(tuya, True))
        sleep.assert_called_once_with(1)

    def test_confirmed_outage(self, sleep):
        tuya = FakeTuya([ONLINE, ONLINE], [PING_DEVICE_OFFLINE, PING_DEVICE_OFFLINE])
        self.assertIs(self.read(tuya, True), False)

    def test_no_recheck_when_already_off(self, sleep):
        tuya = FakeTuya([ONLINE], [PING_DEVICE_OFFLINE])
        self.assertIs(self.read(tuya, False), False)
        sleep.assert_not_called()

    def test_api_errors_are_uncertain_not_outage(self, sleep):
        self.assertIsNone(self.read(FakeTuya([ONLINE], [PING_API_ERROR]), True))
        self.assertIsNone(self.read(FakeTuya([{"success": False, "msg": "sign invalid"}], []), True))
        self.assertIsNone(self.read(FakeTuya([ONLINE], [None]), True))


@mock.patch("main.time.sleep")
class TestLanOutageRecheck(unittest.TestCase):
    def setUp(self):
        self.cfg = app.AppConfig({"SENSOR_MODE": "lan_ping", "SENSOR_HOST": "10.0.0.2", "OUTAGE_CONFIRM_DELAY_S": "1"})
        self.state = app.AppState()

    def test_blip_is_ignored(self, sleep):
        with mock.patch("main.probe_lan_host", side_effect=[False, True]):
            self.assertTrue(app.read_grid_status(self.cfg, self.state, None, True))
        sleep.assert_called_once_with(1)

    def test_confirmed_outage(self, sleep):
        with mock.patch("main.probe_lan_host", side_effect=[False, False]):
            self.assertFalse(app.read_grid_status(self.cfg, self.state, None, True))

    def test_no_recheck_when_already_off(self, sleep):
        with mock.patch("main.probe_lan_host", side_effect=[False]):
            self.assertFalse(app.read_grid_status(self.cfg, self.state, None, False))
        sleep.assert_not_called()


class TestWebhookHeartbeat(unittest.TestCase):
    def make(self, env):
        cfg = app.AppConfig({"SENSOR_MODE": "webhook", "WEBHOOK_SECRET": "s", **env})
        return cfg, app.AppState()

    def test_default_expiry_is_uncertain(self):
        cfg, st = self.make({"WEBHOOK_MAX_AGE_S": "60"})
        st.set_webhook_grid(True)
        st._webhook_updated_at = time.time() - 120
        self.assertIsNone(app.read_grid_status(cfg, st, None, True))

    def test_stale_action_off(self):
        cfg, st = self.make({"WEBHOOK_MAX_AGE_S": "60", "WEBHOOK_STALE_ACTION": "off"})
        self.assertIsNone(app.read_grid_status(cfg, st, None, None))
        st._started_at = time.time() - 120
        self.assertIs(app.read_grid_status(cfg, st, None, None), False)

        st.set_webhook_grid(True)
        self.assertTrue(app.read_grid_status(cfg, st, None, False))
        st._webhook_updated_at = time.time() - 120
        self.assertIs(app.read_grid_status(cfg, st, None, True), False)

    def test_stale_action_needs_max_age(self):
        with self.assertRaises(ValueError):
            app.AppConfig({"WEBHOOK_STALE_ACTION": "off"})
        with self.assertRaises(ValueError):
            app.AppConfig({"WEBHOOK_STALE_ACTION": "explode", "WEBHOOK_MAX_AGE_S": "60"})


class TestConfigValidation(unittest.TestCase):
    def test_invalid_choices(self):
        for env in (
            {"SENSOR_MODE": "bluetooth"},
            {"SEASON_PRESET": "spring"},
            {"GRID_OFF_ACTION": "explode"},
            {"POLL_INTERVAL_S": "fast"},
            {"GRID_ON_WORK_MODE": "9"},
        ):
            with self.subTest(env=env), self.assertRaises(ValueError):
                app.AppConfig(env)

    def test_custom_preset_requires_mode_and_temp(self):
        with self.assertRaises(ValueError):
            app.AppConfig({"SEASON_PRESET": "custom"})
        with self.assertRaises(ValueError):
            app.AppConfig({"SEASON_PRESET": "custom", "GRID_ON_WORK_MODE": "1"})
        cfg = app.AppConfig({"SEASON_PRESET": "custom", "GRID_ON_WORK_MODE": "2", "GRID_ON_TEMP": "26"})
        self.assertEqual(cfg.grid_on_state["workMode"], 2)
        self.assertEqual(cfg.grid_on_state["targetTemperature"], 26)

    def test_missing_required_per_mode(self):
        cases = {
            "tuya": ("TUYA_ACCESS_ID", "TUYA_ACCESS_SECRET", "TUYA_DEVICE_ID"),
            "webhook": ("WEBHOOK_SECRET",),
            "lan_ping": ("SENSOR_HOST",),
        }
        for mode, expected in cases.items():
            with self.subTest(mode=mode), self.assertRaises(SystemExit) as ctx:
                app.AppConfig({**BASE_ENV, "SENSOR_MODE": mode}).validate_required()
            for name in expected:
                self.assertIn(name, str(ctx.exception))

        with self.assertRaises(SystemExit) as ctx:
            app.AppConfig({"SENSOR_MODE": "webhook", "WEBHOOK_SECRET": "s"}).validate_required()
        for name in ("TCL_EMAIL", "TCL_PASSWORD", "TCL_DEVICE_IDS"):
            self.assertIn(name, str(ctx.exception))

    def test_complete_config_passes(self):
        app.AppConfig({**BASE_ENV, "SENSOR_MODE": "webhook", "WEBHOOK_SECRET": "s"}).validate_required()


if __name__ == "__main__":
    unittest.main()
