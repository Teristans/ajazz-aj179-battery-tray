"""诊断报告渲染与范围约束的离线测试。"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import probe_hid  # noqa: E402


class DiagReportTest(unittest.TestCase):
    def test_supported_vids_are_only_two_models(self) -> None:
        self.assertEqual(set(probe_hid.KNOWN_VIDS), {0x3151, 0x7768})
        self.assertIn("AJ179 APEX", probe_hid.KNOWN_VIDS[0x3151])
        self.assertIn("AJ159 星闪版", probe_hid.KNOWN_VIDS[0x7768])

    def test_report_text_handles_missing_percent_and_state(self) -> None:
        self.assertEqual(probe_hid._pct_text(None), "—")
        self.assertEqual(probe_hid._pct_text(92), "92%")
        report = {
            "generated_at": "2026-12-23 22:00:00",
            "environment": {"os": "Windows", "python": "3.13", "project_dir": "AJ179-Battery"},
            "verdict": "检测到 AJ179 APEX：使用中，电量 92%",
            "status": {
                "model": "AJ179 APEX",
                "protocol": "sonix",
                "state": "wireless",
                "percent": 92,
                "charging": False,
                "clock_available": True,
                "raw": "05 00 00 5c 01 00",
            },
            "config": {"low_threshold": "20%", "poll_seconds": "60 秒", "clock_sync": "开"},
            "devices": [],
            "vendor_probe": [],
            "error_log": [],
            "note": "只读报告",
        }
        text = probe_hid.render_report_text(report)
        self.assertIn("AJ179 APEX", text)
        self.assertIn("电量=92%", text)
        self.assertIn("刷新间隔=60 秒", text)
        self.assertNotIn("None", text)


if __name__ == "__main__":
    unittest.main()
