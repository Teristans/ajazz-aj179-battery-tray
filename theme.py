"""统一视觉语义：仅覆盖本项目支持的两款鼠标。

卡片（亮/暗主题）、托盘图标与文案共用同一套语义色与型号名称，
避免各处各调颜色导致风格漂移。
"""

from __future__ import annotations

# 仅两款受支持型号；协议字符串来自 aj179_battery。
MODEL_NAMES = {
    "sonix": "AJ179 APEX",
    "nearlink": "AJ159 星闪版",
}

ACCENT_KEYS = ("green", "amber", "red", "blue", "gray")


def model_name(protocol: str | None) -> str:
    return MODEL_NAMES.get((protocol or "").strip().lower(), "")


def accent_key(state: str, percent: int | None, dim: bool = False) -> str:
    """状态 + 电量 -> 语义色键；卡片环、进度、状态胶囊共用。"""
    if dim or percent is None:
        return "gray"
    if state == "charging":
        return "blue"
    if percent <= 20:
        return "red"
    if percent <= 50:
        return "amber"
    return "green"


PALETTES = {
    "dark": {
        "bg_top": (37, 39, 46),
        "bg_bottom": (25, 27, 32),
        "border": (66, 70, 82),
        "divider": (49, 52, 62),
        "rule": (46, 49, 58),
        "text": (244, 246, 250),
        "muted": (158, 164, 178),
        "faint": (124, 131, 146),
        "track": (53, 57, 68),
        "shadow_far": 150,
        "shadow_near": 72,
        "glow_alpha": 24,
        "chip_mix": 0.17,
        "accent": {
            "green": ((46, 192, 114), (104, 228, 154)),
            "amber": ((232, 158, 44), (255, 200, 108)),
            "red": ((238, 84, 92), (255, 136, 124)),
            "blue": ((54, 152, 250), (124, 202, 255)),
            "gray": ((148, 154, 168), (196, 202, 216)),
        },
    },
    "light": {
        "bg_top": (255, 255, 255),
        "bg_bottom": (243, 245, 250),
        "border": (217, 222, 232),
        "divider": (225, 229, 238),
        "rule": (229, 233, 241),
        "text": (24, 28, 36),
        "muted": (96, 103, 118),
        "faint": (120, 127, 141),
        "track": (224, 229, 238),
        "shadow_far": 56,
        "shadow_near": 30,
        "glow_alpha": 22,
        "chip_mix": 0.12,
        "accent": {
            "green": ((20, 150, 84), (44, 182, 110)),
            "amber": ((196, 112, 8), (230, 150, 40)),
            "red": ((206, 48, 56), (236, 86, 88)),
            "blue": ((0, 112, 232), (42, 148, 248)),
            "gray": ((120, 126, 140), (160, 166, 178)),
        },
    },
}

# 托盘图标在亮/暗任务栏上都需清晰，取值与卡片同色相、略深一档。
ICON_COLORS = {
    "ok": (36, 168, 86),
    "mid": (208, 122, 8),
    "low": (218, 50, 54),
    "charge": (0, 118, 240),
    "unknown": (128, 128, 134),
    "dim": (144, 144, 150),
}
