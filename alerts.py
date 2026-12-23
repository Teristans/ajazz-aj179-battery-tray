"""低电量提醒策略（纯逻辑，可离线测试）。

滞回规则避免“刚过 20% 又回到 21%”时反复弹窗：

- 只在无线在线、读数有效时触发；
- 达到阈值提醒一次；继续掉到 10% / 5% 再各提醒一次；
- 休眠、离线、读取失败不改变提醒状态，也不会误触发；
- 电量回升到阈值 +10 以上，或开始充电，才重新武装；
- 满电提醒只在充电中亲眼看到从 <100% 到 100% 时触发一次，
  启动时已经满电不提醒，拔线后重新武装；
- AlertReminder 在低电状态持续 3 分钟后最多补发一次，避免通知被系统吞掉。
"""

from __future__ import annotations

from dataclasses import dataclass, field

DEFAULT_THRESHOLD = 20
DISABLED = 0
THRESHOLDS = (5, 10, 15, 20, 25, 30, 35, 40)
CRITICAL_LEVEL = 10
EMERGENCY_LEVEL = 5
REARM_MARGIN = 10

# 与 aj179_battery / usage 中的状态字符串保持一致，避免循环导入
WIRELESS = "wireless"
CHARGING = "charging"


@dataclass(frozen=True)
class Alert:
    kind: str  # "low" | "critical" | "emergency" | "charged"
    percent: int
    threshold: int


@dataclass
class AlertPolicy:
    threshold: int = DEFAULT_THRESHOLD
    low: bool = field(default=False, init=False)
    critical: bool = field(default=False, init=False)
    emergency: bool = field(default=False, init=False)
    charged: bool = field(default=False, init=False)
    _last_percent: int | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        self.threshold = normalize_threshold(self.threshold)

    def on_sample(
        self,
        state: str,
        percent: int | None,
        charging: bool = False,
        fresh: bool = True,
    ) -> Alert | None:
        """喂入一次采样，返回本条采样要弹出的提醒（没有则 None）。"""
        if percent is not None and not (0 <= percent <= 100):
            percent = None
        is_charging = charging or state == CHARGING

        # 充电中：不触发低电提醒，反而让低电档位重新武装；同时检测是否刚充满
        if is_charging:
            self._reset_low()
            if percent is None:
                return None
            alert = None
            if percent >= 100:
                # 只有“看着它从低于 100 充到 100”才算；启动时已满电不响
                if not self.charged and self._last_percent is not None and self._last_percent < 100:
                    self.charged = True
                    alert = Alert("charged", percent, self.threshold)
                else:
                    self.charged = True
            self._last_percent = percent
            return alert

        # 非充电：只有无线在线的有效读数参与
        if state != WIRELESS or percent is None or not fresh:
            return None

        self.charged = False
        if self.threshold == DISABLED:
            self._last_percent = percent
            return None

        if percent > self.threshold + REARM_MARGIN:
            self._reset_low()
            self._last_percent = percent
            return None

        alert = None
        if percent <= EMERGENCY_LEVEL and not self.emergency:
            self.low = self.critical = self.emergency = True
            alert = Alert("emergency", percent, self.threshold)
        elif self.threshold > CRITICAL_LEVEL and percent <= CRITICAL_LEVEL and not self.critical:
            self.low = self.critical = True
            alert = Alert("critical", percent, self.threshold)
        elif percent <= self.threshold and not self.low:
            self.low = True
            alert = Alert("low", percent, self.threshold)

        self._last_percent = percent
        return alert

    def _reset_low(self) -> None:
        self.low = self.critical = self.emergency = False


DEFAULT_REMIND_AFTER = 180.0  # 低电提醒未被处理时，3 分钟后最多再温和提醒一次
MAX_REMINDERS = 1


@dataclass
class AlertReminder:
    """低电提醒的轻量补发：只在低电状态持续时补一次，不改变主策略的滞回状态。

    Windows 通知可能被专注助手/勿扰吞掉，但托盘程序没有可靠的送达回调，
    因此用“状态仍成立 + 已过冷静期”作为补发条件；充电、回升或新提醒都会重置。
    """

    remind_after: float = DEFAULT_REMIND_AFTER
    max_reminders: int = MAX_REMINDERS
    _alert: Alert | None = field(default=None, init=False)
    _due_at: float = field(default=0.0, init=False)
    _sent: int = field(default=0, init=False)

    def clear(self) -> None:
        self._alert = None
        self._due_at = 0.0
        self._sent = 0

    def submit(self, alert: Alert | None, now: float) -> None:
        self.clear()
        if alert is None or alert.kind == "charged":
            return
        self._alert = alert
        self._due_at = now + self.remind_after

    def observe(
        self,
        state: str,
        percent: int | None,
        charging: bool,
        fresh: bool,
        now: float,
    ) -> Alert | None:
        alert = self._alert
        if alert is None:
            return None
        if charging or state == CHARGING:
            self.clear()
            return None
        if state != WIRELESS or not fresh or percent is None or not (0 <= percent <= 100):
            return None  # 休眠/掉线期间保留待补发状态，但不弹出
        limit = {
            "low": alert.threshold,
            "critical": CRITICAL_LEVEL,
            "emergency": EMERGENCY_LEVEL,
        }.get(alert.kind, alert.threshold)
        if percent > limit:
            self.clear()
            return None
        if self._sent >= self.max_reminders or now < self._due_at:
            return None
        self._sent += 1
        self._due_at = now + self.remind_after
        return Alert(alert.kind, percent, alert.threshold)


def normalize_threshold(value: object, default: int = DEFAULT_THRESHOLD) -> int:
    """把配置值归一到受支持的阈值；无法识别时回落到默认值。"""
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if number == DISABLED or number in THRESHOLDS:
        return number
    return default


def notify_text(alert: Alert) -> tuple[str, str]:
    """返回 (标题, 正文)，由托盘层负责弹通知。"""
    if alert.kind == "charged":
        return "鼠标已充满", "电量已到 100%，可以拔线了。"
    if alert.kind == "emergency":
        return "电量即将耗尽", f"鼠标电量仅剩 {alert.percent}%，请立即充电。"
    if alert.kind == "critical":
        return "电量严重不足", f"鼠标电量仅剩 {alert.percent}%，建议尽快充电。"
    return "低电量提醒", f"鼠标电量仅剩 {alert.percent}%，该充电了。"
