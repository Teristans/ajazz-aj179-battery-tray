"""低电量提醒策略的离线测试，不需要鼠标。"""

from __future__ import annotations

import unittest

import alerts


class AlertPolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.p = alerts.AlertPolicy(threshold=20)

    def test_low_alert_fires_once(self) -> None:
        self.assertIsNone(self.p.on_sample("wireless", 21))
        alert = self.p.on_sample("wireless", 20)
        self.assertEqual((alert.kind, alert.percent), ("low", 20))
        self.assertIsNone(self.p.on_sample("wireless", 19))
        self.assertIsNone(self.p.on_sample("wireless", 18))

    def test_small_fluctuation_does_not_spam(self) -> None:
        """回升 1-2 个点不应重新武装，避免在 20% 附近反复弹窗。"""
        self.assertIsNotNone(self.p.on_sample("wireless", 20))
        self.assertIsNone(self.p.on_sample("wireless", 21))
        self.assertIsNone(self.p.on_sample("wireless", 22))
        self.assertIsNone(self.p.on_sample("wireless", 20))

    def test_rise_above_threshold_plus_10_rearms(self) -> None:
        self.assertIsNotNone(self.p.on_sample("wireless", 20))
        self.assertIsNone(self.p.on_sample("wireless", 30))  # 只到 30 不算超过 20+10
        self.assertIsNone(self.p.on_sample("wireless", 20))
        self.assertIsNone(self.p.on_sample("wireless", 31))  # 超过 30 才重新武装
        self.assertIsNone(self.p.on_sample("wireless", 25))
        self.assertIsNotNone(self.p.on_sample("wireless", 20))

    def test_sleeping_and_missing_readings_do_not_reset_latch(self) -> None:
        self.assertIsNotNone(self.p.on_sample("wireless", 19))
        self.assertIsNone(self.p.on_sample("sleeping", None, fresh=False))
        self.assertIsNone(self.p.on_sample("absent", None, fresh=False))
        # 醒来后仍是低电，不能再次提醒
        self.assertIsNone(self.p.on_sample("wireless", 19))

    def test_charging_rearms_without_low_alert(self) -> None:
        self.assertIsNotNone(self.p.on_sample("wireless", 19))
        # 充电中即使读到低百分比也不弹低电
        self.assertIsNone(self.p.on_sample("charging", 18, charging=True))
        # 拔线后重新武装，再掉到阈值仍会提醒
        self.assertEqual(self.p.on_sample("wireless", 20).kind, "low")

    def test_tiered_critical_and_emergency_once(self) -> None:
        self.assertEqual(self.p.on_sample("wireless", 20).kind, "low")
        self.assertEqual(self.p.on_sample("wireless", 10).kind, "critical")
        self.assertIsNone(self.p.on_sample("wireless", 9))
        self.assertEqual(self.p.on_sample("wireless", 5).kind, "emergency")
        self.assertIsNone(self.p.on_sample("wireless", 3))

    def test_jump_straight_to_emergency_does_not_repeat_lower_tiers(self) -> None:
        self.assertEqual(self.p.on_sample("wireless", 4).kind, "emergency")
        self.assertIsNone(self.p.on_sample("wireless", 4))

    def test_threshold_below_critical_has_no_critical_tier(self) -> None:
        self.p = alerts.AlertPolicy(threshold=10)
        self.assertEqual(self.p.on_sample("wireless", 10).kind, "low")
        self.assertIsNone(self.p.on_sample("wireless", 8))
        self.assertEqual(self.p.on_sample("wireless", 5).kind, "emergency")

    def test_disabled_threshold_never_alerts(self) -> None:
        self.p = alerts.AlertPolicy(threshold=alerts.DISABLED)
        for percent in (40, 20, 10, 5, 1):
            self.assertIsNone(self.p.on_sample("wireless", percent))

    def test_invalid_percent_ignored(self) -> None:
        self.assertIsNone(self.p.on_sample("wireless", None))
        self.assertIsNone(self.p.on_sample("wireless", 101))
        self.assertIsNone(self.p.on_sample("wireless", -1))

    def test_charged_alerts_once_when_seen_crossing_to_full(self) -> None:
        self.assertIsNone(self.p.on_sample("charging", 99, charging=True))
        alert = self.p.on_sample("charging", 100, charging=True)
        self.assertEqual((alert.kind, alert.percent), ("charged", 100))
        self.assertIsNone(self.p.on_sample("charging", 100, charging=True))
        # 拔线后重新武装
        self.assertIsNone(self.p.on_sample("wireless", 100))
        self.assertIsNone(self.p.on_sample("charging", 99, charging=True))
        self.assertEqual(self.p.on_sample("charging", 100, charging=True).kind, "charged")

    def test_already_full_at_startup_does_not_alert(self) -> None:
        self.assertIsNone(self.p.on_sample("charging", 100, charging=True))
        self.assertIsNone(self.p.on_sample("charging", 100, charging=True))
        # 拔线再充一次（从 99 -> 100）才提醒
        self.assertIsNone(self.p.on_sample("wireless", 99))
        self.assertIsNone(self.p.on_sample("charging", 99, charging=True))
        self.assertEqual(self.p.on_sample("charging", 100, charging=True).kind, "charged")

    def test_normalize_threshold(self) -> None:
        self.assertEqual(alerts.normalize_threshold(25), 25)
        self.assertEqual(alerts.normalize_threshold("15"), 15)
        self.assertEqual(alerts.normalize_threshold(0), 0)
        self.assertEqual(alerts.normalize_threshold(21), 20)  # 不支持的值回落默认
        self.assertEqual(alerts.normalize_threshold("bad"), 20)
        self.assertEqual(alerts.normalize_threshold(None), 20)

    def test_notify_text(self) -> None:
        title, body = alerts.notify_text(alerts.Alert("low", 18, 20))
        self.assertIn("18%", body)
        self.assertIn("低", title)
        title, body = alerts.notify_text(alerts.Alert("charged", 100, 20))
        self.assertIn("充满", title)


class AlertReminderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.r = alerts.AlertReminder(remind_after=180, max_reminders=1)

    def test_reminds_once_after_delay_if_still_low(self) -> None:
        self.r.submit(alerts.Alert("low", 19, 20), now=1000)
        self.assertIsNone(self.r.observe("wireless", 19, charging=False, fresh=True, now=1100))
        rem = self.r.observe("wireless", 18, charging=False, fresh=True, now=1200)
        self.assertIsNotNone(rem)
        self.assertEqual((rem.kind, rem.percent), ("low", 18))
        # 只补发一次
        self.assertIsNone(self.r.observe("wireless", 18, charging=False, fresh=True, now=2000))

    def test_charging_cancels_pending_reminder(self) -> None:
        self.r.submit(alerts.Alert("low", 19, 20), now=0)
        self.assertIsNone(self.r.observe("charging", 19, charging=True, fresh=True, now=300))
        self.assertIsNone(self.r.observe("wireless", 10, charging=False, fresh=True, now=400))

    def test_recovery_above_threshold_cancels(self) -> None:
        self.r.submit(alerts.Alert("low", 19, 20), now=0)
        self.assertIsNone(self.r.observe("wireless", 25, charging=False, fresh=True, now=50))
        self.assertIsNone(self.r.observe("wireless", 18, charging=False, fresh=True, now=500))

    def test_sleeping_pauses_but_does_not_fire(self) -> None:
        self.r.submit(alerts.Alert("low", 19, 20), now=0)
        self.assertIsNone(self.r.observe("sleeping", None, charging=False, fresh=False, now=300))
        rem = self.r.observe("wireless", 19, charging=False, fresh=True, now=400)
        self.assertIsNotNone(rem)

    def test_new_alert_replaces_pending(self) -> None:
        self.r.submit(alerts.Alert("low", 19, 20), now=0)
        self.r.submit(alerts.Alert("critical", 10, 20), now=100)
        self.assertIsNone(self.r.observe("wireless", 9, charging=False, fresh=True, now=200))
        rem = self.r.observe("wireless", 9, charging=False, fresh=True, now=300)
        self.assertEqual(rem.kind, "critical")

    def test_charged_alert_not_reminded(self) -> None:
        self.r.submit(alerts.Alert("charged", 100, 20), now=0)
        self.assertIsNone(self.r.observe("wireless", 10, charging=False, fresh=True, now=500))


if __name__ == "__main__":
    unittest.main()
