"""电量卡片的离线渲染（Pillow）。

只负责把 CardData 画成 RGBA 图片，不碰窗口；win_host.py 负责把它贴到
无边框的分层窗口上。2 倍超采样后缩回，圆角、环形进度、渐变和文字边缘都平滑。

视觉语言集中在 theme.py：状态语义色同时驱动环形进度、状态胶囊与高光，
亮/暗两套表面使用同一套结构，只切换明度与对比度。
"""

from __future__ import annotations

import functools
import math
import os
from dataclasses import dataclass

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import theme

CONTENT_W, CONTENT_H = 380, 272
SHADOW_PAD = 24
SS = 2
RADIUS = 22
IMAGE_W = CONTENT_W + 2 * SHADOW_PAD
IMAGE_H = CONTENT_H + 2 * SHADOW_PAD

UI_FONTS = [r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\segoeui.ttf"]
UI_BOLD_FONTS = [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\segoeuib.ttf"]
DIGIT_FONTS = [
    r"C:\Windows\Fonts\bahnschrift.ttf",
    r"C:\Windows\Fonts\seguisb.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
]

# 兼容旧引用：THEMES 现在由 theme.PALETTES 提供
THEMES = theme.PALETTES

STATE_LABELS = {
    "wireless": "使用中",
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


def _mix(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(round(a[i] * (1 - t) + b[i] * t) for i in range(3))  # type: ignore[return-value]


def _vertical_gradient(width: int, height: int, top: tuple[int, int, int], bottom: tuple[int, int, int]) -> Image.Image:
    rows = max(1, height - 1)
    strip = Image.new("RGB", (1, height))
    strip.putdata(
        [
            tuple(round(top[i] + (bottom[i] - top[i]) * (y / rows)) for i in range(3))
            for y in range(height)
        ]
    )
    return strip.resize((width, height), Image.BILINEAR)


def _horizontal_gradient(width: int, color0: tuple[int, int, int], color1: tuple[int, int, int]) -> Image.Image:
    strip = Image.new("RGBA", (max(2, width), 1))
    span = max(1, width - 1)
    strip.putdata(
        [
            (*_mix(color0, color1, x / span), 255)
            for x in range(max(2, width))
        ]
    )
    return strip


def _fit_number(percent_text: str, inner_w: int, s: int) -> tuple[ImageFont.FreeTypeFont, ImageFont.FreeTypeFont, float]:
    """在圆环内宽里为数字和 % 找一组协调的字号，三位数也不会挤出圆环。"""
    for num_px, pct_px in ((44, 15), (40, 14), (36, 13), (32, 12), (28, 11)):
        f_num = _font(tuple(DIGIT_FONTS), sc_size(num_px, s))
        f_pct = _font(tuple(DIGIT_FONTS), sc_size(pct_px, s))
        num_w = f_num.getlength(percent_text)
        pct_w = f_pct.getlength("%")
        gap = 2 * s
        if num_w + gap + pct_w <= inner_w:
            return f_num, f_pct, gap
    return (
        _font(tuple(DIGIT_FONTS), sc_size(28, s)),
        _font(tuple(DIGIT_FONTS), sc_size(11, s)),
        2 * s,
    )


def sc_size(value: float, s: int) -> int:
    return max(1, int(round(value * s)))


def render_card(data: CardData, theme_name: str = "dark") -> Image.Image:
    pal = theme.PALETTES.get(theme_name, theme.PALETTES["dark"])
    s = SS
    dx, dy = SHADOW_PAD, SHADOW_PAD
    full_w, full_h = IMAGE_W * s, IMAGE_H * s

    def px(x: float) -> int:
        return int(round((dx + x) * s))

    def py(y: float) -> int:
        return int(round((dy + y) * s))

    def sc(v: float) -> int:
        return sc_size(v, s)

    accent_key = theme.accent_key(data.state, data.percent, data.dim)
    c0, c1 = pal["accent"][accent_key]

    # ---- 阴影：远层柔和、近层收紧，形成自然的悬浮感 ----
    shadow = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle(
        [px(1), py(10), px(CONTENT_W - 1), py(CONTENT_H + 10)],
        radius=sc(RADIUS),
        fill=(0, 0, 0, pal["shadow_far"]),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(sc(13)))
    near = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
    ImageDraw.Draw(near).rounded_rectangle(
        [px(0), py(4), px(CONTENT_W), py(CONTENT_H + 4)],
        radius=sc(RADIUS),
        fill=(0, 0, 0, pal["shadow_near"]),
    )
    near = near.filter(ImageFilter.GaussianBlur(sc(4)))
    shadow = Image.alpha_composite(shadow, near)

    # ---- 表面：纵向渐变 + 状态色氛围光，最后用圆角蒙版裁切 ----
    box_w, box_h = px(CONTENT_W) - px(0), py(CONTENT_H) - py(0)
    surface = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
    surface.paste(_vertical_gradient(box_w, box_h, pal["bg_top"], pal["bg_bottom"]).convert("RGBA"), (px(0), py(0)))

    glow = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse(
        [px(-70), py(-95), px(205), py(165)],
        fill=(*c0, pal["glow_alpha"]),
    )
    gd.ellipse(
        [px(215), py(165), px(455), py(345)],
        fill=(*c1, max(8, pal["glow_alpha"] // 3)),
    )
    glow = glow.filter(ImageFilter.GaussianBlur(sc(42)))
    surface = Image.alpha_composite(surface, glow)

    mask = Image.new("L", (full_w, full_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [px(0), py(0), px(CONTENT_W), py(CONTENT_H)],
        radius=sc(RADIUS),
        fill=255,
    )
    surface.putalpha(mask)
    layer = surface

    d = ImageDraw.Draw(layer)

    # ---- 顶部：型号 + 状态胶囊（圆点 + 文字，语义色与电量一致） ----
    chip_h = 26.0
    chip_y = 15.0
    f_device = _font(tuple(UI_BOLD_FONTS), sc(16))
    f_chip = _font(tuple(UI_BOLD_FONTS), sc(11))
    chip_text = STATE_LABELS.get(data.state, data.state)
    chip_w = 10 + 6 + 6 + d.textlength(chip_text, font=f_chip) / s + 10
    chip_x = CONTENT_W - 24 - chip_w
    chip_bg = _mix(pal["bg_top"], c0, pal["chip_mix"])
    header_cy = chip_y + chip_h / 2
    d.rounded_rectangle(
        [px(chip_x), py(chip_y), px(chip_x + chip_w), py(chip_y + chip_h)],
        radius=sc(chip_h / 2),
        fill=chip_bg,
    )
    dot_r = 3.0
    d.ellipse(
        [
            px(chip_x + 10 + dot_r), py(header_cy - dot_r),
            px(chip_x + 10 + 2 * dot_r), py(header_cy + dot_r),
        ],
        fill=c0,
    )
    d.text(
        (px(chip_x + 10 + 6 + 6), py(header_cy)),
        chip_text,
        font=f_chip,
        fill=c0,
        anchor="lm",
    )
    device = _ellipsis(d, data.device or "未检测到设备", f_device, int((chip_x - 24 - 12) * s))
    d.text((px(24), py(header_cy)), device, font=f_device, fill=pal["text"], anchor="lm")

    # ---- 左侧：环形电量（轨道 + 圆头渐变进度 + 柔和光晕） ----
    cx, cy, r, thick = 96.0, 150.0, 48.0, 10.0
    ring = [px(cx - r), py(cy - r), px(cx + r), py(cy + r)]
    halo = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
    ImageDraw.Draw(halo).ellipse(ring, outline=(*c0, 58), width=sc(thick + 2))
    halo = halo.filter(ImageFilter.GaussianBlur(sc(7)))
    layer.alpha_composite(halo)
    d = ImageDraw.Draw(layer)

    d.ellipse(ring, outline=pal["track"], width=sc(thick))
    pct = None if data.percent is None else max(0, min(100, int(data.percent)))
    r_mid = r - thick / 2
    if pct is not None and pct > 0:
        arc_mask = Image.new("L", (full_w, full_h), 0)
        md = ImageDraw.Draw(arc_mask)
        if pct >= 100:
            md.ellipse(ring, outline=255, width=sc(thick))
        else:
            end_angle = -90 + 3.6 * pct
            md.arc(ring, start=-90, end=end_angle, fill=255, width=sc(thick))
            for ang in (-90.0, end_angle):
                rad = math.radians(ang)
                cap_x = cx + math.cos(rad) * r_mid
                cap_y = cy + math.sin(rad) * r_mid
                md.ellipse(
                    [
                        px(cap_x - thick / 2), py(cap_y - thick / 2),
                        px(cap_x + thick / 2), py(cap_y + thick / 2),
                    ],
                    fill=255,
                )
        gx0 = px(cx - r - thick / 2)
        gx1 = px(cx + r + thick / 2)
        grad = Image.new("RGBA", (full_w, full_h), (0, 0, 0, 0))
        strip = _horizontal_gradient(gx1 - gx0, c0, c1)
        grad.paste(strip.resize((max(2, gx1 - gx0), full_h), Image.BILINEAR), (gx0, 0))
        grad.putalpha(arc_mask)
        layer.alpha_composite(grad)
        d = ImageDraw.Draw(layer)

    if pct is None:
        f_dash = _font(tuple(DIGIT_FONTS), sc(38))
        text = "--"
        tb = f_dash.getbbox(text)
        d.text(
            (px(cx) - (tb[0] + tb[2]) / 2, py(cy) - (tb[1] + tb[3]) / 2),
            text,
            font=f_dash,
            fill=c0,
            anchor="la",
        )
    else:
        num = str(pct)
        inner_w = 2 * (r - thick) * s - (13 if len(num) >= 3 else 6) * s
        f_num, f_pct, gap = _fit_number(num, inner_w, s)
        num_w = f_num.getlength(num)
        pct_w = f_pct.getlength("%")
        total = num_w + gap + pct_w
        start_x = px(cx) - total / 2
        nb = f_num.getbbox(num, anchor="ls")
        baseline = py(cy) - (nb[1] + nb[3]) / 2
        d.text((start_x, baseline), num, font=f_num, fill=c0, anchor="ls")
        d.text((start_x + num_w + gap, baseline), "%", font=f_pct, fill=c0, anchor="ls")

    # ---- 右侧：三行信息 + 细分隔线 ----
    d.line([px(165), py(82), px(165), py(222)], fill=pal["rule"], width=sc(1))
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
    info_x = 180.0
    value_max = int((CONTENT_W - 24 - info_x) * s)
    for idx, (label, value) in enumerate(rows):
        y = 79 + idx * 51
        d.text((px(info_x), py(y)), label, font=f_label, fill=pal["muted"], anchor="la")
        value = _ellipsis(d, value, f_value, value_max)
        d.text((px(info_x), py(y + 20)), value, font=f_value, fill=pal["text"], anchor="la")

    # ---- 底部：状态栏 ----
    d.line([px(24), py(230), px(CONTENT_W - 24), py(230)], fill=pal["divider"], width=sc(1))
    f_foot = _font(tuple(UI_FONTS), sc(10))
    foot_y = 241
    left = f"更新于 {data.updated_at}" if data.updated_at else "—"
    d.text((px(24), py(foot_y)), left, font=f_foot, fill=pal["faint"], anchor="la")
    if data.alert_text:
        tw = d.textlength(data.alert_text, font=f_foot) / s
        d.text(
            (px(CONTENT_W - 24 - tw), py(foot_y)),
            data.alert_text,
            font=f_foot,
            fill=pal["faint"],
            anchor="la",
        )

    # ---- 外描边：压在内容之上，保证边缘干净 ----
    d.rounded_rectangle(
        [px(0), py(0), px(CONTENT_W), py(CONTENT_H)],
        radius=sc(RADIUS),
        outline=pal["border"],
        width=sc(1),
    )

    out = Image.alpha_composite(shadow, layer)
    return out.resize((IMAGE_W, IMAGE_H), Image.LANCZOS)
