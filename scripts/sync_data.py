#!/usr/bin/env python3
"""同步清单到包内 data/（pip 安装后模板可用）。改清单后跑一次。"""
import pathlib, shutil
ROOT = pathlib.Path(__file__).resolve().parent.parent
dst = ROOT / "tvsearch" / "data"
dst.mkdir(exist_ok=True)
for name in ("channels-all.txt", "alias.txt"):
    shutil.copyfile(ROOT / name, dst / name)
    print("synced", name)
