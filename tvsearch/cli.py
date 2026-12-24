#!/usr/bin/env python3
"""tv-search CLI：搜索聚合 / 测活分级 / 六类分类 / 每台最优 5 条 / 生成订阅。

空壳工具：不内置任何频道、订阅地址或账号，源全部由用户以 --source 提供
（http(s) 订阅地址或本地 .m3u/.txt 文件，可重复，多源聚合去重）。

一键生成订阅：
  python -m tvsearch subscribe --source <订阅> [--keyword 湖南]
      搜索聚合 → 测活 → 六类分类 → 每台最优 5 条 → 写 live.m3u/live.txt
      → 起 serve 订阅端点并打印订阅地址（--no-serve 只生成文件不常驻）。
  python -m tvsearch search 湖南 --source <订阅> --subscribe
      同上，只把搜索命中的台生成订阅。
订阅地址形态：
  http://<本机IP>:34511/live.m3u
  http://<本机IP>:34511/live.txt
  带 --token 时：http://<本机IP>:34511/live.m3u?token=<令牌>
  带 --public-url https://tv.example.com 时按该前缀打印（反代/域名场景）。
"""
from __future__ import annotations
import argparse, hmac, json, os, pathlib, socket, sys, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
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

def stats(channels, limit=5):
    out = {}
    for g in core.TARGET_GROUPS:
        chs = [c for c in channels if c["group"] == g]
        out[g] = {"channels": len(chs),
                  "with_lines": sum(1 for c in chs if core.output_lines(c, limit)),
                  "lines": sum(len(core.output_lines(c, limit)) for c in chs)}
    return out

def _atomic_write(path: pathlib.Path, text: str):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

def write_subscription(target, out_dir, top=5, sources=(), checked=True,
                       deep=False, keyword=""):
    """把已测活分类的频道写成订阅文件 live.m3u/live.txt + report.json。返回 report。"""
    out = pathlib.Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    _atomic_write(out / "live.m3u", core.render_m3u(target, limit=top))
    _atomic_write(out / "live.txt", core.render_txt(target, limit=top))
    report = {"groups": stats(target, top), "total_channels": len(target),
              "total_lines": sum(len(core.output_lines(c, top)) for c in target),
              "sources": list(sources), "top": top, "checked": checked,
              "deep": deep, "keyword": keyword,
              "files": ["live.m3u", "live.txt"]}
    _atomic_write(out / "report.json", json.dumps(report, ensure_ascii=False, indent=2))
    return report

