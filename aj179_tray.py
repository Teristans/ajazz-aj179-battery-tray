"""AJAZZ 鼠标电量托盘 — 同时支持 AJ179 APEX 与 AJ159 星闪版。

  AJ179 APEX（3151 Sonix）：托盘数字电量 + 充电底座 OLED 时钟对时
  AJ159 星闪版（7768 NearLink）：托盘数字电量（无底座时钟项）
  程序自动识别当前连接的鼠标，两台机器装同一份即可。

用法：
    pythonw aj179_tray.py        # 托盘常驻（无控制台窗口）
    python  aj179_tray.py --once # 打印一次 JSON（供脚本或排查用）
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import threading
import time
import traceback
import winreg
from pathlib import Path

import aj179_battery as core
import alerts
import theme
import usage

APP_NAME = "AJAZZ 电量"
DEFAULT_POLL_SECONDS = 60
POLL_CHOICES = (30, 60, 120, 300)
POLL_LABELS = {30: "30 秒", 60: "60 秒", 120: "2 分钟", 300: "5 分钟"}
REFRESH_SECONDS = DEFAULT_POLL_SECONDS  # 兼容旧引用，实际使用配置值
SLEEPING_RETRY_SECONDS = 15  # 休眠/读不到时缩短间隔，醒来能快点显示
CLOCK_SYNC_SECONDS = 30  # 底座会在几分钟内把时钟重置回 00:00，必须定时重发
GRACE_SECONDS = 1800  # 休眠后保留上次读数的最长时间
STARTUP_RETRY_DELAYS = (3, 7, 15)  # 开机自启时接收器/链路可能还没就绪
SCRIPT = Path(__file__).resolve()
CONFIG_FILE = SCRIPT.parent / "config.json"
USAGE_FILE = SCRIPT.parent / "usage.json"
QUIT_FLAG = SCRIPT.parent / "quit.flag"
ERROR_LOG = SCRIPT.parent / "error.log"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = "AJ179BatteryTray"

MUTEX_NAME = "Local\\AJ179BatteryTray"
QUIT_EVENT_NAME = "Local\\AJ179BatteryTrayQuit"

_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
_kernel32.CreateMutexW.restype = ctypes.c_void_p
_kernel32.CreateEventW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_wchar_p]
_kernel32.CreateEventW.restype = ctypes.c_void_p
_kernel32.OpenEventW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
_kernel32.OpenEventW.restype = ctypes.c_void_p
_kernel32.OpenMutexW.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p]
_kernel32.OpenMutexW.restype = ctypes.c_void_p
_kernel32.SetEvent.argtypes = [ctypes.c_void_p]
_kernel32.SetEvent.restype = ctypes.c_int
_kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
_kernel32.WaitForSingleObject.restype = ctypes.c_uint32
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.restype = ctypes.c_int

_MUTEX_HANDLE = None


def log_error(context: str) -> None:
    """pythonw 没有控制台，把未预期异常落到同目录 error.log 方便排查。"""
    try:
        with open(ERROR_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {context}\n")
            traceback.print_exc(file=fh)
    except OSError:
        pass


# ---------- 配置 ----------


def normalize_poll_seconds(value: object, default: int = DEFAULT_POLL_SECONDS) -> int:
    try:
        seconds = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return seconds if seconds in POLL_CHOICES else default


def poll_label(seconds: int) -> str:
    return POLL_LABELS.get(int(seconds), f"{int(seconds)} 秒")


def load_config() -> dict:
    defaults = {
        "clock_sync": True,
        "low_threshold": alerts.DEFAULT_THRESHOLD,
        "poll_seconds": DEFAULT_POLL_SECONDS,
    }
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            defaults.update(data)
    except (OSError, ValueError):
        pass
    defaults["low_threshold"] = alerts.normalize_threshold(defaults.get("low_threshold"))
    defaults["poll_seconds"] = normalize_poll_seconds(defaults.get("poll_seconds"))
    return defaults


def save_config(config: dict) -> None:
    try:
        with open(CONFIG_FILE, "w", encoding="utf-8") as fh:
            json.dump(config, fh, ensure_ascii=False, indent=2)
    except OSError:
        pass


# ---------- 开机自启 ----------


def _startup_command() -> str:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else Path(sys.executable)
    return f'"{exe}" "{SCRIPT}"'


def startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _ = winreg.QueryValueEx(key, RUN_VALUE)
        return bool(value)
    except OSError:
        return False


def set_startup(enabled: bool) -> None:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if enabled:
            winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, _startup_command())
        else:
            try:
                winreg.DeleteValue(key, RUN_VALUE)
            except FileNotFoundError:
                pass


# ---------- 详情文案（诊断弹窗） ----------


def _protocol_label(protocol: str) -> str:
    if protocol == core.PROTO_NEARLINK:
        return "NearLink 星闪"
    if protocol == core.PROTO_SONIX:
        return "Sonix 2.4G"
    return "未检测到"


def _detail_text(
    status: core.Status,
    last: core.Status | None,
    clock_line: str | None = None,
    usage_line: str | None = None,
    poll_seconds: int | None = None,
) -> str:
    if status.state == core.STATE_WIRELESS:
        head = f"电量：{status.percent}%（使用中）"
    elif status.state == core.STATE_CHARGING:
        head = (
            f"电量：{status.percent}%（充电中）"
            if status.percent is not None
            else "电量：充电中（已接入 USB，该通道未提供百分比）"
        )
    elif status.state == core.STATE_SLEEPING:
        head = "电量：鼠标休眠或待机中，暂时读不到"
    else:
        head = "电量：未检测到鼠标（接收器未插或鼠标断电）"

    lines = [head]
    model = theme.model_name(status.protocol or "")
    if model:
        lines.append(f"设备：{model}")
    elif status.product:
        lines.append(f"设备：{status.product}")
    if status.protocol:
        lines.append(f"协议：{_protocol_label(status.protocol)}")
    lines.append(f"更新时间：{status.updated_at}")
    if usage_line:
        lines.append(usage_line)
    if poll_seconds is not None:
        lines.append(f"刷新间隔：{poll_label(poll_seconds)}")
    if clock_line:
        lines.append(clock_line)
    if status.raw:
        lines.append("")
        lines.append(f"原始帧：\n{status.raw.hex(' ')}")
    if last and last.percent is not None and status.percent is None:
        lines.append("")
        lines.append(f"上次读数：{last.percent}%（{last.updated_at}）")
    return "\n".join(lines)


def show_message(title: str, text: str) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)


class Tray:
    def __init__(self) -> None:
        import pystray

        from icon import make_icon
        from win_host import WinHost

        self._pystray = pystray
        self._make_icon = make_icon
        self.current: core.Status | None = None
        self.last: core.Status | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._refresh_lock = threading.RLock()
        self._event_lock = threading.Lock()
        self._event_gen = 0
        self._suspended = threading.Event()

        self.config = load_config()
        self.alert_policy = alerts.AlertPolicy(threshold=self.config["low_threshold"])
        self._notice_reminder = alerts.AlertReminder()
        self.tracker = usage.Tracker(USAGE_FILE)
        self._clock_ok = False
        self._clock_at: float | None = None

        self.protocol = core.active_protocol()
        self.clock_supported = core.dock_clock_available()

        # 原生窗口线程：卡片显示 + USB 插拔 / 电源挂起与唤醒事件
        self.host = WinHost(
            on_device_change=self._on_device_change,
            on_resume=self._on_resume,
            on_suspend=self._on_suspend,
        )

        menu_items = [
            pystray.MenuItem("打开电量卡片", self.show_card, default=True),
            pystray.MenuItem(lambda item: self.tracker.menu_text(), None, enabled=False),
            pystray.MenuItem("立即刷新", self.refresh),
            pystray.MenuItem("刷新间隔", self._poll_menu()),
            pystray.MenuItem("低电提醒", self._alert_menu()),
            pystray.Menu.SEPARATOR,
        ]
        if self.clock_supported:
            menu_items += [
                pystray.MenuItem(
                    "底座显示时间",
                    self.toggle_clock,
                    checked=lambda item: bool(self.config.get("clock_sync")),
                ),
                pystray.MenuItem("立即同步时钟", self.sync_clock_now),
                pystray.Menu.SEPARATOR,
            ]
        menu_items += [
            pystray.MenuItem("诊断信息", self.show_detail),
            pystray.MenuItem(
                "开机自动启动",
                self.toggle_startup,
                checked=lambda item: startup_enabled(),
            ),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", self.quit),
        ]

        self.icon = pystray.Icon(
            "ajazz_battery",
            make_icon(None),
            APP_NAME,
            menu=pystray.Menu(*menu_items),
        )

    def _alert_menu(self):
        pystray = self._pystray

        def make_action(v):
            def action(icon, item):
                self.set_threshold(v)

            return action

        def make_checked(v):
            def checked(item):
                return int(self.config.get("low_threshold", 20)) == v

            return checked

        items = []
        for value, label in ((15, "15%"), (20, "20%"), (25, "25%"), (30, "30%"), (alerts.DISABLED, "关闭")):
            items.append(pystray.MenuItem(label, make_action(value), checked=make_checked(value)))
        return pystray.Menu(*items)

    def _poll_menu(self):
        pystray = self._pystray

        def make_action(v):
            def action(icon, item):
                self.set_poll_seconds(v)

            return action

        def make_checked(v):
            def checked(item):
                return self._poll_seconds() == v

            return checked

        return pystray.Menu(
            *[
                pystray.MenuItem(
                    poll_label(value),
                    make_action(value),
                    checked=make_checked(value),
                )
                for value in POLL_CHOICES
            ]
        )

    def _poll_seconds(self) -> int:
        return normalize_poll_seconds(self.config.get("poll_seconds", DEFAULT_POLL_SECONDS))

    # ---------- 数据 ----------

    def refresh(self, icon=None, item=None) -> None:
        if self._suspended.is_set():
            return
        try:
            with self._refresh_lock:
                self._refresh_locked()
        except Exception:
            log_error("refresh")

    def _refresh_locked(self) -> None:
        status = core.read_status()
        previous_state = self.current.state if self.current else None
        self.current = status
        if status.protocol:
            self.protocol = status.protocol

        # 累计使用时长：只统计无线在线时段，充电 / 休眠 / 掉线都不计
        self.tracker.on_sample(status.state, status.percent)

        # 接收器刚回到在线（例如拔掉充电线）时立刻补一次对时，不等 30 秒定时器
        if (
            self.clock_supported
            and self.config.get("clock_sync")
            and status.state == core.STATE_WIRELESS
            and previous_state not in (None, core.STATE_WIRELESS)
        ):
            threading.Thread(target=self._sync_clock, daemon=True).start()

        # 只把“无线在线”的读数记作上次有效读数，供休眠灰显使用
        if status.state == core.STATE_WIRELESS and status.percent is not None:
            self.last = status

        # 低电 / 满电提醒：滞回逻辑在 alerts.py 中，这里只负责展示
        fresh = status.state in (core.STATE_WIRELESS, core.STATE_CHARGING)
        now = time.monotonic()
        alert = self.alert_policy.on_sample(
            status.state, status.percent, charging=status.charging, fresh=fresh
        )
        notice = alert
        if alert is not None:
            self._notice_reminder.submit(alert, now)
        else:
            notice = self._notice_reminder.observe(
                status.state,
                status.percent,
                charging=status.charging or status.state == core.STATE_CHARGING,
                fresh=fresh,
                now=now,
            )
        if notice is not None:
            title, body = alerts.notify_text(notice)
            try:
                self.icon.notify(body, title)
            except Exception:
                pass

        self._apply(status)
        if self.host.is_visible():
            self.host.update_card(self._build_card_data())

    def _recent_last(self) -> core.Status | None:
        if (
            self.last is not None
            and self.last.percent is not None
            and 0 <= time.time() - self.last.timestamp <= GRACE_SECONDS
        ):
            return self.last
        return None

    def _display_protocol(self, status: core.Status) -> str:
        """当前应展示的协议/型号：完全未连接时不沿用过期的型号。"""
        if status.protocol:
            return status.protocol
        return "" if status.state == core.STATE_ABSENT else self.protocol

    def _apply(self, status: core.Status) -> None:
        model = theme.model_name(self._display_protocol(status))
        head = model or APP_NAME
        icon_percent = status.percent
        icon_dim = False
        if status.state == core.STATE_WIRELESS:
            tooltip = (
                f"{head}\n电量 {status.percent}%"
                f"\n自上次充电：{self.tracker.text()}"
                f"\n更新于 {status.updated_at}"
            )
        elif status.state == core.STATE_CHARGING:
            if status.percent is not None:
                tooltip = f"{head}\n充电中 · 电量 {status.percent}%\n更新于 {status.updated_at}"
            else:
                tooltip = f"{head}\n充电中（已接入 USB）"
        elif status.state == core.STATE_SLEEPING:
            tooltip = f"{head}\n鼠标休眠中"
            last = self._recent_last()
            if last is not None:
                icon_percent = last.percent
                icon_dim = True
                tooltip += f"\n上次读数 {last.percent}%（{last.updated_at}）"
        else:
            tooltip = f"{head}\n未检测到鼠标"

        try:
            self.icon.icon = self._make_icon(icon_percent, status.charging, dim=icon_dim)
            self.icon.title = tooltip[:127]
        except Exception:
            log_error("apply")

    # ---------- 电量卡片 ----------

    def _build_card_data(self):
        from card import CardData

        status = self.current or core.Status(core.STATE_ABSENT)
        percent = status.percent
        dim = False
        updated_at = status.updated_at if status.state != core.STATE_ABSENT else ""
        if status.state == core.STATE_SLEEPING:
            last = self._recent_last()
            if last is not None:
                percent = last.percent
                dim = True
                updated_at = last.updated_at

        threshold = int(self.config.get("low_threshold", 20))
        alert_text = "低电提醒已关闭" if threshold == alerts.DISABLED else f"低电提醒 {threshold}%"
        proto_label = "NearLink 星闪" if self.protocol == core.PROTO_NEARLINK else (
            "2.4G 无线" if self.protocol == core.PROTO_SONIX else "—"
        )
        model = theme.model_name(self._display_protocol(status))
        return CardData(
            title=APP_NAME,
            device=model or "未检测到设备",
            state=status.state,
            percent=percent,
            dim=dim,
            usage_text=self.tracker.text(),
            charge_end_text=self.tracker.charge_end_label(),
            clock_text=self._clock_short() if self.clock_supported else "",
            protocol_text=proto_label,
            updated_at=updated_at,
            alert_text=alert_text,
        )

    def show_card(self, icon=None, item=None) -> None:
        try:
            anchor = type(self.host)._cursor()
            self.host.show_card(self._build_card_data(), anchor)
        except Exception:
            log_error("show_card")

    def show_detail(self, icon=None, item=None) -> None:
        text = _detail_text(
            self.current or core.Status(core.STATE_ABSENT),
            self.last,
            self._clock_line() if self.clock_supported else None,
            self.tracker.detail_text(),
            poll_seconds=self._poll_seconds(),
        )
        threading.Thread(target=show_message, args=(APP_NAME, text), daemon=True).start()

    # ---------- 低电提醒阈值与刷新间隔 ----------

    def set_threshold(self, value: int) -> None:
        value = alerts.normalize_threshold(value)
        self.config["low_threshold"] = value
        save_config(self.config)
        self.alert_policy = alerts.AlertPolicy(threshold=value)
        self._notice_reminder = alerts.AlertReminder()
        try:
            self.icon.update_menu()
        except Exception:
            pass
        if self.host.is_visible():
            self.host.update_card(self._build_card_data())

    def set_poll_seconds(self, value: int) -> None:
        value = normalize_poll_seconds(value)
        self.config["poll_seconds"] = value
        save_config(self.config)
        self._wake.set()  # 让轮询循环按新间隔重新等待
        try:
            self.icon.update_menu()
        except Exception:
            pass
        if self.host.is_visible():
            self.host.update_card(self._build_card_data())

    # ---------- 底座时钟 ----------

    def _clock_short(self) -> str:
        if not self.config.get("clock_sync"):
            return "已关闭"
        if self._clock_at is None:
            return "尚未同步"
        stamp = time.strftime("%H:%M:%S", time.localtime(self._clock_at))
        return f"{'已同步' if self._clock_ok else '同步失败'} · {stamp}"

    def _clock_line(self) -> str:
        if not self.config.get("clock_sync"):
            return "底座时钟：已关闭（菜单「底座显示时间」可开启）"
        if self._clock_at is None:
            return "底座时钟：尚未同步"
        stamp = time.strftime("%H:%M:%S", time.localtime(self._clock_at))
        return f"底座时钟：{'已同步' if self._clock_ok else '同步失败（底座不在线）'}于 {stamp}"

    def sync_clock_now(self, icon=None, item=None) -> None:
        threading.Thread(target=self._sync_clock, daemon=True).start()

    def _sync_clock(self) -> None:
        if not self.clock_supported or not self.config.get("clock_sync"):
            return
        if self._suspended.is_set():
            return
        ok = core.set_dock_clock()
        self._clock_ok = ok
        if ok:
            self._clock_at = time.time()

    def toggle_clock(self, icon=None, item=None) -> None:
        self.config["clock_sync"] = not self.config.get("clock_sync")
        save_config(self.config)
        if self.config["clock_sync"]:
            threading.Thread(target=self._sync_clock, daemon=True).start()
        try:
            self.icon.update_menu()
        except Exception:
            pass
        if self.host.is_visible():
            self.host.update_card(self._build_card_data())

    # ---------- 系统事件（USB 插拔 / 睡眠唤醒） ----------

    def _schedule_event_refresh(self, delay: float, retries: tuple[float, ...] = ()) -> None:
        if self._stop.is_set():
            return
        with self._event_lock:
            self._event_gen += 1
            gen = self._event_gen

        def runner() -> None:
            if self._stop.wait(delay):
                return
            with self._event_lock:
                if gen != self._event_gen:
                    return
            if self._suspended.is_set():
                return
            self.refresh()
            for extra in retries:
                if self._stop.is_set() or self._has_reading():
                    return
                if self._stop.wait(extra):
                    return
                with self._event_lock:
                    if gen != self._event_gen:
                        return
                if self._suspended.is_set():
                    return
                self.refresh()

        threading.Thread(target=runner, name="event-refresh", daemon=True).start()

    def _on_device_change(self) -> None:
        # USB 插拔/接收器上电可能慢一拍，0.8 秒后刷一次，没读到再补几次
        self._schedule_event_refresh(0.8, (3.0, 6.0, 12.0))

    def _on_suspend(self) -> None:
        # 系统即将睡眠：停止一切 HID 读写，并取消尚未执行的补查
        self._suspended.set()
        with self._event_lock:
            self._event_gen += 1
        self._wake.set()

    def _on_resume(self) -> None:
        # 睡眠唤醒后句柄可能失效、底座固件也可能重启，稍等再刷新并重新对时
        self._suspended.clear()
        self._schedule_event_refresh(2.0, (3.0, 5.0, 10.0, 15.0))
        if self.clock_supported and self.config.get("clock_sync"):
            threading.Thread(target=self._resync_clock_after_resume, daemon=True).start()

    def _resync_clock_after_resume(self) -> None:
        if self._stop.wait(3.0):
            return
        try:
            self._sync_clock()
        except Exception:
            log_error("clock")

    # ---------- 其他菜单项 ----------

    def toggle_startup(self, icon=None, item=None) -> None:
        try:
            if startup_enabled():
                set_startup(False)
            else:
                set_startup(True)
        except Exception as exc:
            threading.Thread(
                target=show_message, args=(APP_NAME, f"设置开机启动失败：{exc}"), daemon=True
            ).start()

    def quit(self, icon=None, item=None) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        self._wake.set()
        try:
            self.tracker.save()  # 把未落盘的累计时长写回
        except Exception:
            log_error("save_usage")
        try:
            self.host.shutdown()
        except Exception:
            pass
        try:
            self.icon.stop()
        except Exception:
            pass

    # ---------- 生命周期 ----------

    def _has_reading(self) -> bool:
        s = self.current
        return s is not None and s.state in (core.STATE_WIRELESS, core.STATE_CHARGING)

    def _loop(self) -> None:
        while not self._stop.is_set():
            s = self.current
            sleeping = s is None or (s.percent is None and not s.charging)
            delay = SLEEPING_RETRY_SECONDS if sleeping else self._poll_seconds()
            self._wake.wait(delay)
            if self._stop.is_set():
                return
            self._wake.clear()
            if self._suspended.is_set():
                continue
            self.refresh()

    def _startup_retries(self) -> None:
        # 开机自启时接收器可能晚几秒才枚举/回包，3/7/15 秒各补查一次，读到就停
        for due in STARTUP_RETRY_DELAYS:
            if self._stop.wait(due):
                return
            if self._has_reading():
                return
            self.refresh()

    def _clock_loop(self) -> None:
        if not self.clock_supported:
            return
        # 启动后先等 3 秒：固件上电约 2 秒后才接受时钟帧，太早发会被静默丢弃
        if self._stop.wait(3):
            return
        while not self._stop.is_set():
            if not self._suspended.is_set():
                try:
                    self._sync_clock()
                except Exception:
                    log_error("clock")
            if self._stop.wait(CLOCK_SYNC_SECONDS):
                return

    def _watch_quit(self) -> None:
        handle = self._quit_event
        if not handle:
            return
        _kernel32.WaitForSingleObject(handle, 0xFFFFFFFF)
        self.quit()

    def run(self) -> None:
        self._quit_event = _kernel32.CreateEventW(None, True, False, QUIT_EVENT_NAME)
        threading.Thread(target=self.refresh, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()
        threading.Thread(target=self._startup_retries, daemon=True).start()
        if self.clock_supported:
            threading.Thread(target=self._clock_loop, daemon=True).start()
        if self._quit_event:
            threading.Thread(target=self._watch_quit, daemon=True).start()
        self.icon.run()


# ---------- 单实例与命令行 ----------


def acquire_single_instance() -> bool:
    """命名互斥体，保证只有一个托盘实例。"""
    global _MUTEX_HANDLE
    ctypes.set_last_error(0)
    handle = _kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return True
    _MUTEX_HANDLE = handle
    return ctypes.get_last_error() != 183  # ERROR_ALREADY_EXISTS


def _mutex_exists() -> bool:
    handle = _kernel32.OpenMutexW(0x00100000, False, MUTEX_NAME)  # SYNCHRONIZE
    if not handle:
        return False
    _kernel32.CloseHandle(handle)
    return True


def request_quit_cli() -> int:
    if not _mutex_exists():
        print("没有运行中的托盘实例")
        return 1
    event = _kernel32.OpenEventW(0x0002, False, QUIT_EVENT_NAME)  # EVENT_MODIFY_STATE
    if event:
        _kernel32.SetEvent(event)
        _kernel32.CloseHandle(event)
    else:
        # 兼容旧版本（只认 quit.flag）
        try:
            QUIT_FLAG.write_text("1", encoding="utf-8")
        except OSError:
            pass
    for _ in range(30):
        time.sleep(0.1)
        if not _mutex_exists():
            QUIT_FLAG.unlink(missing_ok=True)
            print("已退出")
            return 0
    QUIT_FLAG.unlink(missing_ok=True)
    print("没有响应退出请求（可能版本较旧或进程卡住）")
    return 1


def main() -> int:
    if "--quit" in sys.argv:
        return request_quit_cli()

    if "--sync-clock" in sys.argv:
        if not core.dock_clock_available():
            print(json.dumps({"clock_synced": False, "reason": "当前设备没有 OLED 底座"}, ensure_ascii=False))
            return 1
        ok = core.set_dock_clock()
        print(json.dumps({"clock_synced": ok, "at": time.strftime("%Y-%m-%d %H:%M:%S")}, ensure_ascii=False))
        return 0 if ok else 1

    if "--once" in sys.argv:
        status = core.read_status()
        clock_ok = core.set_dock_clock() if core.dock_clock_available() else None
        track = usage.Tracker(USAGE_FILE)  # 只读，不改变累计状态
        protocol = status.protocol or core.active_protocol()
        print(
            json.dumps(
                {
                    "ok": status.state == core.STATE_WIRELESS,
                    "protocol": protocol,
                    "model": theme.model_name(protocol),
                    "state": status.state,
                    "product": status.product,
                    "percent": status.percent,
                    "charging": status.charging,
                    "updated_at": status.updated_at,
                    "poll_seconds": load_config().get("poll_seconds", DEFAULT_POLL_SECONDS),
                    "clock_synced": clock_ok,
                    "usage": track.as_dict(),
                    "raw": status.raw.hex(" ") if status.raw else None,
                },
                ensure_ascii=False,
            )
        )
        return 0 if status.state != core.STATE_ABSENT else 1

    if not acquire_single_instance():
        return 0

    try:
        Tray().run()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        log_error("main")
        sys.exit(1)
