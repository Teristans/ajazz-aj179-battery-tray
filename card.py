"""电量卡片的离线渲染（Pillow）。

只负责把 CardData 画成 RGBA 图片，不碰窗口；win_host.py 负责把它贴到
无边框的分层窗口上。2 倍超采样后缩回，圆角、环形进度条和文字边缘都平滑。
"""

from __future__ import annotations

import functools
import math
import os
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFilter, ImageFont

CONTENT_W, CONTENT_H = 372, 262
SHADOW_PAD = 22
SS = 2
IMAGE_W = CONTENT_W + 2 * SHADOW_PAD
IMAGE_H = CONTENT_H + 2 * SHADOW_PAD

UI_FONTS = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\segoeui.ttf"]
UI_BOLD_FONTS = [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\segoeuib.ttf"]
DIGIT_FONTS = [
    r"C:\Windows\Fonts\seguisb.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\bahnschrift.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
]

THEMES = {
    "dark": {
        "bg": (30, 30, 34, 255),
        "border": (54, 54, 59, 255),
        "divider": (48, 48, 53, 255),
        "text": (246, 246, 248, 255),
        "muted": (158, 158, 168, 255),
        "faint": (122, 122, 132, 255),
        "track": (58, 58, 63, 255),
        "chip_mix": 0.20,
        "shadow": 115,
        "green": (60, 204, 120, 255),
        "amber": (255, 174, 52, 255),
        "red": (255, 92, 92, 255),
        "blue": (84, 170, 255, 255),
        "gray": (152, 152, 160, 255),
    },
    "light": {
        "bg": (250, 250, 252, 255),
        "border": (224, 224, 229, 255),
        "divider": (230, 230, 234, 255),
        "text": (26, 26, 30, 255),
        "muted": (106, 106, 116, 255),
        "faint": (140, 140, 150, 255),
        "track": (228, 228, 232, 255),
        "chip_mix": 0.15,
        "shadow": 62,
        "green": (20, 156, 84, 255),
        "amber": (206, 120, 10, 255),
        "red": (216, 50, 50, 255),
        "blue": (0, 120, 235, 255),
        "gray": (132, 132, 140, 255),
    },
}

STATE_LABELS = {
    "wireless": "放电中",
    "charging": "充电中",
    "sleeping": "休眠中",
    "absent": "未连接",
}


@dataclass
class CardData:
    title: str = "AJAZZ 电量"
    device: str = ""
    state: str = "absent"
    percent: int | None = None
    dim: bool = False
    usage_text: str = "本次启动开始计时"
    charge_end_text: str = "未观察到"
    clock_text: str = ""  # 非空时第三行显示底座时钟，否则显示连接方式
    protocol_text: str = ""
    updated_at: str = ""
    alert_text: str = ""


@functools.lru_cache(maxsize=64)
def _font(paths: tuple[str, ...], size: int) -> ImageFont.FreeTypeFont:
    for path in paths:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _ellipsis(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> str:
    if draw.textlength(text, font=font) <= max_w:
        return text
    while len(text) > 1 and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


def _accent(pal: dict, state: str, percent: int | None, dim: bool) -> tuple[int, int, int, int]:
    if dim or percent is None:
        return pal["gray"]
    if state == "charging":
        return pal["blue"]
    if percent <= 20:
        return pal["red"]
    if percent <= 50:
        return pal["amber"]
    return pal["green"]


def _state_color(pal: dict, state: str) -> tuple[int, int, int, int]:
    if state == "wireless":
        return pal["green"]
    if state == "charging":
        return pal["blue"]
    return pal["gray"]


def render_card(data: CardData, theme: str = "dark") -> Image.Image:
    pal = THEMES.get(theme, THEMES["dark"])
    s = SS
    dx, dy = SHADOW_PAD, SHADOW_PAD
    full_w, full_h = IMAGE_W * s, IMAGE_H * s

    def px(x: float) -> int:
        return int(round((dx + x) * s))

    def py(y: float) -> int:
        return int(round((dy + y) * s))

    def sc(v: float) -> int:
        return max(1, int(round(v * s)))

    # ---- 阴影层 ----
    shadow = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle(
        [px(0), py(6), px(CONTENT_W), py(CONTENT_H + 6)],
        radius=sc(20),
        fill=(0, 0, 0, pal["shadow"]),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(sc(12)))

    # ---- 卡片 ----
    layer = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.rounded_rectangle(
        [px(0), py(0), px(CONTENT_W), py(CONTENT_H)],
        radius=sc(20),
        fill=pal["bg"],
        outline=pal["border"],
        width=sc(1),
    )

    # ---- 顶部：设备名 + 状态胶囊 ----
    f_device = _font(tuple(UI_BOLD_FONTS), sc(15))
    chip_text = STATE_LABELS.get(data.state, data.state)
    f_chip = _font(tuple(UI_BOLD_FONTS), sc(11))
    chip_color = _state_color(pal, data.state)
    chip_w = d.textlength(chip_text, font=f_chip) / s + 20
    chip_h = 24
    chip_x = CONTENT_W - 22 - chip_w
    chip_y = 17
    mix = pal["chip_mix"]
    bg_rgb = pal["bg"]
    chip_bg = (
        round(chip_color[0] * mix + bg_rgb[0] * (1 - mix)),
        round(chip_color[1] * mix + bg_rgb[1] * (1 - mix)),
        round(chip_color[2] * mix + bg_rgb[2] * (1 - mix)),
        255,
    )
    d.rounded_rectangle(
        [px(chip_x), py(chip_y), px(chip_x + chip_w), py(chip_y + chip_h)],
        radius=sc(12),
        fill=chip_bg,
    )
    d.text(
        (px(chip_x + chip_w / 2), py(chip_y + chip_h / 2)),
        chip_text,
        font=f_chip,
        fill=chip_color,
        anchor="mm",
    )
    device = data.device or "未检测到设备"
    device = _ellipsis(d, device, f_device, int((chip_x - 22 - 10) * s))
    d.text((px(22), py(19)), device, font=f_device, fill=pal["text"])

    # ---- 左侧：环形电量 ----
    cx, cy, r, thick = 92.0, 134.0, 46.0, 9.0
    ring = [px(cx - r), py(cy - r), px(cx + r), py(cy + r)]
    d.ellipse(ring, outline=pal["track"], width=sc(thick))
    pct = None if data.percent is None else max(0, min(100, int(data.percent)))
    color = _accent(pal, data.state, pct, data.dim)
    r_mid = r - thick / 2
    if pct is not None and pct > 0:
        if pct >= 100:
            d.ellipse(ring, outline=color, width=sc(thick))
        else:
            end_angle = -90 + 3.6 * pct
            d.arc(ring, start=-90, end=end_angle, fill=color, width=sc(thick))
            for ang in (-90.0, end_angle):
                rad = math.radians(ang)
                cap_x = cx + math.cos(rad) * r_mid
                cap_y = cy + math.sin(rad) * r_mid
                d.ellipse(
                    [px(cap_x - thick / 2), py(cap_y - thick / 2),
                     px(cap_x + thick / 2), py(cap_y + thick / 2)],
                    fill=color,
                )

    if pct is None:
        f_dash = _font(tuple(DIGIT_FONTS), sc(30))
        d.text((px(cx), py(cy - 1)), "--", font=f_dash, fill=color, anchor="mm")
    else:
        num = str(pct)
        f_num = _font(tuple(DIGIT_FONTS), sc(40))
        f_pct = _font(tuple(DIGIT_FONTS), sc(14))
        num_w = d.textlength(num, font=f_num) / s
        pct_w = d.textlength("%", font=f_pct) / s
        total = num_w + 2 + pct_w
        x0 = cx - total / 2
        d.text((px(x0), py(cy + 1)), num, font=f_num, fill=color, anchor="lm")
        d.text((px(x0 + num_w + 2), py(cy + 11)), "%", font=f_pct, fill=color, anchor="lm")

    # ---- 右侧：三行信息 ----
    if data.clock_text:
        rows = [
            ("自上次充电", data.usage_text),
            ("上次充电完成", data.charge_end_text),
            ("底座时钟", data.clock_text),
        ]
    else:
        rows = [
            ("自上次充电", data.usage_text),
            ("上次充电完成", data.charge_end_text),
            ("连接方式", data.protocol_text or "—"),
        ]
    f_label = _font(tuple(UI_FONTS), sc(11))
    f_value = _font(tuple(UI_BOLD_FONTS), sc(14))
    value_max = int((CONTENT_W - 22 - 166) * s)
    for idx, (label, value) in enumerate(rows):
        y = 76 + idx * 48
        d.text((px(166), py(y)), label, font=f_label, fill=pal["muted"])
        value = _ellipsis(d, value, f_value, value_max)
        d.text((px(166), py(y + 18)), value, font=f_value, fill=pal["text"])

    # ---- 底部 ----
    d.line([px(22), py(220), px(CONTENT_W - 22), py(220)], fill=pal["divider"], width=sc(1))
    f_foot = _font(tuple(UI_FONTS), sc(10))
    left = f"更新于 {data.updated_at}" if data.updated_at else "—"
    d.text((px(22), py(231)), left, font=f_foot, fill=pal["faint"])
    if data.alert_text:
        tw = d.textlength(data.alert_text, font=f_foot) / s
        d.text(
            (px(CONTENT_W - 22 - tw), py(231)),
            data.alert_text,
            font=f_foot,
            fill=pal["faint"],
        )

    out = Image.alpha_composite(shadow, layer)
    return out.resize((IMAGE_W, IMAGE_H), Image.LANCZOS)