def lan_ip():
    """探测局域网 IP（仅用于打印订阅地址；失败返回空）。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            # Clash fake-ip 段不是真局域网地址，打印出来播放器连不上
            return "" if ip.startswith(("198.18.", "198.19.")) else ip
        finally:
            s.close()
    except OSError:
        return ""

def subscription_urls(host="0.0.0.0", port=34511, token="", public_url=""):
    """订阅地址形态：返回 [(标签, m3u地址, txt地址), ...]。"""
    suffix = f"?token={urllib.parse.quote(token)}" if token else ""
    bases = []
    if public_url:
        bases.append(("对外地址", public_url.rstrip("/")))
    elif host not in ("0.0.0.0", "::", ""):
        bases.append(("订阅地址", f"http://{host}:{port}"))
    else:
        ip = lan_ip()
        if ip:
            bases.append(("局域网订阅地址", f"http://{ip}:{port}"))
        bases.append(("本机订阅地址", f"http://127.0.0.1:{port}"))
    return [(label, f"{base}/live.m3u{suffix}", f"{base}/live.txt{suffix}")
            for label, base in bases]

def print_subscription(out_dir, host, port, token="", public_url="", serving=True, generated=True):
    print(f"订阅文件{'已生成' if generated else '目录'}：{out_dir}/live.m3u、{out_dir}/live.txt")
    for label, m3u, txt in subscription_urls(host, port, token, public_url):
        print(f"{label}（m3u）：{m3u}")
        print(f"{label}（txt）：{txt}")
    if serving:
        print("把 m3u 地址填到播放器 / fnStream 直播订阅即可；Ctrl+C 停止 serve。")
    else:
        print(f"未常驻 serve（--no-serve）；需要订阅地址时运行："
              f"python -m tvsearch serve --dir {out_dir} --port {port}"
              + (" --token <令牌>" if token else ""))

# ---------- serve 订阅端点（只出 live.m3u/live.txt，不开目录列表） ----------
_FILES = {"/live.m3u": ("live.m3u", "audio/x-mpegurl; charset=utf-8"),
          "/live.txt": ("live.txt", "text/plain; charset=utf-8")}

def make_handler(directory, token=""):
    root = pathlib.Path(directory)
    class Handler(BaseHTTPRequestHandler):
        server_version = "tv-search"
        def log_message(self, fmt, *args):  # 访问日志不带 query，防订阅令牌落日志
            sys.stderr.write("%s - %s %s\n" % (self.address_string(), self.command,
                             urllib.parse.urlsplit(self.path).path))
        def _send(self, code, body, ctype="text/plain; charset=utf-8", head=False):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            if not head:
                self.wfile.write(data)
        def _handle(self, head=False):
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            if path in ("/", "/healthz"):
                return self._send(200, "tv-search 订阅服务\n/live.m3u\n/live.txt\n", head=head)
            entry = _FILES.get(path)
            if entry is None:
                return self._send(404, "not found\n", head=head)
            if token:
                got = urllib.parse.parse_qs(parsed.query).get("token", [""])[0]
                if not hmac.compare_digest(got, token):
                    return self._send(403, "token 错误\n", head=head)
            fname, ctype = entry
            fpath = root / fname
            if not fpath.is_file():
                return self._send(404, "订阅文件尚未生成，先运行 subscribe/build\n", head=head)
            return self._send(200, fpath.read_bytes(), ctype, head=head)
        def do_GET(self): self._handle()
        def do_HEAD(self): self._handle(head=True)
        def _method_not_allowed(self):
            self._send(405, "method not allowed\n")
        do_POST = do_PUT = do_DELETE = do_PATCH = _method_not_allowed
    return Handler

def serve_subscription(directory, host="0.0.0.0", port=34511, token="", public_url=""):
    try:
        server = ThreadingHTTPServer((host, port), make_handler(directory, token))
    except OSError as e:
        raise SystemExit(f"serve 启动失败（端口 {port} 可能被占用，换 --port）：{e}")
    print_subscription(directory, host, server.server_address[1], token, public_url, generated=False)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止 serve。")
    finally:
        server.server_close()
    return 0

def generate_and_serve(channels, args, keyword=""):
    """搜索聚合后一键生成订阅：测活 → 六类/关键词过滤 → 写文件 → serve 端点。"""
    target = core.target_channels(channels)
    if keyword:
        target = core.search_channels(target, keyword)
    if not getattr(args, "no_check", False):
        apply_check(target, deep=args.deep, concurrency=args.concurrency,
                    timeout=args.timeout, allow_private=args.allow_private)
    report = write_subscription(target, args.out_dir, top=args.top, sources=args.source,
                                checked=not getattr(args, "no_check", False),
                                deep=args.deep, keyword=keyword)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["total_lines"] == 0:
        print("警告：没有存活线路进订阅（源站不可达/被拦，或 --no-check 未测活）。"
              "订阅文件已生成但为空，换源或去掉 --no-check 重跑。", file=sys.stderr)
    if getattr(args, "no_serve", False):
        print_subscription(args.out_dir, args.host, args.port, args.token,
                           args.public_url, serving=False)
        return 0
    return serve_subscription(args.out_dir, args.host, args.port, args.token, args.public_url)

def _add_pipeline_args(p, keyword=False):
    p.add_argument("--source", action="append", required=True, help="订阅地址或本地 m3u/txt 文件，可重复")
    p.add_argument("--allow-private", action="store_true", help="允许内网源（默认 SSRF 拦私网）")
    p.add_argument("--out-dir", default="output")
    p.add_argument("--top", type=int, default=5, help="每台最优路线条数，默认 5")
    p.add_argument("--deep", action="store_true", help="L2 深测（分辨率/余量）参与排序")
    p.add_argument("--no-check", action="store_true", help="不测活（未知线路不输出，仅调试解析分类）")
    p.add_argument("--concurrency", type=int, default=32)
    p.add_argument("--timeout", type=float, default=8.0)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=34511)
    p.add_argument("--token", default="", help="订阅令牌（可选，地址带 ?token=）")
    p.add_argument("--public-url", default="", help="对外地址前缀，如 https://tv.example.com（反代/域名）")
    p.add_argument("--no-serve", action="store_true", help="只生成订阅文件，不常驻 serve")
    if keyword:
        p.add_argument("--keyword", default="", help="只生成搜索命中的台（留空=六类全部）")

def main(argv=None):
    ap = argparse.ArgumentParser(prog="tvsearch", description="TV 搜索·测活·分类·最优5条路线·生成订阅（空壳无内置源）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("search", help="多源聚合搜索频道；加 --subscribe 搜索后直接生成订阅")
    p.add_argument("keyword")
    p.add_argument("--source", action="append", required=True, help="订阅地址或本地 m3u/txt 文件，可重复")
    p.add_argument("--allow-private", action="store_true", help="允许内网源（默认 SSRF 拦私网）")
    p.add_argument("--check", action="store_true", help="搜索结果先测活再显示")
    p.add_argument("--subscribe", action="store_true", help="搜索后生成订阅（测活+写 live.m3u/txt+serve 端点）")
    p.add_argument("--out-dir", default="output")
    p.add_argument("--top", type=int, default=5)
    p.add_argument("--deep", action="store_true")
    p.add_argument("--no-check", action="store_true")
    p.add_argument("--concurrency", type=int, default=32)
    p.add_argument("--timeout", type=float, default=8.0)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=34511)
    p.add_argument("--token", default="")
    p.add_argument("--public-url", default="")
    p.add_argument("--no-serve", action="store_true")

    p = sub.add_parser("subscribe", help="一键：搜索聚合→测活→六类分类→最优5条→生成订阅地址/文件")
    _add_pipeline_args(p, keyword=True)

    p = sub.add_parser("build", help="测活+六类分类+最优5条，输出 m3u/txt 文件（不 serve）")
    p.add_argument("--source", action="append", required=True)
    p.add_argument("--allow-private", action="store_true")
    p.add_argument("--out-dir", default="output")
    p.add_argument("--top", type=int, default=5, help="每台最优路线条数，默认 5")
    p.add_argument("--deep", action="store_true", help="L2 深测（分辨率/余量）参与排序")
    p.add_argument("--no-check", action="store_true", help="不测活（未知线路不输出，仅调试解析分类）")
    p.add_argument("--concurrency", type=int, default=32)
    p.add_argument("--timeout", type=float, default=8.0)

    p = sub.add_parser("serve", help="把已生成的订阅目录以 HTTP 提供 live.m3u/live.txt 端点")
    p.add_argument("--dir", default="output"); p.add_argument("--port", type=int, default=34511)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--token", default="", help="订阅令牌（可选，地址带 ?token=）")
    p.add_argument("--public-url", default="")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        return serve_subscription(args.dir, args.host, args.port, args.token, args.public_url)

    channels = build_channels(args.source, args.allow_private)

    if args.cmd == "subscribe":
        return generate_and_serve(channels, args, keyword=args.keyword)

    if args.cmd == "search":
        if args.subscribe:
            return generate_and_serve(channels, args, keyword=args.keyword)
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
    report = write_subscription(target, args.out_dir, top=args.top, sources=args.source,
                                checked=not args.no_check, deep=args.deep)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"已输出 {args.out_dir}/live.m3u、{args.out_dir}/live.txt（六类、每台最优 {args.top} 条）；"
          f"生成订阅地址：python -m tvsearch serve --dir {args.out_dir} --port 34511")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
