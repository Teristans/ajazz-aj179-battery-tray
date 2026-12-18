"""低电量提醒策略（纯逻辑，可离线测试）。

借鉴 BatteryHub 的滞回规则，避免“刚过 20% 又回到 21%”时反复弹窗：

- 只在无线在线、读数有效时触发；
- 达到阈值提醒一次；继续掉到 10% / 5% 再各提醒一次；
- 休眠、离线、读取失败不改变提醒状态，也不会误触发；
- 电量回升到阈值 +10 以上，或开始充电，才重新武装；
- 满电提醒只在充电中亲眼看到从 <100% 到 100% 时触发一次，
  启动时已经满电不提醒，拔线后重新武装。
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
