"""托盘层纯逻辑的离线测试（不创建真实托盘/窗口）。"""

from __future__ import annotations

import tempfile
import threading
import time
import unittest
from pathlib import Path

import aj179_battery as core
import aj179_tray as tray
import alerts
import usage
from card import CardData


def bare_tray(tmp: str) -> tray.Tray:
    t = object.__new__(tray.Tray)
    t.current = None
    t.last = None
    t.config = {"clock_sync": True, "low_threshold": 20}
    t.tracker = usage.Tracker(Path(tmp) / "usage.json")
    t.clock_supported = True
    t.protocol = core.PROTO_SONIX
    t._clock_ok = False
    t._clock_at = None
    t._stop = threading.Event()
    t._wake = threading.Event()
    t._suspended = threading.Event()
    t._refresh_lock = threading.RLock()
    t._event_lock = threading.Lock()
    t._event_gen = 0
    t._notice_reminder = alerts.AlertReminder()
    return t


class CardDataTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.t = bare_tray(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_wireless_card(self) -> None:
        now = time.time()
        self.t.current = core.Status(
            core.STATE_WIRELESS, percent=77, product="AJAZZ 2.4G 8K",
            protocol=core.PROTO_SONIX, timestamp=now,
        )
        self.t.tracker.on_sample(core.STATE_WIRELESS, 77, now=now)
        self.t.tracker.on_sample(core.STATE_WIRELESS, 76, now=now + 60)
        data = self.t._build_card_data()
        self.assertIsInstance(data, CardData)
        self.assertEqual(data.device, "AJ179 APEX")
        self.assertEqual(data.percent, 77)
        self.assertFalse(data.dim)
        self.assertEqual(data.clock_text, "尚未同步")
        self.assertEqual(data.protocol_text, "2.4G 无线")
        self.assertEqual(data.alert_text, "低电提醒 20%")
        self.assertEqual(data.charge_end_text, "未观察到")
        self.assertIn("1 分钟", data.usage_text)

    def test_nearlink_hides_clock_and_shows_protocol(self) -> None:
        self.t.protocol = core.PROTO_NEARLINK
        self.t.clock_supported = False
        self.t.current = core.Status(
            core.STATE_WIRELESS, percent=88, product="AJAZZ NearLink",
            protocol=core.PROTO_NEARLINK,
        )
        data = self.t._build_card_data()
        self.assertEqual(data.device, "AJ159 星闪版")
        self.assertEqual(data.clock_text, "")
        self.assertEqual(data.protocol_text, "NearLink 星闪")
        self.assertEqual(data.alert_text, "低电提醒 20%")

    def test_sleeping_card_uses_recent_reading_dimmed(self) -> None:
        now = time.time()
        self.t.last = core.Status(core.STATE_WIRELESS, percent=64, timestamp=now - 10)
        self.t.current = core.Status(core.STATE_SLEEPING, timestamp=now)
        data = self.t._build_card_data()
        self.assertEqual(data.state, core.STATE_SLEEPING)
        self.assertEqual(data.percent, 64)
        self.assertTrue(data.dim)

    def test_sleeping_card_drops_stale_reading(self) -> None:
        now = time.time()
        self.t.last = core.Status(core.STATE_WIRELESS, percent=64, timestamp=now - tray.GRACE_SECONDS - 1)
        self.t.current = core.Status(core.STATE_SLEEPING, timestamp=now)
        data = self.t._build_card_data()
        self.assertIsNone(data.percent)
        self.assertFalse(data.dim)

    def test_disabled_alert_text(self) -> None:
        self.t.config["low_threshold"] = 0
        self.t.current = core.Status(core.STATE_ABSENT)
        self.assertEqual(self.t._build_card_data().alert_text, "低电提醒已关闭")

    def test_has_reading(self) -> None:
        self.assertFalse(self.t._has_reading())
        self.t.current = core.Status(core.STATE_SLEEPING)
        self.assertFalse(self.t._has_reading())
        self.t.current = core.Status(core.STATE_CHARGING, percent=None)
        self.assertTrue(self.t._has_reading())

    def test_detail_text_includes_protocol(self) -> None:
        status = core.Status(core.STATE_WIRELESS, percent=50, product="AJAZZ NearLink", protocol=core.PROTO_NEARLINK)
        text = tray._detail_text(status, None, poll_seconds=60)
        self.assertIn("NearLink 星闪", text)
        self.assertIn("50%", text)
        self.assertIn("AJ159 星闪版", text)
        self.assertIn("刷新间隔：60 秒", text)

    def test_poll_seconds_normalization(self) -> None:
        self.assertEqual(tray.normalize_poll_seconds(30), 30)
        self.assertEqual(tray.normalize_poll_seconds("120"), 120)
        self.assertEqual(tray.normalize_poll_seconds(300), 300)
        self.assertEqual(tray.normalize_poll_seconds(45), tray.DEFAULT_POLL_SECONDS)
        self.assertEqual(tray.normalize_poll_seconds("bad"), tray.DEFAULT_POLL_SECONDS)
        self.assertEqual(tray.normalize_poll_seconds(None), tray.DEFAULT_POLL_SECONDS)
        self.assertEqual(tray.poll_label(120), "2 分钟")
        self.assertEqual(tray.poll_label(60), "60 秒")

    def test_card_never_shows_unknown_model_names(self) -> None:
        for protocol, expected in ((core.PROTO_SONIX, "AJ179 APEX"), (core.PROTO_NEARLINK, "AJ159 星闪版")):
            self.t.protocol = protocol
            self.t.current = core.Status(core.STATE_WIRELESS, percent=80, product="whatever", protocol=protocol)
            self.assertEqual(self.t._build_card_data().device, expected)
        # 未检测到设备时不编造型号
        self.t.current = core.Status(core.STATE_ABSENT)
        self.assertEqual(self.t._build_card_data().device, "未检测到设备")


class EventRefreshTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.t = bare_tray(self._tmp.name)
        self.calls = 0
        self.t.refresh = self._fake_refresh  # type: ignore[method-assign]

    def tearDown(self) -> None:
        self.t._stop.set()
        self._tmp.cleanup()

    def _fake_refresh(self, icon=None, item=None) -> None:
        self.calls += 1

    def test_event_refresh_stops_retrying_once_reading_returns(self) -> None:
        self.t.current = core.Status(core.STATE_WIRELESS, percent=80)
        self.t._schedule_event_refresh(0.02, (0.05, 0.05))
        time.sleep(0.25)
        self.assertEqual(self.calls, 1)

    def test_event_refresh_retries_while_sleeping(self) -> None:
        self.t.current = core.Status(core.STATE_SLEEPING)
        self.t._schedule_event_refresh(0.02, (0.03, 0.03))
        time.sleep(0.25)
        self.assertEqual(self.calls, 3)

    def test_newer_event_cancels_pending_older_one(self) -> None:
        self.t.current = core.Status(core.STATE_SLEEPING)
        self.t._schedule_event_refresh(0.08, (0.05, 0.05))
        self.t._schedule_event_refresh(0.02, ())
        time.sleep(0.25)
        self.assertEqual(self.calls, 1)

    def test_suspended_skips_event_refresh_and_refresh(self) -> None:
        self.t.current = core.Status(core.STATE_SLEEPING)
        self.t._on_suspend()
        self.assertTrue(self.t._suspended.is_set())
        self.t._schedule_event_refresh(0.02, (0.03, 0.03))
        time.sleep(0.2)
        self.assertEqual(self.calls, 0)



class SuspendTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.t = bare_tray(self._tmp.name)
        self.t.clock_supported = False

    def tearDown(self) -> None:
        self.t._stop.set()
        self._tmp.cleanup()

    def test_refresh_skips_hid_io_while_suspended(self) -> None:
        calls = []
        self.t._refresh_locked = lambda: calls.append(1)  # type: ignore[method-assign]
        self.t._on_suspend()
        self.t.refresh()
        self.assertEqual(calls, [])
        self.assertTrue(self.t._wake.is_set())  # 唤醒循环重新评估挂起状态

    def test_resume_clears_suspension(self) -> None:
        calls = []
        self.t._refresh_locked = lambda: calls.append(1)  # type: ignore[method-assign]
        self.t._on_suspend()
        self.t._on_resume()
        self.assertFalse(self.t._suspended.is_set())
        self.t.refresh()
        self.assertEqual(calls, [1])

    def test_suspend_increments_generation_to_cancel_event_refresh(self) -> None:
        self.t._on_suspend()
        self.assertEqual(self.t._event_gen, 1)


if __name__ == "__main__":
    unittest.main()
