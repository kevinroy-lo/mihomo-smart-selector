import contextlib
import copy
import email.utils
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
import urllib.error
from unittest.mock import Mock, patch

spec = importlib.util.spec_from_file_location(
    "refresh", Path(__file__).with_name("openbox-disabled-subscription-refresh.py")
)
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
REAL_ROUTE_GUARD = r.route_guard


def http_error(code, headers=None, url="http://fixture.invalid/refresh?token=SECRET_URL_TOKEN"):
    return urllib.error.HTTPError(url, code, "fixture", headers or {}, None)


class RetryPolicyTests(unittest.TestCase):
    def test_permanent_http_errors_use_hour_backoff_capped_at_24h(self):
        for code in (400, 401, 403, 404, 410):
            with self.subTest(code=code):
                self.assertEqual(r.retry_delay_seconds(http_error(code), 1), 3600)
                self.assertEqual(r.retry_delay_seconds(http_error(code), 2), 7200)
                self.assertEqual(r.retry_delay_seconds(http_error(code), 3), 14400)
                self.assertEqual(r.retry_delay_seconds(http_error(code), 4), 28800)
                self.assertEqual(r.retry_delay_seconds(http_error(code), 5), 57600)
                self.assertEqual(r.retry_delay_seconds(http_error(code), 6), 86400)
                self.assertEqual(r.retry_delay_seconds(http_error(code), 99), 86400)

    def test_attempt_zero_or_invalid_starts_at_first_backoff(self):
        self.assertEqual(r.retry_delay_seconds(http_error(400), 0), 3600)
        self.assertEqual(r.retry_delay_seconds(http_error(400), -5), 3600)
        self.assertEqual(r.retry_delay_seconds(http_error(400), "bad"), 3600)

    def test_429_honors_numeric_retry_after(self):
        self.assertEqual(r.retry_delay_seconds(http_error(429, {"Retry-After": "120"}), 1), 120)
        self.assertEqual(r.retry_delay_seconds(http_error(429, {"retry-after": " 90 "}), 1), 90)

    def test_429_honors_http_date_retry_after(self):
        now = 1_700_000_000
        value = email.utils.formatdate(now + 120, usegmt=True)
        with patch.object(r.time, "time", return_value=now):
            self.assertEqual(r.retry_delay_seconds(http_error(429, {"Retry-After": value}), 1), 120)

    def test_429_invalid_or_missing_retry_after_uses_transient_backoff(self):
        self.assertEqual(r.retry_delay_seconds(http_error(429), 1), 300)
        self.assertEqual(r.retry_delay_seconds(http_error(429, {"Retry-After": "nope"}), 2), 600)

    def test_5xx_and_network_errors_use_transient_backoff(self):
        for exc in (
            http_error(500),
            http_error(502),
            http_error(503),
            urllib.error.URLError("fixture"),
            TimeoutError("fixture"),
            OSError("fixture"),
        ):
            with self.subTest(exc=type(exc).__name__):
                self.assertEqual(r.retry_delay_seconds(exc, 1), 300)
                self.assertEqual(r.retry_delay_seconds(exc, 2), 600)
                self.assertEqual(r.retry_delay_seconds(exc, 4), 2400)
                self.assertEqual(r.retry_delay_seconds(exc, 5), 3600)
                self.assertEqual(r.retry_delay_seconds(exc, 99), 3600)

    def test_retry_ready_uses_retry_at_and_old_state_fallback(self):
        self.assertFalse(r.retry_ready(
            {"last_error": "HTTPError", "last_attempt_ms": 1_000_000, "retry_at_ms": 2_000_000},
            1_500_000,
        ))
        self.assertTrue(r.retry_ready(
            {"last_error": "HTTPError", "last_attempt_ms": 1_000_000, "retry_at_ms": 2_000_000},
            2_000_000,
        ))
        # Old state had no retry_at_ms; keep its 10-minute retry semantics.
        self.assertFalse(r.retry_ready(
            {"last_error": "HTTPError", "last_attempt_ms": 1_000_000}, 1_500_000
        ))
        self.assertTrue(r.retry_ready(
            {"last_error": "HTTPError", "last_attempt_ms": 1_000_000}, 1_600_000
        ))
        self.assertTrue(r.retry_ready({}, 0))
        self.assertTrue(r.retry_ready({"last_error": ""}, 0))

    def test_retry_ready_tolerates_malformed_values(self):
        self.assertTrue(r.retry_ready(
            {"last_error": "HTTPError", "last_attempt_ms": "bad", "retry_at_ms": "bad"}, 100
        ))


