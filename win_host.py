"""Win32 原生窗口宿主：无边框电量卡片 + USB 插拔 / 电源唤醒事件。

pystray 只提供托盘图标和菜单，没有悬浮卡片、也没有电源/设备事件。
这里用 ctypes 起一个独立的顶层隐藏窗口（消息循环单独线程）：
  - 左键托盘图标时，把 Pillow 渲染好的卡片通过 UpdateLayeredWindow
    贴到屏幕右下角托盘上方，带圆角和阴影；点卡片或点外面自动收起。
  - 注册 USB 设备接口通知，接收器/充电线插拔时回调 on_device_change。
  - 接收 WM_POWERBROADCAST，睡眠挂起回调 on_suspend、唤醒回调 on_resume。
"""

from __future__ import annotations

import ctypes
import threading
import time
import uuid
from ctypes import wintypes as wt

from card import CONTENT_H, CONTENT_W, SHADOW_PAD, IMAGE_H, IMAGE_W, CardData, render_card

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, WPARAM, LPARAM)


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HANDLE),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HANDLE),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HANDLE),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wt.DWORD * 3)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _DEV_BROADCAST_DEVICEINTERFACE_W(ctypes.Structure):
    _fields_ = [
        ("dbcc_size", wt.DWORD),
        ("dbcc_devicetype", wt.DWORD),
        ("dbcc_reserved", wt.DWORD),
        ("dbcc_classguid", _GUID),
        ("dbcc_name", wt.WCHAR * 256),
    ]


class _MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wt.HWND),
        ("message", wt.UINT),
        ("wParam", WPARAM),
        ("lParam", LPARAM),
        ("time", wt.DWORD),
        ("pt", wt.POINT),
    ]


