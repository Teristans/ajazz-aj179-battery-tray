"""视觉语义与卡片渲染的离线测试（不需要硬件/窗口）。"""

from __future__ import annotations

import unittest

from PIL import Image

import theme
from card import CONTENT_H, CONTENT_W, CardData, render_card


class ThemeTest(unittest.TestCase):
    def test_model_names_limited_to_two_supported_models(self) -> None:
        self.assertEqual(theme.model_name("sonix"), "AJ179 APEX")
        self.assertEqual(theme.model_name("nearlink"), "AJ159 星闪版")
        self.assertEqual(theme.model_name(""), "")
        self.assertEqual(theme.model_name("unknown"), "")

    def test_palettes_share_same_structure(self) -> None:
        dark, light = theme.PALETTES["dark"], theme.PALETTES["light"]
        self.assertEqual(set(dark), set(light))
        for key in theme.ACCENT_KEYS:
            self.assertIn(key, dark["accent"])
            self.assertIn(key, light["accent"])
            self.assertEqual(len(dark["accent"][key]), 2)
            self.assertEqual(len(light["accent"][key]), 2)

    def test_accent_key_matches_state_and_level(self) -> None:
        self.assertEqual(theme.accent_key("wireless", 80), "green")
        self.assertEqual(theme.accent_key("wireless", 45), "amber")
        self.assertEqual(theme.accent_key("wireless", 15), "red")
        self.assertEqual(theme.accent_key("charging", 15), "blue")
        self.assertEqual(theme.accent_key("wireless", 15, dim=True), "gray")
        self.assertEqual(theme.accent_key("wireless", None), "gray")


class CardRenderTest(unittest.TestCase):
    def _render(self, theme_name: str, **kwargs) -> Image.Image:
        return render_card(CardData(**kwargs), theme_name)

    def test_renders_all_states_in_both_themes(self) -> None:
        cases = [
            dict(device="AJ179 APEX", state="wireless", percent=92, usage_text="2 小时 15 分",
                 charge_end_text="11-22 00:18", clock_text="已同步 · 22:30:05",
                 updated_at="22:30:05", alert_text="低电提醒 20%"),
            dict(device="AJ159 星闪版", state="charging", percent=64, protocol_text="NearLink 星闪",
                 updated_at="22:30:05", alert_text="低电提醒 20%"),
            dict(device="AJ179 APEX", state="sleeping", percent=76, dim=True,
                 updated_at="21:58:12", alert_text="低电提醒 20%"),
            dict(device="未检测到设备", state="absent", percent=None, updated_at="",
                 alert_text="低电提醒已关闭"),
        ]
        for theme_name in ("dark", "light"):
            for kwargs in cases:
                img = self._render(theme_name, **kwargs)
                self.assertEqual(img.mode, "RGBA")
                self.assertEqual(img.size, (CONTENT_W + 48, CONTENT_H + 48))

    def test_three_digit_percent_and_empty_state_render(self) -> None:
        img = render_card(
            CardData(device="AJ179 APEX", state="charging", percent=100, usage_text="0 分钟"),
            "dark",
        )
        self.assertEqual(img.size, (CONTENT_W + 48, CONTENT_H + 48))
        # 100% 与 15% 的强调色应该不同
        low = render_card(CardData(device="AJ179 APEX", state="wireless", percent=15), "dark")
        self.assertNotEqual(img.tobytes(), low.tobytes())


if __name__ == "__main__":
    unittest.main()
