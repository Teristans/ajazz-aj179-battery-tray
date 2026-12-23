# AJAZZ 鼠标电量托盘（AJ179 APEX / AJ159 星闪版）

[English](README.en.md) · 简体中文

[![Platform](https://img.shields.io/badge/platform-Windows-0078d4)](https://github.com/)
[![Python](https://img.shields.io/badge/python-3.9%2B-3776ab)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Driver](https://img.shields.io/badge/官方驱动-不需要-success)]()

黑爵（AJAZZ）**AJ179 APEX**（Sonix 2.4G，带 OLED 充电底座）与 **AJ159 星闪版**
（NearLink，`7768:6425` 接收器）的 Windows 托盘电量显示。
程序自动识别当前接入的是哪款鼠标，两台机器装同一份即可。

> 以前单独维护的 [ajazz-aj159-nealink-battery](https://github.com/Teristans/ajazz-aj159-nealink-battery)
> 已合并进本仓库；那个仓库保留作历史记录，不再单独更新。

直接读 HID，**不需要黑爵官方驱动、不联网、不改鼠标设置**。

![托盘图标状态](assets/icon-states.png)

## 功能

- 托盘图标直接显示**电量百分比**（128px 母版 + 4 倍超采样，高 DPI 也清晰）：
  绿（>50%）/ 琥珀（21–50%）/ 红（≤20%），充电时为蓝色；鼠标休眠 30 分钟内用**灰色**保留上次读数
- **左键单击托盘图标**打开无边框电量卡片：渐变环形电量、圆点状态胶囊、自上次充电时长、上次充电完成时间、
  底座时钟 / 连接方式、更新时间与提醒阈值。卡片跟随任务栏亮/暗主题，电量环、状态胶囊与高光共用同一语义色；
  亮/暗两套表面统一排版与留白，点击卡片或点外面自动收起
- **自上次充电以来的累计使用时长**，同时显示在菜单、悬停提示和卡片里
- **低电提醒**：默认 20% 提醒一次，继续掉到 10%、5% 再各提醒一次；电量回升超过阈值 10 个百分点或开始充电才重新武装；
  充电中不误报；充满时提醒一次。右键「低电提醒」可改阈值（15% / 20% / 25% / 30% / 关闭）。
  若低电状态持续 3 分钟仍未处理（例如通知被专注助手吞掉），最多温和补发一次，不刷屏
- **事件驱动刷新**：USB 插拔（充电线 / 接收器）与睡眠唤醒后立即刷新并补发时钟；系统睡眠期间暂停 HID 读写；
  开机自启时 3 / 7 / 15 秒补查；休眠时每 15 秒轻量重试；平时默认 60 秒，可在菜单选择 30 秒 / 60 秒 / 2 分钟 / 5 分钟
- **底座 OLED 时钟**（仅 AJ179）：运行期间每 30 秒把系统时间推到底座屏幕；星闪版自动隐藏时钟菜单
- 开机自启（写 `HKCU\...\Run`，不建快捷方式）、单实例运行、`error.log` 异常记录
- `--once` 输出 JSON；`--quit` 用命名事件优雅退出（不再每秒轮询文件）

## 自上次充电以来的使用时长

只统计**程序在运行、且接收器报告无线在线**的时段：

- 充电中、鼠标休眠、接收器掉线 —— 都不计
- 关机、电脑睡眠 —— 不计（采样间隔超过 3 分钟视为断档，直接丢弃）
- 电量比上次读数跳升 ≥4 个点 —— 判定为充过电，计时归零（用于覆盖「本程序没开着时充了电」）

计时状态存在 `usage.json`，重启程序继续累加，不会归零。两个归零点：充完电拔线（`charging → wireless`），或电量跳升。

「上次充电完成」这个时间只在**程序亲眼看到拔线**时才显示（准确到那一帧）。以下三种情况不会编造时间：

- 程序首次运行 —— 那只是开始计时，不是充电
- 充完电之后才启动程序 —— 拔线那一刻已经错过
- 靠电量回升推断出的充电 —— 显示为「约 HH:MM（推断）」

> 这是「累计使用时长」，不是「距上次充电过了多久」。关机三天打开后显示的还是 3 天前那几小时，因为鼠标那三天没在耗电。

## 快速开始

需要 Windows + Python 3.9 或更新（[下载](https://www.python.org/downloads/windows/)，安装时勾选 *Add Python to PATH*）。

```text
1. 双击 setup.bat     # 建 .venv 并装依赖，只需一次（装完自动精简体积）
2. 双击 start.bat     # 托盘区出现数字电量
```

或者手动来：

```bash
pip install -r requirements.txt
pythonw aj179_tray.py
```

> 图标可能被 Windows 收进隐藏区，点任务栏的 `^` 展开后拖出来固定即可。

## 使用

**左键单击**托盘图标：打开电量卡片。
**右键**托盘图标：

| 菜单 | 作用 |
|---|---|
| 打开电量卡片 | 同左键单击；显示环形电量、状态、用时、底座时钟 / 连接方式 |
| 自上次充电：X | 累计使用时长，只读不可点 |
| 立即刷新 | 立刻读一次 |
| 刷新间隔 | 30 秒 / 60 秒 / 2 分钟 / 5 分钟（默认 60 秒） |
| 低电提醒 | 15% / 20% / 25% / 30% / 关闭 |
| 底座显示时间 | 开 / 关底座时钟同步（仅 AJ179 出现） |
| 立即同步时钟 | 手动补一次对时（仅 AJ179 出现） |
| 诊断信息 | 状态、当前型号、协议、用时、刷新间隔、更新时间、原始帧 hex |
| 开机自动启动 | 注册表自启开关 |
| 退出 | 退出程序 |

文件夹挪位置后，请把「开机自动启动」取消再勾选一次。

## 命令行

```bash
python aj179_tray.py --once         # 输出一次 JSON（含 model / protocol / poll_seconds / usage）
python aj179_tray.py --sync-clock   # 只对一次时（星闪版返回「没有 OLED 底座」）
python aj179_tray.py --quit         # 优雅退出正在运行的实例
python aj179_battery.py             # 人类可读状态 + 协议 + 原始帧
python tools/probe_hid.py --report  # 脱敏只读诊断报告（仅 AJ179 / AJ159 相关字段，不含路径与用户名）
python tools/probe_hid.py --report --json   # 同上，JSON 格式
```

`--once` 输出示例（AJ179）：

```json
{"ok": true, "protocol": "sonix", "model": "AJ179 APEX", "state": "wireless", "product": "AJAZZ 2.4G 8K",
 "percent": 31, "charging": false, "updated_at": "00:19:44", "poll_seconds": 60,
 "clock_synced": true,
 "usage": {"seconds": 11940.0, "text": "3 小时 19 分", "charge_end": "2026-11-22 00:18:28"},
 "raw": "05 00 00 1f 01 00 01 02 ..."}
```

> `--once` 只读取 `usage.json`，不会改动计时状态。

## 协议

### 一、Sonix 方案（AJ179 APEX，VID `0x3151`）

厂商控制集合 `usage_page=0xFFFF, usage=0x02`。

| 形态 | PID | 产品名 |
|---|---|---|
| 无线 2.4G 接收器 | `0x5007`（同公模 `0x5008`） | AJAZZ 2.4G 8K |
| 插线 / 充电 | `0x4026` | AJAZZ AJ179 APEX |

**电量：光读是读不到的**

1. **SET_FEATURE** 状态轮询（report id `0x00`，opcode `0xF7`，其余全 0）——拉起 2.4G 遥测链路；
2. 等约 50 ms；
3. **GET_FEATURE** report `0x05`：

```text
05 00 00 38 01 00 01 02
      ^^ ^^ ^^ ^^
      |  |  |  +-- 鼠标离线标志（1 = 休眠/离线，电量是旧值）
      |  |  +----- 键盘离线标志
      |  +-------- 鼠标电量 0x38 = 56%
      +----------- 键盘电量（本项目单鼠标，忽略）
```

有效帧要求 report id 与电量之间全为 0；电量为 0 或全零帧代表链路未就绪，按「未知」处理，**绝不显示成 0%**。
鼠标离线标志为 1 时即使带旧电量也判为休眠，不当作实时读数。

**底座时钟：`0x28 SET_OLEDCLOCK`**

64 字节 feature report，无校验：

```text
帧[0]=0x00 report id      帧[1]=0x28 命令       帧[2..7]=0
帧[8]=0xD7 必需标记       帧[9..10]=年（大端）  帧[11]=月 帧[12]=日
帧[13]=时 帧[14]=分 帧[15]=秒                 其余全 0
```

实测 `2026-11-10 18:30:00`：`00 28 00 00 00 00 00 00 d7 07 ea 0b 0a 12 1e 00`

1. **`0xD7` 少一个字节，固件直接静默丢包**，这是对时失败最常见的根因。
2. **必须定时重发**：底座几分钟内会把时钟重置回 `00:00`，30 秒一轮是正常机制。
3. 固件上电约 2 秒后才接受该帧，程序启动后先等 3 秒再发第一帧。

该命令没有任何应答，唯一验证方式是看底座屏幕。

### 二、星闪 / NearLink 方案（AJ159 星闪版，VID `0x7768`）

与 Sonix 相反：**没有 feature report**，只能走 input/output report（report id `0x06`，64 字节），
集合 `usage_page=0xFFB2, usage=0x0001`（同一接口上还有 `0xFFB1` / `0xFFB3`）。
本节协议来自作者在 AJ159 星闪版上的真机实测（原 `ajazz-aj159-nealink-battery` 仓库）。

| 形态 | PID | 产品名 |
|---|---|---|
| 无线接收器 | `0x6425` | AJAZZ NearLink |
| 插线时的鼠标本体 | `0x6D25` | AJ159 星闪版 |

**只读查询 `class 0x05`**：

```text
写：06 05 01 00 00 00 + 补零到 64 字节
回：06 05 24 00 00 01 | <35 字节值>
    值[1..2] = 产品 PID（全 0 表示鼠标休眠，块为空）
    值[7]    = 电量百分比
    值[10] = DPI 档位数，值[11] = 当前档，值[24] = 回报率索引
```

- 鼠标休眠时接收器不回信息块，而是推送 `06 FA 02 00 00 01 00`（链路通知，tag 0x01 = 0），可立刻判定休眠，不用等超时。
- 状态推送帧 `06 FA 03 00 00 03 [电量] [标志]` 也可作为电量来源；接收器转发的充电标志恒为 1，**不可信，不使用**。
- **充电判定靠「本体是否在线」**：插 Type-C 后鼠标本体作为独立 USB 设备枚举（`7768:6D25`），接收器可能仍在线，所以「本体在线」= 已接入 USB。此时仍可读取本体电量。
- 写之前先排空残留帧，否则会读到上一次查询的旧答案。
- **安全提醒**：星闪协议里的 `class 0x12 / 0x31` 会清除设备里的按键映射（逆向时有人踩过，只能恢复出厂）。
  本程序只发送 `class 0x05` 这一条只读查询帧，绝不触碰其它 class。

### 充电状态（AJ179）

插线后 PID 从 `0x5007` 变成 `0x4026`，鼠标改走有线通道；有线通道偶尔能读到百分比则显示蓝色数字，读不到则显示蓝色「充」，绝不编造 0%。

## 兼容性

| 型号 | 方案 | 结果 |
|---|---|---|
| AJ179 APEX（2.4G，带 OLED 底座） | Sonix `0x3151` | ✅ 实测可用（含底座时钟） |
| AJ159 星闪版 | NearLink `0x7768` | ✅ 实测可用（无底座时钟） |
| 其它型号 | — | 未支持；本项目只针对上面两款维护 |

**不确定自己的型号？** 直接跑诊断，它只读不写：

```bash
python tools/probe_hid.py                  # 人类可读
python tools/probe_hid.py --json           # 贴到 issue 用
python tools/probe_hid.py --report         # 脱敏诊断报告（只收集 AJ179 / AJ159）
python tools/probe_hid.py --report --json  # 脱敏诊断报告 JSON
```

## 自测

协议解析、提醒与补发、计时、挂起/事件与卡片渲染、诊断报告都是离线可测的，不需要硬件：

```bash
python -m unittest discover -s tests -v
```

## 体积

装完依赖的 `.venv` 约 28 MB，但程序真正用到的只有约 7 MB：`setup.bat` 装完会自动调用
`tools/slim_venv.py` 清掉 pip 与 Pillow 用不到的 AVIF / WebP 编解码器（`slim.bat` 可单独瘦身，
`python tools/slim_venv.py --check` 可先看能省多少）。卡片与分层窗口只用到 Pillow 核心 + Win32 API，没有新增依赖；仅新增纯逻辑模块 `theme.py` 统一语义色与型号名。

## 已知限制

- 鼠标深度休眠时接收器不返回数据，托盘灰显保留上次读数 30 分钟，唤醒后下一次刷新恢复。
- 鼠标插线充电时，AJ179 底座的 HID 接口会从系统里消失，这段时间无法对时；拔线后立刻补一次，平时 30 秒内补上。
- 星闪版没有底座，没有时钟功能；其充电状态只区分「本体在线（充电）/ 不在线（放电）」，百分比以设备返回为准。
- 使用时长只累计程序运行时段，程序没开的时候不计入。
- 只支持 Windows（托盘、注册表自启、分层卡片、事件通知都依赖 Win32 API）。

## 致谢

- [Aiacos/ajazz-control-center](https://github.com/Aiacos/ajazz-control-center) —— 黑爵 AJ 系列协议文档
- [reicheltp/ajazz-macos-mousetime-sync](https://github.com/reicheltp/ajazz-macos-mousetime-sync) —— 底座时钟帧格式
- [xrfc/gpw-battery-tray](https://github.com/xrfc/gpw-battery-tray) —— 本项目的灵感来源
- [alfaisaldev/AJ159-NL-P-web-based-driver-micetil](https://github.com/alfaisaldev/AJ159-NL-P-web-based-driver-micetil) —— 星闪版协议参考
- [Teristans/ajazz-aj159-nealink-battery](https://github.com/Teristans/ajazz-aj159-nealink-battery) —— 作者此前的 AJ159 星闪版实测实现，现已合并进本仓库

## License

[MIT](LICENSE)
