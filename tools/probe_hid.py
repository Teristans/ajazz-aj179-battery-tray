"""HID 设备探测与只读诊断报告 — 仅针对 AJ179 APEX 与 AJ159 星闪版。

只读，不发送任何写入命令（不设置 report、不写时钟、不触发配对）。
用法：

    python tools/probe_hid.py              # 全量枚举 + 探测厂商集合
    python tools/probe_hid.py --json       # 机器可读输出
    python tools/probe_hid.py --report     # 脱敏诊断报告（只收集 AJ179 / AJ159）
    python tools/probe_hid.py --report --json

`--report` 只汇总两款受支持型号相关的 VID 字段、当前读数、配置摘要和
最近错误日志，不包含设备路径与用户名，适合贴到 issue 或远程排查。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path

import hid

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 已知设备：VID -> 型号说明（仅两款受支持型号）
KNOWN_VIDS = {
    0x3151: "AJ179 APEX（2.4G / 有线，含底座时钟）",
    0x7768: "AJ159 星闪版（NearLink，无底座时钟）",
}

SUPPORTED_VID = 0x3151
NEARLINK_VID = 0x7768

FEATURE_PROBE_IDS = list(range(0x00, 0x10)) + [0x28, 0x53]
INPUT_LISTEN_SECONDS = 2.5


def _as_text(value) -> str:
    if isinstance(value, bytes):
        return value.decode(errors="replace")
    return str(value or "")


def _enumerate() -> list[dict]:
    rows = []
    for d in hid.enumerate():
        rows.append(
            {
                "vid_pid": f"{d['vendor_id']:04X}:{d['product_id']:04X}",
                "vid": d["vendor_id"],
                "pid": d["product_id"],
                "usage_page": d.get("usage_page") or 0,
                "usage": d.get("usage") or 0,
                "interface": d.get("interface_number"),
                "manufacturer": d.get("manufacturer_string") or "",
                "product": d.get("product_string") or "",
                # 展示用字符串；hidapi 的 open_path 只接受原始 bytes
                "path": _as_text(d.get("path")),
                "_raw_path": d.get("path"),
            }
        )
    return rows


def _probe_feature(collection: dict) -> list[dict]:
    """逐个 report id 尝试 GET_FEATURE，按「载荷结构」合并结果。

    多数固件会把请求的 report id 原样回显在第 0 字节，于是十几个 id 看起来
    都有数据，实际是同一块状态寄存器。这里按 payload 前 8 字节分组去重。
    """
    groups: dict[bytes, dict] = {}
    handle = hid.device()
    try:
        handle.open_path(collection["_raw_path"])
    except OSError as exc:
        return [{"error": str(exc)}]
    try:
        for rid in FEATURE_PROBE_IDS:
            try:
                data = bytes(handle.get_feature_report(rid, 65))
            except OSError:
                continue
            if len(data) <= 1 or not any(data[1:]):
                continue
            body = data[1:]
            entry = groups.setdefault(
                body[:8],
                {"ids": [], "hex": data[:16].hex(" "), "len": len(data), "body": body},
            )
            entry["ids"].append(rid)
    finally:
        try:
            handle.close()
        except Exception:
            pass
    return list(groups.values())


def _listen_input(collection: dict, seconds: float = INPUT_LISTEN_SECONDS) -> list[dict]:
    """监听设备主动推送的 input report（部分方案的唯一获取途径）。"""
    seen: dict[str, int] = {}
    handle = hid.device()
    try:
        handle.open_path(collection["_raw_path"])
    except OSError:
        return []
    try:
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                data = handle.read(64, timeout_ms=200)
            except OSError:
                break
            if not data:
                continue
            key = bytes(data).hex(" ")
            seen[key] = seen.get(key, 0) + 1
    finally:
        try:
            handle.close()
        except Exception:
            pass
    return [{"hex": k, "count": v} for k, v in list(seen.items())[:12]]


def _battery_hint(body: bytes) -> str:
    """对「疑似电量块」给出可读判断，免得用户盯原始字节猜。"""
    if len(body) < 3:
        return ""
    if body[0] == 0 and body[1] == 0 and 0 < body[2] <= 100:
        return f"← 疑为电量：byte3 = {body[2]}%（与已验证的 0x05 帧结构一致）"
    if body[0] == 0x03 and 0 < body[1] <= 100:
        return f"← 疑为星闪版电量：tag 0x03 后 = {body[1]}%"
    return ""


# ---------- 脱敏诊断报告 ----------


_STATE_CN = {"wireless": "使用中", "charging": "充电中", "sleeping": "休眠中", "absent": "未连接"}


def _pct_text(percent) -> str:
    return f"{percent}%" if isinstance(percent, int) else "—"


def _effective_config() -> dict:
    """展示生效配置（含默认值），避免没有 config.json 时满屏 None。"""
    summary = {"low_threshold": "20%", "poll_seconds": "60 秒", "clock_sync": "开"}
    try:
        import aj179_tray as tray

        cfg = tray.load_config()
        summary["low_threshold"] = (
            "关闭" if cfg.get("low_threshold") == 0 else f"{cfg.get('low_threshold')}%"
        )
        summary["poll_seconds"] = tray.poll_label(cfg.get("poll_seconds"))
        summary["clock_sync"] = "开" if cfg.get("clock_sync") else "关"
    except Exception:
        pass
    return summary


def _tail_error_log(max_lines: int = 40) -> list[str]:
    path = ROOT / "error.log"
    if not path.exists():
        return []
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-max_lines:]
    except OSError:
        return []
    home = str(Path.home())
    user = os.environ.get("USERNAME") or ""
    cleaned = []
    for line in lines:
        line = line.replace(home, "%USERPROFILE%")
        if user:
            line = line.replace(user, "%USER%")
        cleaned.append(line)
    return cleaned


def _status_summary() -> dict:
    import aj179_battery as core
    import theme

    try:
        status = core.read_status()
    except Exception as exc:  # 诊断工具本身不能因为设备异常而失败
        return {"error": f"{type(exc).__name__}: {exc}"}
    protocol = status.protocol or core.active_protocol()
    return {
        "model": theme.model_name(protocol),
        "protocol": protocol or None,
        "state": status.state,
        "percent": status.percent,
        "charging": bool(status.charging),
        "updated_at": status.updated_at,
        "product": status.product,
        "raw": status.raw.hex(" ") if status.raw else None,
        "clock_available": bool(core.dock_clock_available()),
    }


def build_report() -> dict:
    """只收集与两款受支持设备相关的字段，且不包含设备路径/用户名。"""
    all_devices = _enumerate()
    supported = [d for d in all_devices if d["vid"] in KNOWN_VIDS]
    status = _status_summary()

    devices_public = []
    for d in supported:
        devices_public.append(
            {
                "vid_pid": d["vid_pid"],
                "model": KNOWN_VIDS[d["vid"]].split("（")[0],
                "usage_page": f"0x{d['usage_page']:04X}",
                "usage": f"0x{d['usage']:04X}",
                "interface": d["interface"],
                "manufacturer": d["manufacturer"],
                "product": d["product"],
            }
        )

    vendor_probe = []
    for c in supported:
        if c["usage_page"] < 0xFF00:
            continue
        groups = _probe_feature(c)
        vendor_probe.append(
            {
                "vid_pid": c["vid_pid"],
                "model": KNOWN_VIDS[c["vid"]].split("（")[0],
                "usage_page": f"0x{c['usage_page']:04X}",
                "usage": f"0x{c['usage']:04X}",
                "interface": c["interface"],
                "feature_reports": [
                    {
                        "report_ids": [f"0x{i:02X}" for i in g["ids"]],
                        "len": g["len"],
                        "hex": g["hex"],
                    }
                    for g in groups
                    if "error" not in g
                ],
                "probe_error": next((g["error"] for g in groups if "error" in g), None),
                "input_reports": _listen_input(c, 1.0),
            }
        )

    model = status.get("model") if isinstance(status, dict) else ""
    if model:
        state_cn = _STATE_CN.get(status.get("state"), status.get("state") or "状态未知")
        verdict = f"检测到 {model}：{state_cn}，电量 {_pct_text(status.get('percent'))}"
    elif supported:
        verdict = "检测到 AJ179 / AJ159 相关接口，但当前没有拿到读数，请查看厂商集合探测与错误日志"
    else:
        verdict = "未检测到 AJ179 APEX 或 AJ159 星闪版"

    config = _effective_config()

    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "environment": {
            "os": platform.platform(),
            "python": platform.python_version(),
            "project_dir": ROOT.name,
        },
        "verdict": verdict,
        "status": status,
        "config": config,
        "devices": devices_public,
        "vendor_probe": vendor_probe,
        "error_log": _tail_error_log(),
        "note": "只读报告：仅包含 AJ179 / AJ159 相关字段，已去除设备路径与用户名。",
    }


def render_report_text(report: dict) -> str:
    env = report["environment"]
    lines = [
        "=" * 64,
        "AJAZZ 电量诊断报告（AJ179 APEX / AJ159 星闪版，只读）",
        f"生成时间：{report['generated_at']}",
        f"运行环境：{env['os']} · Python {env['python']} · 项目目录 {env['project_dir']}",
        "=" * 64,
        "[结论] " + report["verdict"],
    ]
    status = report.get("status") or {}
    if "error" in status:
        lines.append(f"[读数] 读取异常：{status['error']}")
    else:
        state_cn = _STATE_CN.get(status.get("state"), status.get("state") or "状态未知")
        lines.append(
            "[读数] "
            f"型号={status.get('model') or '—'} 协议={status.get('protocol') or '—'} "
            f"状态={state_cn} 电量={_pct_text(status.get('percent'))} "
            f"充电={'是' if status.get('charging') else '否'} "
            f"底座时钟可用={'是' if status.get('clock_available') else '否'}"
        )
        if status.get("raw"):
            lines.append(f"       原始帧：{status['raw']}")

    cfg = report.get("config") or {}
    lines.append(
        f"[配置] 低电提醒={cfg.get('low_threshold')} 刷新间隔={cfg.get('poll_seconds')} "
        f"底座时钟={cfg.get('clock_sync')}"
    )

    lines.append(f"[相关 HID 集合] {len(report.get('devices') or [])} 个（仅 AJ179 / AJ159）")
    for d in report.get("devices") or []:
        lines.append(
            f"  {d['vid_pid']}  {d['model']}  page={d['usage_page']} usage={d['usage']} "
            f"if={d['interface']}  {d['manufacturer']} | {d['product']}"
        )

    lines.append(f"[厂商集合探测] {len(report.get('vendor_probe') or [])} 个")
    for c in report.get("vendor_probe") or []:
        lines.append(f"  --- {c['vid_pid']} {c['model']} page={c['usage_page']} usage={c['usage']} ---")
        if c.get("probe_error"):
            lines.append(f"    打开失败：{c['probe_error']}")
        if not (c.get("feature_reports") or []):
            lines.append("    feature：无可读数据")
        for g in c.get("feature_reports") or []:
            ids = ",".join(g["report_ids"])
            lines.append(f"    feature ids={ids} len={g['len']} {g['hex']}")
        if not (c.get("input_reports") or []):
            lines.append("    input（1 秒监听）：无推送")
        for p in c.get("input_reports") or []:
            lines.append(f"    input x{p['count']} {p['hex']}")

    log_lines = report.get("error_log") or []
    lines.append(f"[最近错误日志] {'无' if not log_lines else str(len(log_lines)) + ' 行'}")
    for line in log_lines:
        lines.append("  " + line)

    lines.append("=" * 64)
    lines.append(report.get("note", ""))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="HID 设备探测与只读诊断（仅 AJ179 / AJ159）")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--report", action="store_true", help="生成脱敏诊断报告（只读）")
    args = parser.parse_args()

    if args.report:
        report = build_report()
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print(render_report_text(report))
        return 0

    devices = _enumerate()
    vids = {d["vid"] for d in devices}
    vendor = [d for d in devices if d["usage_page"] >= 0xFF00]

    if SUPPORTED_VID in vids and NEARLINK_VID in vids:
        verdict = "同时检测到 AJ179 与 AJ159 相关接口：两套协议均已支持，跑 python aj179_tray.py --once 验证读数"
    elif SUPPORTED_VID in vids:
        verdict = "检测到 AJ179 相关接口（0x3151）：请跑 python aj179_tray.py --once 验证读数"
    elif NEARLINK_VID in vids:
        verdict = "检测到 AJ159 星闪版相关接口（0x7768）：请跑 python aj179_tray.py --once 验证读数"
    elif not devices:
        verdict = "未枚举到任何 HID 设备"
    else:
        verdict = "未检测到 AJ179 APEX 或 AJ159 星闪版（匹配 0x3151 / 0x7768）"

    report = {
        "verdict": verdict,
        "known_vids": {f"0x{v:04X}": KNOWN_VIDS[v] for v in vids if v in KNOWN_VIDS},
        "devices": [{k: v for k, v in d.items() if not k.startswith("_")} for d in devices],
        "vendor_collections": [],
    }
    probe_cache = {}
    for c in vendor:
        groups = _probe_feature(c)
        probe_cache[id(c)] = groups
        report["vendor_collections"].append(
            {
                "vid_pid": c["vid_pid"],
                "usage_page": f"0x{c['usage_page']:04X}",
                "usage": f"0x{c['usage']:04X}",
                "feature_reports": [
                    {
                        "report_ids": [f"0x{i:02X}" for i in g["ids"]],
                        "len": g["len"],
                        "hex": g["hex"],
                    }
                    for g in groups
                    if "error" not in g
                ],
                "input_reports": _listen_input(c),
            }
        )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    print("=" * 72)
    print("结论：" + verdict)
    for vid, desc in report["known_vids"].items():
        print(f"  {vid} -> {desc}")
    print("=" * 72)

    print(f"\n[1] 全部 HID 设备（{len(devices)} 个集合）")
    for d in devices:
        print(
            f"  {d['vid_pid']}  page=0x{d['usage_page']:04X} usage=0x{d['usage']:04X} "
            f"if={d['interface']}  {d['manufacturer']} | {d['product']}"
        )

    print(f"\n[2] 厂商私有集合（usage_page >= 0xFF00）：{len(vendor)} 个")
    if not vendor:
        print("  无 —— 该设备没有暴露厂商控制集合，任何读法都无从下手")
    for c in vendor:
        print(f"\n  --- {c['vid_pid']}  page=0x{c['usage_page']:04X} usage=0x{c['usage']:04X} ---")
        groups = probe_cache[id(c)]
        print("  feature report（相同结构已合并）：")
        if groups and "error" in groups[0]:
            print(f"    打开失败：{groups[0]['error']}")
        elif not groups:
            print("    所有 id 均返回全零或不可读")
        for g in groups:
            if "error" in g:
                continue
            ids = ",".join(f"0x{i:02X}" for i in g["ids"])
            print(f"    ids={ids}")
            print(f"      len={g['len']}  {g['hex']}  {_battery_hint(g['body'])}")
        print(f"  input report 监听 {INPUT_LISTEN_SECONDS}s（设备主动推送）：")
        packets = _listen_input(c)
        if not packets:
            print("    无推送（或该集合不支持读）")
        for p in packets:
            print(f"    x{p['count']:<4} {p['hex']}")

    print(
        "\n判据备忘：AJ179（0x3151）认 usage_page 0xFFFF/usage 0x02，电量在 0x05 帧 byte3，"
        "\nbyte4/byte5 是键盘/鼠标离线标志。"
        "\nAJ159 星闪版（0x7768）认 usage 0xFFB2:0x0001 + report id 6，"
        "\n写 06 05 01 00 00 00 查询信息块，值 byte7 为电量；切勿发送 class 0x12/0x31。"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
