#!/usr/bin/env python3
"""tv-search CLI：搜索聚合 / 测活分级 / 分类 / 每台最优 5 条 / 生成订阅。

空壳工具：不内置任何频道、订阅地址或账号，源全部由用户以 --source 提供
（http(s) 订阅地址或本地 .m3u/.txt 文件，可重复，多源聚合去重）。

一键生成订阅：
  python -m tvsearch subscribe --source <订阅> [--keyword 湖南]
      搜索聚合 → 测活 → 分类 → 每台最优 5 条 → 写 live.m3u/live.txt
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
import argparse, datetime, hashlib, hmac, json, os, pathlib, socket, sys, threading, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from . import core

def _fetch_text(spec, allow_private=False, ua=""):
    if spec.startswith(("http://", "https://")):
        headers = {"User-Agent": ua} if ua else None
        status, _h, body, _f, _t = core.http_get(spec, headers, timeout=30, allow_private=allow_private, deadline_s=180)
        if status >= 400:
            raise ValueError(f"HTTP {status}")
        return core.decode_text(body)
    return core.decode_text(pathlib.Path(spec).read_bytes())


# 单源条数上限：TVBox 配置 lives 可指向几万条的巨型聚合（ljlfct01「直播」
# 27 个子源合计 52670 条），不设限整轮测活几小时、分类被未知来源污染。
# 超限子源整段跳过、单源总量截断，定时每 6 小时一轮才跑得完。
MAX_SOURCE_CHANNELS = 3000


def load_template(channels_path="", alias_path=""):
    """频道列表模板：默认读 channels-all.txt（两份清单合并），所有
    分组只按清单提取、清单外不进；显式 --channels 换清单。"""
    root = pathlib.Path(__file__).resolve().parent.parent
    hybrid = False
    cp = pathlib.Path(channels_path) if channels_path else root / "channels-all.txt"
    ap = pathlib.Path(alias_path) if alias_path else root / "alias.txt"
    if channels_path and not cp.is_file():
        raise SystemExit(f"频道列表模板不存在: {channels_path}")
    if not cp.is_file():  # pip 安装后清单在包内 data/
        pkg = pathlib.Path(__file__).resolve().parent / "data"
        cp, ap = pkg / "channels-all.txt", pkg / "alias.txt"
    if not cp.is_file():
        print("警告：找不到频道列表模板，走全分类口径", file=sys.stderr)
        return None
    tpl = core.ChannelTemplate(cp.read_text(encoding="utf-8", errors="ignore"),
                               ap.read_text(encoding="utf-8", errors="ignore")
                               if ap.is_file() else "")
    tpl.hybrid = hybrid
    print(f"频道列表模板 {cp.name}: {len(tpl.entries)} 台 / "
          f"{len(tpl.groups)} 组，别名 {len(tpl._alias)} 条"
          f"{'（混合：中央/卫视/地方按清单）' if hybrid else ''}", file=sys.stderr)
    return tpl

LAST_SOURCE_STATS = []

def load_sources(specs, allow_private=False, template=None):
    sources, raw = [], {}
    stats = []
    for i, spec in enumerate(specs):
        # 源后缀（可组合）：|only:<分类/源分组>[,…] 只取该分类或源分组台
        # （如 atsushi444/adult 只取 ADULTO 的 24/7 直播频道，其余
        # 11544 条点播标题不采集）；|group:<分类> 整源强制分类（平台直播/轮播
        # 等主播名无关键词可判）；|ua:<UA> 拉取与测活/播放带指定 UA（南风/
        # 综合直播等源站认 UA）；|cap:<n> 单源条数上限（平台/轮播大源防探活爆炸）；
        # |exclude:<子串>[,…] 台名或源分组含该子串的条目整批剔除（如
        # zbdsj0515 的「频道密码」条目与「捐赠获取密码」分组不入产品）
        only_groups, force_group, ua, cap = set(), "", "", MAX_SOURCE_CHANNELS
        exclude_subs = []
        while "|" in spec:
            head, _, tail = spec.rpartition("|")
            kind, sep, val = tail.partition(":")
            if not sep or kind.strip() not in ("only", "group", "ua", "cap",
                                               "exclude"):
                break
            spec, val = head.strip(), val.strip()
            if kind.strip() == "only":
                only_groups = {g.strip() for g in val.split(",") if g.strip()}
            elif kind.strip() == "exclude":
                exclude_subs = [g.strip() for g in val.split(",") if g.strip()]
            elif kind.strip() == "group":
                force_group = val
            elif kind.strip() == "ua":
                ua = val
            elif kind.strip() == "cap":
                try:
                    cap = max(1, int(val))
                except ValueError:
                    pass
        sid = f"s{i+1}"
        try:
            text = _fetch_text(spec, allow_private, ua)
            # TVBox 配置 JSON（lives[].url 指向真订阅）：先判 JSON 再解析，
            # 否则 JSON 行含逗号会被 txt 解析器误认成频道。跟随一层拉取，
            # 源名保留原地址（国内源判定/报告溯源不变）
            live_urls = core.tvbox_live_urls(text) \
                if text.lstrip("\ufeff \t\r\n").startswith("{") else []
            channels = [] if live_urls else core.parse_subscription(text)
            if live_urls:
                for live_url in live_urls:
                    if len(channels) >= cap:
                        break
                    try:
                        sub = core.parse_subscription(
                            _fetch_text(live_url, allow_private, ua))
                    except Exception as e:
                        print(f"警告：TVBox lives 子源拉取失败已跳过 {live_url}: {e}",
                              file=sys.stderr)
                        continue
                    if len(sub) > cap:
                        print(f"警告：TVBox lives 子源 {len(sub)} 条超上限已跳过 {live_url}",
                              file=sys.stderr)
                        continue
                    channels += sub
        except Exception as e:
            # 单个公开源临时不可达不拖垮整轮（定时任务口径）；全灭才退出
            print(f"警告：订阅源拉取失败已跳过 {spec}: {e}", file=sys.stderr)
            stats.append({"source": redact_source(spec), "ok": False,
                          "error": str(e)[:200], "channels": 0})
            continue
        sources.append({"id": sid, "name": spec, "enabled": True,
                        "force_group": force_group})
        if ua:  # 源站认 UA：线路测活/输出播放都带上（自带头优先）
            for rc in channels:
                rc.headers.setdefault("User-Agent", ua)
        raw[sid] = channels
        if exclude_subs:
            raw[sid] = [rc for rc in raw[sid]
                        if not any(s in rc.name or s in rc.group
                                   for s in exclude_subs)]
        if only_groups:
            # only 先于清单门控：源分组名（ADULTO）或分类名命中才保留，
            # 其余条目不进候选池（点播大源只取直播频道组）
            raw[sid] = [rc for rc in raw[sid]
                        if rc.group in only_groups
                        or core.classify(rc.name, rc.group) in only_groups]
        if template is not None and not getattr(template, "hybrid", False):
            # 只按列表提取在 cap 截断前过滤，列表台不被源前段无关台挤掉；
            # 测试/音乐/时尚/纪实放宽清单门控（整源强制/分类判定该组直接保留，
            # MV/点播仍过滤），否则台名对不上清单整批被挡成 0 台
            raw[sid] = [rc for rc in raw[sid]
                        if not (template.resolve(rc.name)
                                and template.resolve(rc.name)[1] == "地方频道")
                        and (template.resolve(rc.name)
                             or core.relaxed_live_group(rc.name, rc.group, rc.url,
                                                        force_group))]
        if len(raw[sid]) > cap:
            print(f"警告：源 {spec} {len(raw[sid])} 条超上限，截断到 "
                  f"{cap} 条", file=sys.stderr)
            # 截断优先保留中央/卫视/4K，避免大源前段无关台挤掉央卫补齐线
            pri = [rc for rc in raw[sid]
                   if core.classify(rc.name, rc.group) in ("中央", "卫视", "4K频道")
                   or (template is not None and template.resolve(rc.name))]
            rest = [rc for rc in raw[sid] if rc not in pri]
            raw[sid] = (pri + rest)[:cap]
        print(f"源 {spec}: {len(raw[sid])} 条", file=sys.stderr)
        stats.append({"source": redact_source(spec), "ok": True,
                      "channels": len(raw[sid])})
    if not sources:
        raise SystemExit("全部订阅源拉取失败")
    LAST_SOURCE_STATS[:] = stats
    return sources, raw

def redact_source(spec):
    """报告里源地址脱敏：去掉 query（token 不落盘）。"""
    base = str(spec).split("|")[0]
    if base.startswith(("http://", "https://")):
        u = urllib.parse.urlsplit(base)
        return urllib.parse.urlunsplit((u.scheme, u.netloc, u.path, "", ""))
    return pathlib.Path(base).name

def build_channels(specs, allow_private=False, template="auto"):
    if template == "auto":
        template = load_template()
    sources, raw = load_sources(specs, allow_private, template=template)
    return core.merge_channels(sources, raw, {}, template=template)

def apply_check(channels, deep=False, concurrency=32, timeout=8.0, allow_private=False):
    """L1 两段测活（清单→分片，每台候选封顶防单台几十线拖垮整轮）；
    分辨率实测（不依赖 --deep）：全部存活线（最高分辨率为主排序）+
    非严格组无存活台的可疑线（保底选最高分辨率，海外分片被拦时
    清单变体声明仍可读到分辨率）；中央/卫视全部测通线都实测
    分辨率（只测前 3 条会把真高清线误判未知），且不测可疑保底候选
    （中央/卫视只保底未知但测通线，未测通不保底）；其它组先测前 3 条测通线，>=1080p
    不足 5 条时补测其余测通线（1080 够 5 条去掉 720、不足用 720 补，
    防 1080/720 线排在后面没测到被误判）；
    deep 时另对每台前 8 条存活线做 L2 深测排序。"""
    lines = []
    for ch in channels:
        # 候选封顶：核心分类多测保最优5线质量；分类新增组少测，
        # 平台/轮播/国际其他每台 2 条足够（主播流单线为主），防整轮超时
        cap = None  # 有多少条线路测多少条、保留多少条，不再每台封顶
        # 国内可达源优先测（海外测不通不等于国内不活，候选名额先给国内源）
        # mp4 直链不加入检测（merge 已过滤，这里防手工构造频道漏入）
        ordered = sorted((l for l in ch["lines"] if not core.is_mp4_url(l.get("url", ""))
                          and not core.is_blocked_url(l.get("url", ""))),
                         key=lambda l: 0 if core.is_domestic_line(l) else 1)
        lines.extend(ordered)
    results = core.check_lines(lines, concurrency=concurrency, per_host=6, timeout=timeout,
                               allow_private=allow_private, force=True)
    for line, res in zip(lines, results):
        if res:
            line.update(res)
    cand, seen = [], set()
    for ch in channels:
        ok_count = 0
        for l in ch["lines"]:
            if l["status"] == "ok" and not l.get("height"):  # L1 已带分辨率不重复拉
                pass
            if l["status"] == "ok" and not l.get("height"):
                ok_count += 1
                # 平台/轮播无分辨率门槛，不做分辨率实测省整轮时间
                if id(l) not in seen:
                    seen.add(id(l)); cand.append(l)
            # 只收活线：suspect/不可测/未测不收录，不做保底分辨率实测
    def _run_resolution(cands, label):
        if not cands:
            return
        print(f"分辨率实测{label} {len(cands)} 线（只收测通活线，分辨率仅排序）…", file=sys.stderr)
        for line, res in zip(cands, core.resolution_check_lines(
                cands, concurrency=96, timeout=max(timeout, 8.0),
                allow_private=allow_private)):
            if res:
                line.update({k: v for k, v in res.items() if v not in (None, "") or k == "deep_error"})

    _run_resolution(cand, "")
    # 其它分组补测：>=1080p 不足 5 条时，其余测通线也实测——
    # 1080 够 5 条要去掉 720、不足要用 720 补齐，都得先知道全貌
    # （候选已受 L1 每台封顶 8/4/2 条，不会爆炸）
    cand2 = []
    for ch in channels:
        if ch["group"] in core.STRICT_HD_GROUPS or \
                ch["group"] not in core.MIN_RESOLUTION_GROUPS:
            continue
        if sum(1 for l in ch["lines"] if l["status"] == "ok"
               and (l.get("height") or 0) >= 1080) >= 5:
            continue
        for l in ch["lines"]:
            if l["status"] == "ok" and id(l) not in seen:
                seen.add(id(l)); cand2.append(l)
    _run_resolution(cand2, "补测")
    if deep:
        cand = []
        for ch in channels:
            ok = sorted((l for l in ch["lines"] if l["status"] == "ok"), key=core.line_rank2)
            cand.extend(ok[:8])
        if cand:
            for line, res in zip(cand, core.deep_check_lines(cand, allow_private=allow_private)):
                if res:
                    # 深测失败不抹掉已实测分辨率
                    line.update({k: v for k, v in res.items() if v not in (None, "")})
    # 健壮补测：活线 <2 的台，suspect/unknown 线再测一轮（一次抖动不丢台）
    weak = [l for ch in channels
            if sum(1 for x in ch["lines"] if x["status"] == "ok") < 2
            for l in ch["lines"] if l["status"] in ("suspect", "unknown")
            and not core.is_mp4_url(l.get("url", ""))]
    if weak:
        print(f"补测弱台线路 {len(weak)} 条…", file=sys.stderr)
        for line, res in zip(weak, core.check_lines(
                weak, concurrency=concurrency, per_host=6, timeout=timeout,
                allow_private=allow_private, force=True)):
            if res and res.get("status") == "ok":
                line.update(res)
    for ch in channels:
        ch["lines"].sort(key=core.line_rank2)
    return channels

# ---------- 跨轮状态（fail_streak/成功率不每轮清零） ----------
def load_state(channels, state_path):
    if not state_path or not pathlib.Path(state_path).is_file():
        return
    try:
        state = json.loads(pathlib.Path(state_path).read_text(encoding="utf-8"))
    except Exception:
        return
    for ch in channels:
        for l in ch["lines"]:
            h = state.get(l["url"]) or {}
            for k in ("checks", "oks", "fail_streak", "last_ok"):
                if h.get(k):
                    l[k] = h[k]

def save_state(channels, state_path):
    if not state_path:
        return
    state = {}
    for ch in channels:
        for l in ch["lines"]:
            if l.get("checks"):
                state[l["url"]] = {k: l.get(k) or 0 for k in
                                   ("checks", "oks", "fail_streak", "last_ok")}
    _atomic_write(pathlib.Path(state_path),
                  json.dumps(state, ensure_ascii=False))

def stats(channels, limit=0):
    out = {}
    for g in core.TARGET_GROUPS:
        chs = [c for c in channels if c["group"] == g]
        # 日本成人台/台湾松视台同显示「测试频道」，统计累加不覆盖
        d = out.setdefault(core.display_group(g),
                           {"channels": 0, "with_lines": 0, "lines": 0})
        d["candidates"] = d.get("candidates", 0) + len(chs)
        d["channels"] += sum(1 for c in chs if core.output_lines(c, limit))
        d["with_lines"] += sum(1 for c in chs if core.output_lines(c, limit))
        d["lines"] += sum(len(core.output_lines(c, limit)) for c in chs)
    return out

def _atomic_write(path: pathlib.Path, text: str):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

def write_subscription(target, out_dir, top=5, sources=(), checked=True,
                       deep=False, keyword="", epg_text="", logo_template="",
                       exclude_test=False):
    """把已测活分类的频道写成订阅文件 live.m3u/live.txt + report.json。返回 report。"""
    out = pathlib.Path(out_dir); out.mkdir(parents=True, exist_ok=True)
    _atomic_write(out / "live.m3u", core.render_m3u(
        target, limit=top, exclude_test=exclude_test, logo_template=logo_template,
        epg_url="epg.xml" if epg_text else ""))
    _atomic_write(out / "live.txt", core.render_txt(
        target, limit=top, exclude_test=exclude_test))
    if epg_text:
        _atomic_write(out / "epg.xml", epg_text)
    hd = []
    for c in target:
        if c["group"] not in core.MIN_RESOLUTION_GROUPS:
            continue
        lines_out = core.output_lines(c, top)
        if not lines_out:
            continue
        hd.append({"group": core.display_group(c["group"]), "name": c["name"],
                   "resolutions": [f"{l.get('width') or '?'}x{l.get('height') or '?'}"
                                   for l in lines_out],
                   "status": [l["status"] for l in lines_out],
                   "fallback": not any(core.meets_resolution(l, c["group"])
                                       and l["status"] == "ok" for l in lines_out)})
    missing = [{"group": core.display_group(c["group"]), "name": c["name"],
                "candidates": len(c["lines"])}
               for c in target if not core.output_lines(c, top)]
    single = [c["name"] for c in target if len(core.output_lines(c, top)) == 1]
    fail_reasons = {}
    for c in target:
        for l in c["lines"]:
            if l.get("status") in ("suspect", "dead") and l.get("error"):
                k = str(l["error"])[:60]
                fail_reasons[k] = fail_reasons.get(k, 0) + 1
    report = {"generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
              "groups": stats(target, top),
              "missing_channels": missing, "missing_count": len(missing),
              "single_line_channels": single, "single_line_count": len(single),
              "source_stats": list(LAST_SOURCE_STATS),
              "fail_reasons": dict(sorted(fail_reasons.items(),
                                           key=lambda x: -x[1])[:20]),
              "total_channels": sum(1 for c in target if core.output_lines(c, top)),
              "candidate_channels": len(target),
              "total_lines": sum(len(core.output_lines(c, top)) for c in target),
              "sources": [redact_source(x) for x in sources], "top": top, "checked": checked,
              "deep": deep, "keyword": keyword,
              "min_resolution": {"口径": "测通活线未已证低于720P；默认5线央卫10线；无活线保底不可测线",
                                 "已证>=720P线": sum(1 for c in target for l in core.output_lines(c, top) if (l.get("height") or 0) >= 720),
                                 "分辨率未知测通线": sum(1 for c in target for l in core.output_lines(c, top) if not (l.get("height") or 0)),
                                 "已证低于720P去掉线": sum(1 for c in target for l in c["lines"] if l.get("status") == "ok" and core.proven_below_720(l))},
              "hd_channels": hd,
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
          "/live.txt": ("live.txt", "text/plain; charset=utf-8"),
          "/epg.xml": ("epg.xml", "application/xml; charset=utf-8")}
_SERVE_SEM = threading.BoundedSemaphore(32)

def make_handler(directory, token=""):
    root = pathlib.Path(directory)
    class Handler(BaseHTTPRequestHandler):
        server_version = "tv-search"
        def log_message(self, fmt, *args):  # 访问日志不带 query，防订阅令牌落日志
            sys.stderr.write("%s - %s %s\n" % (self.address_string(), self.command,
                             urllib.parse.urlsplit(self.path).path))
        def _send(self, code, body, ctype="text/plain; charset=utf-8", head=False):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            etag = '"' + hashlib.sha256(data).hexdigest()[:32] + '"'
            if code == 200 and self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.end_headers()
                return
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("ETag", etag)
            self.end_headers()
            if not head:
                self.wfile.write(data)
        def _handle(self, head=False):
            if not _SERVE_SEM.acquire(blocking=False):
                return self._send(503, "busy\n", head=head)
            try:
                return self._handle_inner(head)
            finally:
                _SERVE_SEM.release()
        def _handle_inner(self, head=False):
            parsed = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(parsed.path)
            if path in ("/", "/healthz"):
                return self._send(200, "tv-search 订阅服务\n/live.m3u\n/live.txt\n/epg.xml\n", head=head)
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
    if host not in ("127.0.0.1", "localhost", "::1") and not token:
        print("警告：serve 对外监听且未设 --token，局域网内任何人可拉订阅",
              file=sys.stderr)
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

def build_epg(target, args):
    spec = getattr(args, "epg", "")
    if not spec:
        return ""
    try:
        if spec.startswith(("http://", "https://")):
            status, _h, body, _f, _t = core.http_get(
                spec, timeout=30, max_bytes=64 * 1024 * 1024,
                allow_private=getattr(args, "allow_private", False), deadline_s=120)
            if status >= 400:
                raise ValueError(f"HTTP {status}")
            data = body
        else:
            data = pathlib.Path(spec).read_bytes()
        epg = core.parse_xmltv(data)
        matched = core.match_epg(target, epg, {})
        for ch in target:  # EPG 台标/tvg-id 回填
            eid = matched.get(ch["key"])
            if eid:
                ch["tvg_id"] = ch.get("tvg_id") or eid
                ch["logo"] = ch.get("logo") or (epg["channels"].get(eid) or {}).get("logo", "")
        print(f"EPG 匹配 {len(matched)}/{len(target)} 台", file=sys.stderr)
        return core.render_xmltv(target, epg, matched)
    except Exception as e:
        print(f"警告：EPG 拉取/解析失败已跳过: {e}", file=sys.stderr)
        return ""

def generate_and_serve(channels, args, keyword=""):
    """搜索聚合后一键生成订阅：测活 → 分类/关键词过滤 → 写文件 → serve 端点。"""
    target = core.target_channels(channels)
    if keyword:
        target = core.search_channels(target, keyword)
    load_state(target, getattr(args, "state", ""))
    if not getattr(args, "no_check", False):
        apply_check(target, deep=args.deep, concurrency=args.concurrency,
                    timeout=args.timeout, allow_private=args.allow_private)
        save_state(target, getattr(args, "state", ""))
    report = write_subscription(target, args.out_dir, top=args.top, sources=args.source,
                                checked=not getattr(args, "no_check", False),
                                deep=args.deep, keyword=keyword,
                                epg_text=build_epg(target, args),
                                logo_template=getattr(args, "logo_template", ""),
                                exclude_test=getattr(args, "exclude_test", False))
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
    p.add_argument("--top", type=int, default=5, help="每台保留条数（默认5，中央/卫视/4K 10），0=全部保留")
    p.add_argument("--deep", action="store_true", help="L2 深测（分辨率/余量）参与排序")
    p.add_argument("--no-check", action="store_true", help="不测活（未知线路不输出，仅调试解析分类）")
    p.add_argument("--concurrency", type=int, default=32)
    p.add_argument("--timeout", type=float, default=8.0)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=34511)
    p.add_argument("--token", default="", help="订阅令牌（可选，地址带 ?token=）")
    p.add_argument("--public-url", default="", help="对外地址前缀，如 https://tv.example.com（反代/域名）")
    p.add_argument("--no-serve", action="store_true", help="只生成订阅文件，不常驻 serve")
    p.add_argument("--channels", default="", help="频道列表模板（显式指定才只按列表提取，默认全分类）")
    p.add_argument("--alias", default="", help="别名表（默认仓库 alias.txt，重叠路线并入列表频道）")
    p.add_argument("--no-template", action="store_true", help="不用频道列表模板，走原分类口径")
    p.add_argument("--epg", default="", help="XMLTV EPG 地址或本地文件，生成 epg.xml 并回填台标")
    p.add_argument("--logo-template", default="", help="台标模板，如 https://x/{id}.png")
    p.add_argument("--exclude-test", action="store_true", help="订阅不含测试频道")
    p.add_argument("--state", default="", help="跨轮测活状态文件（fail_streak/成功率持久化）")
    if keyword:
        p.add_argument("--keyword", default="", help="只生成搜索命中的台（留空=分类全部）")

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
    p.add_argument("--channels", default="", help="频道列表模板（显式指定才启用，默认全分类）")
    p.add_argument("--alias", default="", help="别名表（默认仓库 alias.txt）")
    p.add_argument("--no-template", action="store_true", help="不用频道列表模板")
    p.add_argument("--epg", default="", help="XMLTV EPG 地址或本地文件")
    p.add_argument("--logo-template", default="")
    p.add_argument("--exclude-test", action="store_true", help="订阅不含测试频道")
    p.add_argument("--state", default="", help="跨轮测活状态文件")

    p = sub.add_parser("subscribe", help="一键：搜索聚合→测活→分类→最优5条→生成订阅地址/文件")
    _add_pipeline_args(p, keyword=True)

    p = sub.add_parser("build", help="测活+分类+最优5条，输出 m3u/txt 文件（不 serve）")
    p.add_argument("--source", action="append", required=True)
    p.add_argument("--allow-private", action="store_true")
    p.add_argument("--out-dir", default="output")
    p.add_argument("--top", type=int, default=5, help="每台保留条数（默认5，中央/卫视/4K 10），0=全部保留")
    p.add_argument("--deep", action="store_true", help="L2 深测（分辨率/余量）参与排序")
    p.add_argument("--no-check", action="store_true", help="不测活（未知线路不输出，仅调试解析分类）")
    p.add_argument("--concurrency", type=int, default=32)
    p.add_argument("--timeout", type=float, default=8.0)
    p.add_argument("--channels", default="", help="频道列表模板（显式指定才启用，默认全分类）")
    p.add_argument("--alias", default="", help="别名表（默认仓库 alias.txt）")
    p.add_argument("--no-template", action="store_true", help="不用频道列表模板")
    p.add_argument("--epg", default="", help="XMLTV EPG 地址或本地文件")
    p.add_argument("--logo-template", default="")
    p.add_argument("--exclude-test", action="store_true", help="订阅不含测试频道")
    p.add_argument("--state", default="", help="跨轮测活状态文件")

    p = sub.add_parser("serve", help="把已生成的订阅目录以 HTTP 提供 live.m3u/live.txt 端点")
    p.add_argument("--dir", default="output"); p.add_argument("--port", type=int, default=34511)
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--token", default="", help="订阅令牌（可选，地址带 ?token=）")
    p.add_argument("--public-url", default="")
    args = ap.parse_args(argv)

    if args.cmd == "serve":
        return serve_subscription(args.dir, args.host, args.port, args.token, args.public_url)

    template = None if getattr(args, "no_template", False) else load_template(
        getattr(args, "channels", ""), getattr(args, "alias", ""))
    channels = build_channels(args.source, args.allow_private, template=template)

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
            print(f"[{core.display_group(ch['group'])}] {ch['name']}  线路{len(ch['lines'])}条")
            for l in lines:
                print(f"  {l.get('status','unknown'):10s} {l.get('latency_ms') or '-'}ms  {l['url']}")
        print(f"共 {len(hits)} 台")
        return 0

    # build：先按分类过滤再测活，不测注定被过滤的台
    target = core.target_channels(channels)
    load_state(target, getattr(args, "state", ""))
    if not args.no_check:
        apply_check(target, deep=args.deep, concurrency=args.concurrency,
                    timeout=args.timeout, allow_private=args.allow_private)
        save_state(target, getattr(args, "state", ""))
    report = write_subscription(target, args.out_dir, top=args.top, sources=args.source,
                                checked=not args.no_check, deep=args.deep,
                                epg_text=build_epg(target, args),
                                logo_template=getattr(args, "logo_template", ""),
                                exclude_test=getattr(args, "exclude_test", False))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"已输出 {args.out_dir}/live.m3u、{args.out_dir}/live.txt（分类、每台最优 {args.top} 条）；"
          f"生成订阅地址：python -m tvsearch serve --dir {args.out_dir} --port 34511")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
