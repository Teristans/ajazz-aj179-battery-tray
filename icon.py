"""托盘图标渲染。

母版用 128px、4 倍超采样后缩回，Windows 在不同缩放/DPI 下取 16/24/32px 时
边缘仍然干净；数字字号按“位数”统一决定（90 和 45 一样大），避免电量跳动时
字号忽大忽小。渲染结果按 (电量, 充电, 灰显) 缓存，刷新时几乎零开销。
"""

from __future__ import annotations

import functools
import os

from PIL import Image, ImageDraw, ImageFont

import theme

ICON_SIZE = 128
SUPERSAMPLE = 4

DIGIT_FONTS = [
    r"C:\Windows\Fonts\bahnschrift.ttf",  # 半窄体，同样宽度能放更大的字
    r"C:\Windows\Fonts\seguisb.ttf",
    r"C:\Windows\Fonts\segoeuib.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
]
CJK_FONTS = [r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\msyh.ttc"]

COLOR_OK = theme.ICON_COLORS["ok"]
COLOR_MID = theme.ICON_COLORS["mid"]  # 比纯橙深一档，浅色任务栏上也能看清
COLOR_LOW = theme.ICON_COLORS["low"]
COLOR_CHARGE = theme.ICON_COLORS["charge"]
COLOR_UNKNOWN = theme.ICON_COLORS["unknown"]
COLOR_DIM = theme.ICON_COLORS["dim"]

CJK_FILL = 0.82  # 汉字字形更满，略缩小才和数字协调
UNKNOWN_FILL = 0.62  # “--” 不撑满画布，16px 下才不糊成一块


@functools.lru_cache(maxsize=128)
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


@functools.lru_cache(maxsize=128)
def _fit_size(text: str, box: int, path: str) -> int:
    """二分出这个字符串在方框里能放下的最大字号。"""
    lo, hi = 6, max(8, box * 2)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        left, top, right, bottom = _font(path, mid).getbbox(text)
        if right - left <= box and bottom - top <= box:
            lo = mid
        else:
            hi = mid - 1
    return lo


@functools.lru_cache(maxsize=1)
def _digit_family() -> str:
    """按最宽的三位数选一次字体，全程沿用，数字跳动时字形不闪。"""
    ref_box = 1000
    best_size, best_path = 0, DIGIT_FONTS[-1]
    for path in DIGIT_FONTS:
        if not os.path.exists(path):
            continue
        size = _fit_size("000", ref_box, path)
        if size > best_size:
            best_size, best_path = size, path
    return best_path if os.path.exists(best_path) else ""


def _text_font(text: str, box: int, cjk: bool) -> ImageFont.FreeTypeFont:
    if cjk:
        path = next((p for p in CJK_FONTS if os.path.exists(p)), "")
        return _font(path, _fit_size(text, box, path)) if path else ImageFont.load_default()
    path = _digit_family()
    if not path:
        return ImageFont.load_default()
    # 用同位数的最宽组合定字号：90 和 15 因此一样大
    return _font(path, _fit_size("0" * len(text), box, path))


def _level_color(percent: int) -> tuple[int, int, int]:
    if percent <= 20:
        return COLOR_LOW
    if percent <= 50:
        return COLOR_MID
    return COLOR_OK


@functools.lru_cache(maxsize=256)
def _render(percent: int | None, charging: bool, dim: bool) -> Image.Image:
    if dim and percent is not None:
        text, color, fill, cjk = str(percent), COLOR_DIM, 1.0, False
    elif charging and percent is not None:
        text, color, fill, cjk = str(percent), COLOR_CHARGE, 1.0, False
    elif charging:
        text, color, fill, cjk = "充", COLOR_CHARGE, CJK_FILL, True
    elif percent is None:
        text, color, fill, cjk = "--", COLOR_UNKNOWN, UNKNOWN_FILL, False
    else:
        text, color, fill, cjk = str(percent), _level_color(percent), 1.0, False

    canvas = ICON_SIZE * SUPERSAMPLE
    box = round((canvas - 2 * round(canvas * 0.03)) * fill)
    font = _text_font(text, box, cjk)

    img = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    left, top, right, bottom = font.getbbox(text)
    draw.text(
        ((canvas - (right - left)) / 2 - left, (canvas - (bottom - top)) / 2 - top),
        text,
        font=font,
        fill=color,
    )
    return img.resize((ICON_SIZE, ICON_SIZE), Image.LANCZOS)


def make_icon(percent: int | None, charging: bool = False, dim: bool = False) -> Image.Image:
    return _render(percent, bool(charging), bool(dim))
