#!/usr/bin/env python3
"""定时更新入口：读 sources.txt 公开源 -> tvsearch 测活/指定分类/最优5线 -> tv.m3u/tv.txt。

保护：新结果线路数过少，或较现有 tv.m3u 暴跌过半时拒绝覆盖（防源站/出口
临时故障把订阅清空），工作流失败退出、保留上一版。
"""
from __future__ import annotations
import json, pathlib, shutil, subprocess, sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

def count_m3u_lines(path: pathlib.Path) -> int:
    if not path.is_file():
        return 0
    return sum(1 for ln in path.read_text(encoding="utf-8", errors="ignore").splitlines()
               if ln.strip() and not ln.startswith("#"))

def main() -> int:
    sources = [ln.strip() for ln in (ROOT / "sources.txt").read_text(encoding="utf-8").splitlines()
               if ln.strip() and not ln.strip().startswith("#")]
    if not sources:
        print("sources.txt 为空", file=sys.stderr); return 1
    cmd = [sys.executable, "-m", "tvsearch", "build", "--out-dir", "output",
           "--top", "5", "--concurrency", "32", "--timeout", "10"]
    for s in sources:
        cmd += ["--source", s]
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)

    report = json.loads((ROOT / "output" / "report.json").read_text(encoding="utf-8"))
    new_lines = int(report.get("total_lines") or 0)
    old_lines = count_m3u_lines(ROOT / "tv.m3u")
    print(f"新结果 {report.get('total_channels')} 台 / {new_lines} 线；现有 tv.m3u {old_lines} 线")
    print(json.dumps(report.get("groups"), ensure_ascii=False, indent=2))
    if new_lines < 50:
        print("拒绝覆盖：存活线路 <50，疑似源站/出口故障，保留上一版", file=sys.stderr); return 1
    if old_lines and new_lines < old_lines * 0.35:
        print("拒绝覆盖：线路较上一版暴跌过半，保留上一版", file=sys.stderr); return 1

    shutil.copyfile(ROOT / "output" / "live.m3u", ROOT / "tv.m3u")
    shutil.copyfile(ROOT / "output" / "live.txt", ROOT / "tv.txt")
    shutil.copyfile(ROOT / "output" / "report.json", ROOT / "tv-report.json")
    print("已更新 tv.m3u / tv.txt / tv-report.json")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
