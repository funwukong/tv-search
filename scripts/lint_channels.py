#!/usr/bin/env python3
"""频道清单 lint：跨组重复/归一化撞键/空组，CI 防回归。"""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from tvsearch import core

ROOT = pathlib.Path(__file__).resolve().parent.parent

def lint(path):
    errors, seen, group = [], {}, ""
    for i, ln in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        if ln.endswith(",#genre#"):
            group = ln[:-8].strip()
            if not group:
                errors.append(f"{path.name}:{i} 空组名")
            continue
        key = core.normalize_name(ln)
        if key in seen and seen[key][0] != group:
            errors.append(f"{path.name}:{i} {ln} 与 {seen[key][1]} 行跨组撞键"
                          f"（{seen[key][0]} vs {group}）")
        seen.setdefault(key, (group, i))
    return errors

def main():
    errors = []
    for name in ("channels.txt", "channels-all.txt"):
        errors += lint(ROOT / name)
    # 包内副本必须与根目录一致（pip 安装口径）
    for name in ("channels-all.txt", "alias.txt"):
        pkg = ROOT / "tvsearch" / "data" / name
        if not pkg.is_file() or pkg.read_bytes() != (ROOT / name).read_bytes():
            errors.append(f"tvsearch/data/{name} 与根目录不一致，跑 scripts/sync_data.py")
    for e in errors:
        print(e, file=sys.stderr)
    print(f"lint {'失败' if errors else '通过'}：{len(errors)} 个问题")
    return 1 if errors else 0

if __name__ == "__main__":
    raise SystemExit(main())
