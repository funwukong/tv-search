#!/usr/bin/env python3
"""定时更新入口：读 sources.txt 公开源 -> tvsearch 测活/分类/最优5线
（中央/卫视/4K 10线）-> tv.m3u/tv.txt + tv-no-test.m3u（不含测试频道）。

保护：按台数比较（限线口径变化不误伤）——新结果台数过少、较上一版
跌破八成，中央/卫视任一组有线台数跌破六成，或港台任一组跌破三成时
拒绝覆盖，保留上一版（2026-12-27 首轮加源中央 44->23、卫视 46->16、
总台数 1326->970 曾穿过旧护栏被发布，故收紧；近几轮正常波动总台数
不低于上一版 85%、中央不低于 86%）。源健康（连续失败轮次）
记入 tv-report.json 的 source_health，连续 3 轮失败点名待清理。
跨轮测活状态 tv-state.json 持久化 fail_streak/成功率。
"""
from __future__ import annotations
import json, os, pathlib, shutil, subprocess, sys

def fail_note(title: str, detail: str) -> None:
    """失败原因写进 Actions annotation + step summary，公开页可直接看到，
    不用登录翻日志才能分清护栏拒绝还是程序崩溃。"""
    print(f"::error title={title}::{detail}", flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(f"## {title}\n\n{detail}\n")

ROOT = pathlib.Path(__file__).resolve().parent.parent
GUARD_GROUPS = {"中央": 0.6, "卫视": 0.6, "香港频道": 0.3, "台湾频道": 0.3}

def count_m3u_lines(path: pathlib.Path) -> int:
    if not path.is_file():
        return 0
    return sum(1 for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines()
               if ln.strip() and not ln.startswith("#"))

def _group_channels(report: dict, group: str) -> int:
    g = (report.get("groups") or {}).get(group) or {}
    return int(g.get("with_lines") or g.get("channels") or 0)

def check_guard(report: dict, old_report: dict) -> str | None:
    """按台数护栏：每台限线数（top）变化只改变线路总数，不应触发拒绝。"""
    new_lines = int(report.get("total_lines") or 0)
    new_ch = int(report.get("total_channels") or 0)
    old_ch = int(old_report.get("total_channels") or 0)
    if new_lines < 50 or new_ch < 50:
        return f"新结果 {new_ch} 台 / {new_lines} 线过少，疑似源站/出口故障"
    if old_ch and new_ch < old_ch * 0.8:
        return f"台数 {old_ch} -> {new_ch} 跌破八成"
    for g, floor in GUARD_GROUPS.items():
        old_g, new_g = _group_channels(old_report, g), _group_channels(report, g)
        if old_g >= 10 and new_g < old_g * floor:
            return f"{g} 有线台数 {old_g} -> {new_g} 跌破护栏（{floor:.0%}）"
    return None

def main() -> int:
    sources = [ln.strip() for ln in (ROOT / "sources.txt").read_text(encoding="utf-8").splitlines()
               if ln.strip() and not ln.strip().startswith("#")]
    if not sources:
        print("sources.txt 为空", file=sys.stderr); return 1
    cmd = [sys.executable, "-m", "tvsearch", "build", "--out-dir", "output",
           "--top", "5", "--concurrency", "96", "--timeout", "6",
           "--state", "tv-state.json"]
    for s in sources:
        cmd += ["--source", s]
    print("+", " ".join(cmd), flush=True)
    try:
        subprocess.run(cmd, cwd=ROOT, check=True)
    except subprocess.CalledProcessError as e:
        fail_note("测活构建失败", f"tvsearch build 退出码 {e.returncode}，"
                  "不是护栏拒绝；上一版订阅保留未覆盖。详见本步日志末尾 traceback。")
        return 1

    report = json.loads((ROOT / "output" / "report.json").read_text(encoding="utf-8"))
    old_report = {}
    if (ROOT / "tv-report.json").is_file():
        try:
            old_report = json.loads((ROOT / "tv-report.json").read_text(encoding="utf-8"))
        except Exception:
            old_report = {}
    print(f"新结果 {report.get('total_channels')} 台 / {report.get('total_lines')} 线；"
          f"上一版 {old_report.get('total_channels')} 台 / {old_report.get('total_lines')} 线")
    print(json.dumps(report.get("groups"), ensure_ascii=False, indent=2))
    reason = check_guard(report, old_report)
    if reason:
        fail_note("护栏拒绝覆盖", f"{reason}；新结果 {report.get('total_channels')} 台 / "
                  f"{report.get('total_lines')} 线，上一版 {old_report.get('total_channels')} 台 / "
                  f"{old_report.get('total_lines')} 线，保留上一版。")
        return 1
    # 分组 diff + 源健康三振
    report["group_diff"] = {
        g: {"lines": (report.get("groups") or {}).get(g, {}).get("lines", 0)
            - (old_report.get("groups") or {}).get(g, {}).get("lines", 0)}
        for g in (report.get("groups") or {})}
    health = dict(old_report.get("source_health") or {})
    for st in report.get("source_stats") or []:
        src = st.get("source", "")
        health[src] = 0 if st.get("ok") else health.get(src, 0) + 1
    report["source_health"] = health
    report["dead_sources"] = [s for s, n in health.items() if n >= 3]
    if report["dead_sources"]:
        print("连续3轮失败待清理源:", report["dead_sources"], file=sys.stderr)
    (ROOT / "output" / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    shutil.copyfile(ROOT / "output" / "live.m3u", ROOT / "tv.m3u")
    shutil.copyfile(ROOT / "output" / "live.txt", ROOT / "tv.txt")
    shutil.copyfile(ROOT / "output" / "report.json", ROOT / "tv-report.json")
    # 不含测试频道版：同一批结果过滤 group-title=测试频道 的条目
    out, skip = [], False
    for ln in (ROOT / "tv.m3u").read_text(encoding="utf-8").splitlines():
        if ln.startswith("#EXTINF"):
            skip = 'group-title="测试频道"' in ln
        if not skip:
            out.append(ln)
    (ROOT / "tv-no-test.m3u").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("已更新 tv.m3u / tv.txt / tv-no-test.m3u / tv-report.json")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