user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, WPARAM, LPARAM]
user32.PostMessageW.restype = wt.BOOL
user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wt.HWND, wt.HANDLE, wt.HINSTANCE, wt.LPVOID,
]
user32.CreateWindowExW.restype = wt.HWND
user32.GetMessageW.argtypes = [ctypes.POINTER(_MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(_MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(_MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.SystemParametersInfoW.argtypes = [wt.UINT, wt.UINT, wt.LPVOID, wt.UINT]
user32.RegisterDeviceNotificationW.argtypes = [wt.HWND, wt.LPVOID, wt.DWORD]
user32.RegisterDeviceNotificationW.restype = wt.HANDLE
user32.UnregisterDeviceNotification.argtypes = [wt.HANDLE]
user32.UpdateLayeredWindow.argtypes = [
    wt.HWND, wt.HDC, ctypes.POINTER(wt.POINT), ctypes.POINTER(_SIZE),
    wt.HDC, ctypes.POINTER(wt.POINT), wt.DWORD, ctypes.POINTER(_BLENDFUNCTION), wt.DWORD,
]
user32.UpdateLayeredWindow.restype = wt.BOOL
user32.DestroyWindow.argtypes = [wt.HWND]
user32.PostQuitMessage.argtypes = [ctypes.c_int]

gdi32.CreateCompatibleDC.argtypes = [wt.HDC]
gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateDIBSection.argtypes = [
    wt.HDC, ctypes.POINTER(_BITMAPINFO), wt.UINT,
    ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD,
]
gdi32.CreateDIBSection.restype = wt.HANDLE
gdi32.SelectObject.argtypes = [wt.HDC, wt.HANDLE]
gdi32.SelectObject.restype = wt.HANDLE
gdi32.DeleteObject.argtypes = [wt.HANDLE]
gdi32.DeleteDC.argtypes = [wt.HDC]

WM_DESTROY = 0x0002
WM_ACTIVATE = 0x0006
WM_TIMER = 0x0113
WM_LBUTTONUP = 0x0202
WM_DEVICECHANGE = 0x0219
WM_POWERBROADCAST = 0x0218
WM_APP = 0x8000
WM_SHOW_CARD = WM_APP + 1
WM_CLOSE = 0x0010

DBT_DEVICEARRIVAL = 0x8000
DBT_DEVICEREMOVECOMPLETE = 0x8004
DBT_DEVTYP_DEVICEINTERFACE = 0x0005
DEVICE_NOTIFY_WINDOW_HANDLE = 0x0000
GUID_DEVINTERFACE_USB_DEVICE = "{A5DCBF10-6530-11D2-901F-00C04FB951ED}"

PBT_APMSUSPEND = 0x0004
PBT_APMRESUMESUSPEND = 0x0007
PBT_APMRESUMEAUTOMATIC = 0x0012

SPI_GETWORKAREA = 0x0030
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
TIMER_AUTOCLOSE = 1
AUTOCLOSE_MS = 15000


def detect_theme() -> str:
    """跟随任务栏的亮/暗设置（不是应用主题）。"""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "SystemUsesLightTheme")
        return "light" if value else "dark"
    except OSError:
        return "dark"


class WinHost:
    def __init__(self, on_device_change=None, on_resume=None, on_suspend=None) -> None:
        self._on_device_change = on_device_change
        self._on_resume = on_resume
        self._on_suspend = on_suspend
        self.hwnd: int | None = None
        self._ready = threading.Event()
        self._pending: CardData | None = None
        self._anchor = (0, 0)
        self._visible = False
        self._pos = (0, 0)
        self._shown_at = 0.0
        self._devnotify = None
        self._proc = None
        self._thread = threading.Thread(target=self._run, name="win-host", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    # ---------- 对外接口 ----------

    def show_card(self, data: CardData, anchor: tuple[int, int] | None = None) -> None:
        if not self.hwnd:
            return
        self._pending = data
        self._anchor = anchor or self._cursor()
        user32.PostMessageW(self.hwnd, WM_SHOW_CARD, 0, 0)

    def update_card(self, data: CardData) -> None:
        """卡片正显示时刷新内容；未显示则忽略。"""
        if self.hwnd and self._visible:
            self._pending = data
            user32.PostMessageW(self.hwnd, WM_SHOW_CARD, 0, 0)

    def is_visible(self) -> bool:
        return self._visible

    def shutdown(self) -> None:
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

    # ---------- 内部 ----------

    @staticmethod
    def _cursor() -> tuple[int, int]:
        pt = wt.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        return pt.x, pt.y

    def _run(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        self._proc = WNDPROC(self._wndproc)
        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = self._proc
        wc.hInstance = hinst
        wc.lpszClassName = "AJAZZBatteryCardHost"
        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom and ctypes.get_last_error() != 1410:  # ERROR_CLASS_ALREADY_EXISTS
            self._ready.set()
            return
        hwnd = user32.CreateWindowExW(
            0x00080000 | 0x00000080 | 0x00000008,  # WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
            "AJAZZBatteryCardHost",
            "",
            0x80000000,  # WS_POPUP
            0, 0, 10, 10,
            None, None, hinst, None,
        )
        self.hwnd = hwnd
        if hwnd:
            try:
                db = _DEV_BROADCAST_DEVICEINTERFACE_W()
                db.dbcc_size = ctypes.sizeof(_DEV_BROADCAST_DEVICEINTERFACE_W)
                db.dbcc_devicetype = DBT_DEVTYP_DEVICEINTERFACE
                guid = uuid.UUID(GUID_DEVINTERFACE_USB_DEVICE)
                db.dbcc_classguid = _GUID.from_buffer_copy(guid.bytes_le)
                self._devnotify = user32.RegisterDeviceNotificationW(
                    hwnd, ctypes.byref(db), DEVICE_NOTIFY_WINDOW_HANDLE
                )
            except Exception:
                self._devnotify = None
        self._ready.set()
        msg = _MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_SHOW_CARD:
            if self._pending is not None:
                try:
                    self._show(self._pending)
                except Exception:
                    self._hide()
            return 0
        if msg == WM_LBUTTONUP:
            self._hide()
            return 0
        if msg == WM_ACTIVATE:
            if (wparam & 0xFFFF) == 0:  # WA_INACTIVE：点了卡片外面
                # 后台进程被系统拒绝切到前台时会立刻收到 WA_INACTIVE，别刚显示就把卡片藏了
                if time.monotonic() - self._shown_at > 0.5:
                    self._hide()
            return 0
        if msg == WM_TIMER:
            if wparam == TIMER_AUTOCLOSE:
                self._hide()
            return 0
        if msg == WM_DEVICECHANGE:
            if wparam in (DBT_DEVICEARRIVAL, DBT_DEVICEREMOVECOMPLETE):
                cb = self._on_device_change
                if cb:
                    try:
                        cb()
                    except Exception:
                        pass
            return 1
        if msg == WM_POWERBROADCAST:
            if wparam == PBT_APMSUSPEND:
                cb = self._on_suspend
            elif wparam in (PBT_APMRESUMESUSPEND, PBT_APMRESUMEAUTOMATIC):
                cb = self._on_resume
            else:
                cb = None
            if cb:
                try:
                    cb()
                except Exception:
                    pass
            return 1
        if msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            if self._devnotify:
                user32.UnregisterDeviceNotification(self._devnotify)
                self._devnotify = None
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show(self, data: CardData) -> None:
        theme = detect_theme()
        img = render_card(data, theme)
        w, h = img.size
        if not self._visible:
            ax, ay = self._anchor
            work = wt.RECT()
            user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(work), 0)
            x = ax - IMAGE_W + 70
            y = ay - IMAGE_H + 6
            x = max(work.left, min(x, work.right - w))
            y = max(work.top, min(y, work.bottom - (SHADOW_PAD + CONTENT_H)))
            self._pos = (x, y)
        self._paint(img, self._pos)
        if not self._visible:
            user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
            user32.SetForegroundWindow(self.hwnd)
            self._shown_at = time.monotonic()
            self._visible = True
        user32.SetTimer(self.hwnd, TIMER_AUTOCLOSE, AUTOCLOSE_MS, None)

    def _paint(self, img, pos: tuple[int, int]) -> None:
        w, h = img.size
        rgba = img.convert("RGBA")
        raw = rgba.convert("RGBa").tobytes()  # 预乘 alpha
        data = bytearray(len(raw))
        data[0::4] = raw[2::4]  # B
        data[1::4] = raw[1::4]  # G
        data[2::4] = raw[0::4]  # R
        data[3::4] = raw[3::4]  # A

        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h  # 自上而下
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0
        bits = ctypes.c_void_p()
        memdc = gdi32.CreateCompatibleDC(None)
        hbmp = gdi32.CreateDIBSection(memdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if not hbmp:
            gdi32.DeleteDC(memdc)
            return
        old = gdi32.SelectObject(memdc, hbmp)
        ctypes.memmove(bits, bytes(data), len(data))
        blend = _BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        size = _SIZE(w, h)
        dst = wt.POINT(pos[0], pos[1])
        src = wt.POINT(0, 0)
        user32.UpdateLayeredWindow(
            self.hwnd, None, ctypes.byref(dst), ctypes.byref(size),
            memdc, ctypes.byref(src), 0, ctypes.byref(blend), ULW_ALPHA,
        )
        gdi32.SelectObject(memdc, old)
        gdi32.DeleteObject(hbmp)
        gdi32.DeleteDC(memdc)

    def _hide(self) -> None:
        if not self.hwnd or not self._visible:
            return
        user32.KillTimer(self.hwnd, TIMER_AUTOCLOSE)
        user32.ShowWindow(self.hwnd, SW_HIDE)
        self._visible = False


if __name__ == "__main__":
    # 手动预览：python win_host.py [dark|light]
    import sys

    theme_arg = sys.argv[1] if len(sys.argv) > 1 else detect_theme()
    if theme_arg in ("dark", "light"):
        _orig = detect_theme
        detect_theme = lambda: theme_arg  # type: ignore[assignment]
    host = WinHost()
    host.show_card(
        CardData(
            device="AJ179 APEX",
            state="wireless",
            percent=92,
            usage_text="2 小时 15 分",
            charge_end_text="11-22 00:18",
            clock_text="已同步 · 22:30:05",
            updated_at=time.strftime("%H:%M:%S"),
            alert_text="低电提醒 20%",
        )
    )
    print("卡片已显示，15 秒后自动关闭；点击卡片或按 Ctrl+C 结束")
    try:
        while host.is_visible():
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    host.shutdown()
