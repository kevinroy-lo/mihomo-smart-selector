#!/usr/bin/env python3
"""Refresh disabled Open-Box source subscriptions for Steward.

Open-Box uses ``enabled`` to decide which subscriptions enter its kernel. The
Steward deployment intentionally keeps original sources disabled to avoid
loading the full upstream catalog into the kernel, but disabled records still
need their remote content refreshed before the publisher reads them. This
small host-side scheduler calls the official subscription refresh endpoint and
never enables the source subscriptions.
"""
from __future__ import annotations

import fcntl
import email.utils
import json
import os
import pathlib
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
import http.cookiejar
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(os.environ.get("STEWARD_ROOT", "/vol1/1000/Docker/node-steward"))
BASE = os.environ.get("OPENBOX_BASE_URL", "http://192.168.3.1:3036").rstrip("/")
PASSWORD_FILE = pathlib.Path(
    os.environ.get("OPENBOX_PASSWORD_FILE", str(ROOT / "private/openbox-password"))
)
STATE_FILE = pathlib.Path(
    os.environ.get(
        "OPENBOX_REFRESH_STATE_FILE",
        str(ROOT / "state/openbox-subscription-refresh.json"),
    )
)
BACKUP_DIR = pathlib.Path(
    os.environ.get(
        "OPENBOX_REFRESH_BACKUP_DIR",
        str(ROOT / "backups/subscription-auto-update"),
    )
)
LOCK_FILE = pathlib.Path(
    os.environ.get(
        "OPENBOX_REFRESH_LOCK_FILE",
        "/run/openbox-disabled-subscription-refresh.lock",
    )
)
ROUTE_GUARD = pathlib.Path(
    os.environ.get(
        "OPENBOX_ROUTE_GUARD", "/root/scripts/openbox-lan-route-guard.sh"
    )
)
DEFAULT_HOURS = max(1, int(os.environ.get("OPENBOX_REFRESH_DEFAULT_HOURS", "6")))
MAX_REFRESHES = max(1, int(os.environ.get("OPENBOX_REFRESH_MAX_PER_RUN", "4")))
RETRY_SECONDS = max(60, int(os.environ.get("OPENBOX_REFRESH_RETRY_SECONDS", "600")))
PERMANENT_HTTP_CODES = frozenset({400, 401, 403, 404, 410})
PERMANENT_RETRY_BASE_SECONDS = 3600
TRANSIENT_RETRY_BASE_SECONDS = 300
TRANSIENT_RETRY_MAX_SECONDS = 3600
MAX_RETRY_SECONDS = 86400
MIN_RETRY_AFTER_SECONDS = 60
TZ = timezone(timedelta(hours=8), name="Asia/Shanghai")
OUTPUT_SUBSCRIPTION = "NodeSteward高可用"