class MainBehaviorTests(unittest.TestCase):
    NOW = 1_700_000_000

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.state_file = self.root / "state.json"
        self.subscriptions = [
            {
                "id": "sid-a",
                "name": "SOURCE_NAME_SECRET_A",
                "url": "https://source.invalid/sub?token=SOURCE_TOKEN_SECRET",
                "enabled": False,
                "nodeCount": 3,
                "autoUpdate": {"enabled": True, "hours": 6, "mode": "hours"},
            }
        ]
        self.refresh = Mock(return_value={"nodeCount": 3, "changed": True})
        self.get_json = Mock(side_effect=self._get_json)
        self.opener = Mock()
        self.stdout = io.StringIO()
        self.patches = contextlib.ExitStack()
        self.addCleanup(self.patches.close)
        for name, value in {
            "STATE_FILE": self.state_file,
            "LOCK_FILE": self.root / "lock",
            "BACKUP_DIR": self.root / "backup",
            "PASSWORD_FILE": self.root / "password",
            "ROUTE_GUARD": self.root / "guard",
            "MAX_REFRESHES": 4,
            "RETRY_SECONDS": 600,
        }.items():
            self.patches.enter_context(patch.object(r, name, value))
        self.patches.enter_context(patch.object(r, "route_guard", return_value=True))
        self.patches.enter_context(patch.object(r, "opener_with_login", return_value=self.opener))
        self.patches.enter_context(patch.object(r, "get_json", self.get_json))
        self.patches.enter_context(patch.object(r, "refresh", self.refresh))
        self.patches.enter_context(patch.object(r.time, "time", return_value=self.NOW))
        self.patches.enter_context(contextlib.redirect_stdout(self.stdout))

    def _get_json(self, opener, path):
        self.assertEqual(opener, self.opener)
        return {"subscriptions": copy.deepcopy(self.subscriptions)}

    def test_failed_source_backs_off_and_does_not_leak_identifiers(self):
        secret = http_error(400, url="http://panel.invalid/secret?token=TOKEN_SECRET")
        self.refresh.side_effect = secret
        self.assertEqual(r.main(), 0)
        output = self.stdout.getvalue()
        self.assertNotIn("SOURCE_NAME_SECRET_A", output)
        self.assertNotIn("SOURCE_TOKEN_SECRET", output)
        self.assertNotIn("TOKEN_SECRET", output)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        entry = state["sid-a"]
        self.assertEqual(entry["last_error"], "HTTPError")
        self.assertEqual(entry["fail_count"], 1)
        self.assertEqual(entry["last_attempt_ms"], self.NOW * 1000)
        self.assertEqual(entry["retry_at_ms"], self.NOW * 1000 + 3600 * 1000)
        self.assertEqual(self.state_file.stat().st_mode & 0o777, 0o600)

        # A second run before retry_at_ms must not bypass backoff.
        self.refresh.reset_mock()
        self.stdout.truncate(0)
        self.stdout.seek(0)
        self.assertEqual(r.main(), 0)
        self.refresh.assert_not_called()
        self.assertIn("DUE 0 SELECTED 0", self.stdout.getvalue())

    def test_second_failure_extends_backoff(self):
        self.refresh.side_effect = http_error(400)
        self.assertEqual(r.main(), 0)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        retry_at = state["sid-a"]["retry_at_ms"]
        with patch.object(r.time, "time", return_value=retry_at / 1000):
            self.assertEqual(r.main(), 0)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["sid-a"]["fail_count"], 2)
        self.assertEqual(state["sid-a"]["retry_at_ms"], retry_at + 7200 * 1000)

    def test_failure_does_not_block_other_sources(self):
        self.subscriptions = [
            dict(self.subscriptions[0], id="sid-bad", name="A_bad"),
            dict(self.subscriptions[0], id="sid-good", name="B_good"),
        ]

        def refresh(_opener, sid):
            if sid == "sid-bad":
                raise http_error(403)
            return {"nodeCount": 3, "changed": True}

        self.refresh.side_effect = refresh
        self.assertEqual(r.main(), 0)
        self.assertEqual(self.refresh.call_count, 2)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["sid-bad"]["fail_count"], 1)
        self.assertEqual(state["sid-good"]["fail_count"], 0)
        self.assertEqual(state["sid-good"]["retry_at_ms"], 0)
        self.assertEqual(state["sid-good"]["last_error"], "")
        output = self.stdout.getvalue()
        self.assertNotIn("A_bad", output)
        self.assertNotIn("B_good", output)
        self.assertNotIn("SOURCE_TOKEN_SECRET", output)

    def test_success_resets_old_failure_state(self):
        self.state_file.write_text(json.dumps({
            "sid-a": {
                "last_error": "HTTPError",
                "fail_count": 4,
                "last_attempt_ms": (self.NOW - 60) * 1000,
                "retry_at_ms": (self.NOW - 1) * 1000,
                "schedule": {"enabled": True, "hours": 6, "mode": "hours"},
            },
            "cursor": 0,
        }), encoding="utf-8")
        self.assertEqual(r.main(), 0)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        entry = state["sid-a"]
        self.assertEqual(entry["last_error"], "")
        self.assertEqual(entry["fail_count"], 0)
        self.assertEqual(entry["retry_at_ms"], 0)
        self.assertEqual(entry["last_node_count"], 3)

    def test_old_state_without_retry_fields_is_still_honored(self):
        self.state_file.write_text(json.dumps({
            "sid-a": {
                "last_error": "HTTPError",
                "last_attempt_ms": (self.NOW - 600) * 1000,
                "schedule": {"enabled": True, "hours": 6, "mode": "hours"},
            },
            "cursor": 0,
        }), encoding="utf-8")
        self.refresh.side_effect = http_error(401)
        self.assertEqual(r.main(), 0)
        self.assertEqual(self.refresh.call_count, 1)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["sid-a"]["fail_count"], 1)
        self.assertEqual(state["sid-a"]["retry_at_ms"], self.NOW * 1000 + 3600 * 1000)

    def test_route_guard_failure_skips_before_login_or_state(self):
        with patch.object(r, "route_guard", return_value=False):
            self.assertEqual(r.main(), 0)
        self.assertIn("SKIP route-guard-failed", self.stdout.getvalue())
        self.get_json.assert_not_called()
        self.refresh.assert_not_called()
        self.assertFalse(self.state_file.exists())

    def test_route_guard_missing_is_false(self):
        with patch.object(r, "ROUTE_GUARD", self.root / "missing-guard"):
            self.assertFalse(REAL_ROUTE_GUARD())

    def test_429_retry_after_is_persisted_without_leaking(self):
        self.refresh.side_effect = http_error(429, {"Retry-After": "120"})
        self.assertEqual(r.main(), 0)
        state = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(state["sid-a"]["retry_at_ms"], self.NOW * 1000 + 120 * 1000)
        self.assertNotIn("SOURCE_NAME_SECRET_A", self.stdout.getvalue())
        self.assertNotIn("SOURCE_TOKEN_SECRET", self.stdout.getvalue())

    def test_atomic_json_sets_0600_even_when_replacing_existing_file(self):
        target = self.root / "nested" / "state.json"
        target.parent.mkdir(mode=0o755)
        target.write_text("{}", encoding="utf-8")
        target.chmod(0o644)
        r.atomic_json(target, {"ok": True})
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True})
        self.assertEqual(list(target.parent.glob(".state.json.*")), [])


if __name__ == "__main__":
    unittest.main()
