#!/usr/bin/env python3
"""tv-search CLI：搜索聚合 / 测活分级 / 六类分类 / 每台最优 5 条 / m3u+txt 输出。

空壳工具：不内置任何频道、订阅地址或账号，源全部由用户以 --source 提供
（http(s) 订阅地址或本地 .m3u/.txt 文件，可重复，多源聚合去重）。
"""
from __future__ import annotations
import argparse, json, pathlib, sys
from . import core

def load_sources(specs, allow_private=False):
    sources, raw = [], {}
    for i, spec in enumerate(specs):
        sid = f"s{i+1}"
        if spec.startswith(("http://", "https://")):
            status, _h, body, _f, _t = core.http_get(spec, timeout=30, allow_private=allow_private, deadline_s=180)
            if status >= 400:
                raise SystemExit(f"订阅拉取失败 HTTP {status}: {spec}")
            text = body.decode("utf-8", "ignore")
            name = spec
        else:
            text = pathlib.Path(spec).read_text(encoding="utf-8", errors="ignore")
            name = spec
        sources.append({"id": sid, "name": name, "enabled": True})
        raw[sid] = core.parse_subscription(text)
    return sources, raw

def build_channels(specs, allow_private=False):
    sources, raw = load_sources(specs, allow_private)
    return core.merge_channels(sources, raw, {})

def apply_check(channels, deep=False, concurrency=32, timeout=8.0, allow_private=False):
    """L1 两段测活（清单→分片）；deep 时对每台前 8 条存活线做 L2 深测排序。"""
    lines = [l for ch in channels for l in ch["lines"]]
    results = core.check_lines(lines, concurrency=concurrency, timeout=timeout,
                               allow_private=allow_private, force=True)
    for line, res in zip(lines, results):
        if res:
            line.update(res)
    if deep:
        cand = []
        for ch in channels:
            ok = sorted((l for l in ch["lines"] if l["status"] == "ok"), key=core.line_rank2)
            cand.extend(ok[:8])
        if cand:
            for line, res in zip(cand, core.deep_check_lines(cand, allow_private=allow_private)):
                if res:
                    line.update(res)
    for ch in channels:
        ch["lines"].sort(key=core.line_rank2)
    return channels

def stats(channels):
    out = {}
    for g in core.TARGET_GROUPS:
        chs = [c for c in channels if c["group"] == g]
        out[g] = {"channels": len(chs),
                  "with_lines": sum(1 for c in chs if core.output_lines(c)),
                  "lines": sum(len(core.output_lines(c)) for c in chs)}
    return out

def main(argv=None):
    ap = argparse.ArgumentParser(prog="tvsearch", description="TV 搜索·测活·分类·最优5条路线（空壳无内置源）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_ in (("search", "多源聚合搜索频道"), ("build", "测活+六类分类+最优5条，输出 m3u/txt")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--source", action="append", required=True, help="订阅地址或本地 m3u/txt 文件，可重复")
        p.add_argument("--allow-private", action="store_true", help="允许内网源（默认 SSRF 拦私网）")
        if name == "search":
            p.add_argument("keyword")
            p.add_argument("--check", action="store_true", help="搜索结果先测活再显示")
        else:
            p.add_argument("--out-dir", default="output")
            p.add_argument("--top", type=int, default=5, help="每台最优路线条数，默认 5")
            p.add_argument("--deep", action="store_true", help="L2 深测（分辨率/余量）参与排序")
            p.add_argument("--no-check", action="store_true", help="不测活（未知线路不输出，仅调试解析分类）")
            p.add_argument("--concurrency", type=int, default=32)
            p.add_argument("--timeout", type=float, default=8.0)
    p = sub.add_parser("serve", help="把 build 输出目录以 HTTP 提供 live.m3u/live.txt")
    p.add_argument("--dir", default="output"); p.add_argument("--port", type=int, default=34511)
    p.add_argument("--host", default="0.0.0.0")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
        import functools
        handler = functools.partial(SimpleHTTPRequestHandler, directory=args.dir)
        print(f"serving {args.dir} on http://{args.host}:{args.port}/live.m3u")
        ThreadingHTTPServer((args.host, args.port), handler).serve_forever()
        return 0

    channels = build_channels(args.source, args.allow_private)
    if args.cmd == "search":
        hits = core.search_channels(core.target_channels(channels), args.keyword)
        if args.check:
            apply_check(hits, allow_private=args.allow_private)
        for ch in hits:
            lines = core.output_lines(ch) if args.check else ch["lines"][:5]
            print(f"[{ch['group']}] {ch['name']}  线路{len(ch['lines'])}条")
            for l in lines:
                print(f"  {l.get('status','unknown'):10s} {l.get('latency_ms') or '-'}ms  {l['url']}")
        print(f"共 {len(hits)} 台")
        return 0

    # build
    if not args.no_check:
        apply_check(channels, deep=args.deep, concurrency=args.concurrency,
                    timeout=args.timeout, allow_private=args.allow_private)
    target = core.target_channels(channels)
    out = pathlib.Path(args.out_dir); out.mkdir(parents=True, exist_ok=True)
    (out / "live.m3u").write_text(core.render_m3u(target, limit=args.top), encoding="utf-8")
    (out / "live.txt").write_text(core.render_txt(target, limit=args.top), encoding="utf-8")
    report = {"groups": stats(target), "total_channels": len(target),
              "sources": args.source, "top": args.top, "checked": not args.no_check, "deep": args.deep}
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"已输出 {out}/live.m3u、{out}/live.txt（六类、每台最优 {args.top} 条）")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