def _safe_int(value: object, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _attempt_number(attempt: object) -> int:
    return max(1, _safe_int(attempt, 1))


def _exponential_delay(base: int, attempt: object, cap: int) -> int:
    exponent = min(20, _attempt_number(attempt) - 1)
    return min(cap, base * (2 ** exponent))


def _header_value(headers: object, name: str) -> object:
    if headers is None:
        return None
    try:
        value = headers.get(name)
        if value is not None:
            return value
        value = headers.get(name.lower())
        if value is not None:
            return value
    except (AttributeError, TypeError):
        pass
    try:
        for key, value in headers.items():
            if str(key).lower() == name.lower():
                return value
    except (AttributeError, TypeError):
        pass
    return None


def _retry_after_seconds(value: object) -> int | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        seconds = int(text)
    except (TypeError, ValueError):
        try:
            parsed = email.utils.parsedate_to_datetime(text)
            if parsed is None:
                return None
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            seconds = int(parsed.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError):
            return None
    seconds = max(0, min(MAX_RETRY_SECONDS, seconds))
    return max(MIN_RETRY_AFTER_SECONDS, seconds)


def retry_delay_seconds(exc: Exception, attempt: int) -> int:
    """Classify a refresh failure and return a bounded retry delay."""
    if isinstance(exc, urllib.error.HTTPError):
        code = _safe_int(getattr(exc, "code", 0), 0)
        if code == 429:
            seconds = _retry_after_seconds(
                _header_value(getattr(exc, "headers", None), "Retry-After")
            )
            if seconds is not None:
                return seconds
            return _exponential_delay(
                TRANSIENT_RETRY_BASE_SECONDS, attempt, TRANSIENT_RETRY_MAX_SECONDS
            )
        if code in PERMANENT_HTTP_CODES:
            return _exponential_delay(
                PERMANENT_RETRY_BASE_SECONDS, attempt, MAX_RETRY_SECONDS
            )
        if 500 <= code < 600:
            return _exponential_delay(
                TRANSIENT_RETRY_BASE_SECONDS, attempt, TRANSIENT_RETRY_MAX_SECONDS
            )
    return _exponential_delay(
        TRANSIENT_RETRY_BASE_SECONDS, attempt, TRANSIENT_RETRY_MAX_SECONDS
    )


def retry_ready(item_state: dict, now_ms: int) -> bool:
    """Return whether a failed source is allowed to be attempted again."""
    if not isinstance(item_state, dict):
        return True
    if not item_state.get("last_error"):
        return True
    now = _safe_int(now_ms, 0)
    retry_at = _safe_int(item_state.get("retry_at_ms"), 0)
    if retry_at > 0:
        return now >= retry_at
    last_attempt = _safe_int(item_state.get("last_attempt_ms"), 0)
    if last_attempt <= 0:
        return True
    return now - last_attempt >= RETRY_SECONDS * 1000


def _error_label(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTPError:{_safe_int(getattr(exc, 'code', 0), 0)}"
    return type(exc).__name__


def atomic_json(path: pathlib.Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, separators=(",", ":"))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, path)
    finally:
        try:
            os.unlink(temp)
        except FileNotFoundError:
            pass


def route_guard() -> bool:
    if not ROUTE_GUARD.is_file() or not os.access(ROUTE_GUARD, os.X_OK):
        return False
    result = subprocess.run(
        [str(ROUTE_GUARD)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        check=False,
    )
    return result.returncode == 0


def opener_with_login() -> urllib.request.OpenerDirector:
    password = PASSWORD_FILE.read_text(encoding="utf-8").strip()
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar)
    )
    request = urllib.request.Request(
        f"{BASE}/api/auth/login",
        data=json.dumps({"password": password}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(request, timeout=12) as response:
        result = json.load(response)
    if result.get("authenticated") is not True:
        raise RuntimeError("Open-Box authentication failed")
    return opener


def get_json(opener: urllib.request.OpenerDirector, path: str) -> dict:
    with opener.open(BASE + path, timeout=30) as response:
        value = json.load(response)
    if not isinstance(value, dict):
        raise ValueError(f"unexpected response for {path}")
    return value


def patch_json(opener: urllib.request.OpenerDirector, path: str, payload: dict) -> dict:
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(payload, ensure_ascii=False).encode(),
        headers={"Content-Type": "application/json"},
        method="PATCH",
    )
    with opener.open(request, timeout=120) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError(f"unexpected PATCH response for {path}")
    return result


def refresh(opener: urllib.request.OpenerDirector, subscription_id: str) -> dict:
    request = urllib.request.Request(
        f"{BASE}/api/openbox/subscriptions/{subscription_id}/refresh",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with opener.open(request, timeout=180) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("unexpected refresh response")
    return result


def source_url(subscription: dict) -> str:
    urls = subscription.get("urls")
    if isinstance(urls, str):
        urls = [urls]
    if isinstance(urls, list):
        for item in urls:
            value = str(item or "").strip()
            if value:
                return value
    return str(subscription.get("url") or "").strip()


def schedule_for(subscription: dict) -> dict | None:
    auto = subscription.get("autoUpdate")
    if not isinstance(auto, dict):
        auto = {}
    if auto.get("enabled") is True:
        return dict(auto)
    # Remote source subscriptions without an explicit schedule get a
    # conservative six-hour schedule. Local content has no refreshable URL.
    if source_url(subscription):
        return {"enabled": True, "hours": DEFAULT_HOURS, "mode": "hours"}
    return None


def last_refresh_ms(subscription: dict, state: dict) -> int:
    item = state.get(str(subscription.get("id")), {})
    if not isinstance(item, dict):
        item = {}
    timestamps = []
    for key in ("last_success_ms", "last_attempt_ms"):
        value = _safe_int(item.get(key, 0), 0)
        if value > 0:
            timestamps.append(value)
    if timestamps:
        return max(timestamps)
    return _safe_int(subscription.get("updatedAt"), 0)


def is_due(subscription: dict, state: dict, now_ms: int) -> bool:
    auto = schedule_for(subscription)
    if not auto:
        return False
    last = last_refresh_ms(subscription, state)
    if last <= 0:
        return True
    last_dt = datetime.fromtimestamp(last / 1000, TZ)
    if auto.get("days"):
        days = max(1, int(auto.get("days") or 1))
        hour = min(23, max(0, int(auto.get("hour", 4))))
        candidate = last_dt.replace(hour=hour, minute=0, second=0, microsecond=0)
        while candidate.timestamp() * 1000 <= last:
            candidate += timedelta(days=days)
        return now_ms >= int(candidate.timestamp() * 1000)
    hours = max(1, int(auto.get("hours") or DEFAULT_HOURS))
    return now_ms - last >= hours * 3600 * 1000


def is_candidate(subscription: dict, state: dict, now_ms: int, forced: bool) -> bool:
    """Apply retry policy uniformly to forced and scheduled paths."""
    item_state = state.get(str(subscription.get("id")), {})
    if not isinstance(item_state, dict):
        item_state = {}
    if not retry_ready(item_state, now_ms):
        return False
    if forced:
        return True
    if item_state.get("last_error"):
        return True
    if is_due(subscription, state, now_ms):
        last_attempt = _safe_int(item_state.get("last_attempt_ms"), 0)
        return now_ms - last_attempt >= RETRY_SECONDS * 1000
    return False


def main() -> int:
    if not route_guard():
        print("SKIP route-guard-failed", flush=True)
        return 0
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("SKIP lock-held", flush=True)
            return 0

        opener = opener_with_login()
        subscriptions_payload = get_json(opener, "/api/openbox/subscriptions")
        subscriptions = subscriptions_payload.get("subscriptions", [])
        if not isinstance(subscriptions, list):
            raise ValueError("subscriptions is not a list")
        by_id = {
            str(item.get("id")): item
            for item in subscriptions
            if isinstance(item, dict) and item.get("id")
        }
        state = {}
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if not isinstance(state, dict):
                state = {}
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            state = {}
        for key, value in list(state.items()):
            if key != "cursor" and not isinstance(value, dict):
                state[key] = {}

        force_ids: set[str] = set()
        # Make the schedule visible in Open-Box while keeping source loading
        # disabled. This PATCH changes only autoUpdate, never enabled.
        changed_schedule = []
        for subscription in subscriptions:
            if not isinstance(subscription, dict):
                continue
            if subscription.get("name") == OUTPUT_SUBSCRIPTION:
                continue
            if subscription.get("enabled") is not False or not source_url(subscription):
                continue
            desired = schedule_for(subscription)
            if desired is None or subscription.get("autoUpdate") == desired:
                continue
            changed_schedule.append((subscription, desired))
        if changed_schedule:
            BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            backup = BACKUP_DIR / f"subscriptions-before-schedule-{time.strftime('%Y%m%d-%H%M%S')}.json"
            atomic_json(backup, subscriptions_payload)
            os.chmod(backup, 0o600)
            for subscription, desired in changed_schedule:
                patch_json(
                    opener,
                    f"/api/openbox/subscriptions/{subscription['id']}",
                    {"autoUpdate": desired},
                )
                # A newly materialized schedule has never been honored by the
                # local scheduler; refresh it once immediately rather than
                # waiting for the next interval.
                force_ids.add(str(subscription["id"]))
            subscriptions = get_json(opener, "/api/openbox/subscriptions").get("subscriptions", [])
            by_id = {
                str(item.get("id")): item
                for item in subscriptions
                if isinstance(item, dict) and item.get("id")
            }
            print(f"SCHEDULED {len(changed_schedule)} disabled URL subscriptions", flush=True)

        now_ms = int(time.time() * 1000)
        # A schedule becomes active only after this host scheduler has
        # successfully refreshed the source once. This makes the first run
        # after installation cover every disabled URL source, even when
        # Open-Box's autoUpdate field was already present before this state
        # file existed.
        for subscription in subscriptions:
            if not isinstance(subscription, dict):
                continue
            if subscription.get("name") == OUTPUT_SUBSCRIPTION:
                continue
            if subscription.get("enabled") is not False or not source_url(subscription):
                continue
            desired = schedule_for(subscription)
            sid = str(subscription["id"])
            item_state = state.get(sid)
            if not isinstance(item_state, dict):
                item_state = {}
            if desired and item_state.get("schedule") != desired:
                force_ids.add(sid)

        candidates = []
        for subscription in subscriptions:
            if not isinstance(subscription, dict):
                continue
            if subscription.get("name") == OUTPUT_SUBSCRIPTION:
                continue
            if subscription.get("enabled") is not False or not source_url(subscription):
                continue
            sid = str(subscription["id"])
            if is_candidate(subscription, state, now_ms, sid in force_ids):
                candidates.append(subscription)

        cursor = _safe_int(state.get("cursor"), 0)
        candidates.sort(key=lambda item: (last_refresh_ms(item, state), str(item.get("name"))) )
        if candidates:
            offset = cursor % len(candidates)
            candidates = candidates[offset:] + candidates[:offset]
        selected = candidates[:MAX_REFRESHES]
        print(
            "DUE", len(candidates), "SELECTED", len(selected), flush=True,
        )

        for subscription in selected:
            sid = str(subscription["id"])
            entry = state.get(sid)
            if not isinstance(entry, dict):
                entry = {}
                state[sid] = entry
            entry["last_attempt_ms"] = int(time.time() * 1000)
            try:
                result = refresh(opener, sid)
                after_payload = get_json(opener, "/api/openbox/subscriptions")
                after = next(
                    item for item in after_payload.get("subscriptions", [])
                    if str(item.get("id")) == sid
                )
                expected_count = result.get("nodeCount")
                if expected_count is not None and int(after.get("nodeCount", -1)) != int(expected_count):
                    raise RuntimeError("refresh readback nodeCount mismatch")
                entry.update(
                    last_success_ms=int(time.time() * 1000),
                    last_node_count=int(after.get("nodeCount", 0) or 0),
                    last_error="",
                    fail_count=0,
                    retry_at_ms=0,
                    schedule=schedule_for(after),
                )
                print(
                    "REFRESHED",
                    "nodes", after.get("nodeCount"),
                    "changed", result.get("changed"),
                    "enabled", after.get("enabled"),
                    flush=True,
                )
            except Exception as exc:
                entry["last_error"] = type(exc).__name__
                attempt = max(1, _safe_int(entry.get("fail_count"), 0) + 1)
                entry["fail_count"] = attempt
                delay = retry_delay_seconds(exc, attempt)
                entry["retry_at_ms"] = int(time.time() * 1000) + delay * 1000
                print(
                    "FAILED", _error_label(exc),
                    "retry_in", delay,
                    flush=True,
                )
        state["cursor"] = cursor + len(selected)
        atomic_json(STATE_FILE, state)
        print("DONE", flush=True)
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, urllib.error.URLError) as exc:
        print("ERROR", _error_label(exc), flush=True)
        raise SystemExit(1)
