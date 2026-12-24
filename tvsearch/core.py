#!/usr/bin/env python3
"""tv-search 核心：搜索聚合、分类归一、L1/L2 测活、最优线路、双格式输出。纯标准库。

源自 fnIPTV 引擎抽取的独立项目。空壳：不内置任何频道、订阅地址或账号。
"""
from __future__ import annotations

import ipaddress
import re
import socket
import threading
import ssl
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

UA_DEFAULT = "Mozilla/5.0 (Linux; Android 11; TV) AppleWebKit/537.36 Chrome/120 Safari/537.36"
# 用户指定六类，顺序即输出顺序；其他/测试频道只作内部标记，输出时过滤。
GROUP_ORDER = ["港澳台", "中央", "卫视", "4K频道", "国外新闻", "广东地方频道", "其他", "测试频道"]
TARGET_GROUPS = GROUP_ORDER[:6]
UNTESTABLE_SCHEMES = {"udp", "rtp", "rtsp", "rtmp", "mms", "p2p", "sop"}


# ---------- SSRF ----------
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")  # Clash fake-ip 应答段（与 fnStream 同口径）


def _ip_blocked(ip: str, allow_private: bool, literal: bool = False) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True
    if addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved or addr.is_unspecified:
        return True
    # 域名解析到 fake-ip 段说明连接进代理隧道而非内网，不放行则 fake-ip
    # 环境下订阅拉取/测活全灭；字面 IP 写 198.18.x 不是 fake-ip，照常拦。
    if not literal and addr in _FAKE_IP_NET:
        return False
    if allow_private:
        return False
    # 非全局一律拦：含 CGNAT 100.64/10（is_private 为 False，此前漏拦，
    # 该段含云元数据地址）、基准/文档/保留等特殊段。
    return not addr.is_global


# DNS 解析缓存+超时：几千线路同几个 host 逐线无缓存解析会拖垮整轮测活
# （fnStream 实测同类问题 225 个模块解析 259 秒），且 getaddrinfo 本身无超时。
_DNS_CACHE: dict[str, tuple[float, tuple[str, ...] | None, str]] = {}
_DNS_LOCK = threading.Lock()


def _resolve_host(host: str, port: int) -> tuple[tuple[str, ...] | None, str]:
    key = host.lower()
    now = time.monotonic()
    with _DNS_LOCK:
        hit = _DNS_CACHE.get(key)
        if hit and hit[0] > now:
            return hit[1], hit[2]
    ips: tuple[str, ...] | None = None
    err = ""
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        infos = pool.submit(socket.getaddrinfo, host, port, proto=socket.IPPROTO_TCP).result(timeout=3.0)
        ips = tuple(dict.fromkeys(info[4][0] for info in infos if info[4]))
        if not ips:
            err = "DNS 无结果"
    except Exception as e:
        err = f"DNS 解析失败: {e}"
    finally:
        pool.shutdown(wait=False)
    with _DNS_LOCK:
        _DNS_CACHE[key] = (now + (300 if ips else 30), ips, err)
    return ips, err


def url_allowed(url: str, allow_private: bool = False) -> tuple[bool, str]:
    """校验 URL 可抓取：仅 http/https，解析后任一 IP 命中私网/保留即拦。"""
    try:
        p = urllib.parse.urlsplit(url)
    except Exception:
        return False, "地址解析失败"
    if p.scheme not in ("http", "https"):
        return False, f"不支持的协议 {p.scheme or '空'}"
    host = p.hostname
    if not host:
        return False, "缺少主机名"
    if host in ("localhost",) or host.endswith((".local", ".lan", ".home", ".internal")):
        if not allow_private:
            return False, "内网地址已拦截"
    try:
        ipaddress.ip_address(host)
        literal = True
    except ValueError:
        literal = False
    ips, err = _resolve_host(host, p.port or (443 if p.scheme == "https" else 80))
    if not ips:
        return False, err or "DNS 无结果"
    for ip in ips:
        if _ip_blocked(ip, allow_private, literal=literal):
            return False, f"目标 IP {ip} 属私网/保留段已拦截"
    return True, ""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _quote_url(url: str) -> str:
    """含空格/中文的订阅地址先编码再请求（此前 InvalidURL 直接判死整线）。
    已有 %XX 不重复编码；fragment 不发给服务器，直接去掉。"""
    p = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(p.path, safe="/%:@!$&'()*+,;=~")
    query = urllib.parse.quote(p.query, safe="/?%:@!$&'()*+,;=~")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, path, query, ""))


def _sanitize_header(v: str) -> str:
    v = str(v).replace("\r", " ").replace("\n", " ").strip()
    return "".join(c if ord(c) < 256 else urllib.parse.quote(c) for c in v)


def http_get(url: str, headers: dict | None = None, timeout: float = 10.0,
             max_bytes: int = 20 * 1024 * 1024, allow_private: bool = False,
             range_bytes: int = 0, truncate: bool = False,
             media_stop_bytes: int = 0,
             deadline_s: float | None = None) -> tuple[int, dict, bytes, str, float]:
    """GET 并手动跟随重定向（逐跳 SSRF 校验）。返回 (status, headers, body, final_url, ttfb_ms)。

    truncate=True（测活用）：只读所需字节就主动断开，源站忽略 Range 返回完整流/
    大分片时溢出不算失败。media_stop_bytes>0 时，非清单（媒体直链）读够该字节
    即停，不必等读满上限；清单则读到 max_bytes 为止（清单与媒体分开限额）。
    truncate=False（拉订阅）：超上限仍报错，防超大响应。
    总截止 deadline_s（默认 max(20, timeout*3)，拉订阅显式 180）：socket timeout 只管单次
    recv，慢速滴流（每几秒一字节）此前能无限挂住测活/拉取线程。"""
    hdrs = {"User-Agent": UA_DEFAULT, "Accept": "*/*"}
    if headers:
        hdrs.update({k: _sanitize_header(v) for k, v in headers.items() if v})
    if range_bytes:
        hdrs["Range"] = f"bytes=0-{range_bytes - 1}"
    opener = urllib.request.build_opener(_NoRedirect)
    deadline = time.monotonic() + (deadline_s if deadline_s else max(20.0, timeout * 3))
    cur = url
    for _ in range(6):
        ok, why = url_allowed(cur, allow_private)
        if not ok:
            raise ValueError(why)
        if time.monotonic() > deadline:
            raise TimeoutError("响应超时（慢速滴流或重定向链过长）")
        req = urllib.request.Request(_quote_url(cur), headers=hdrs, method="GET")
        t0 = time.monotonic()
        try:
            resp = opener.open(req, timeout=timeout)
            status = resp.status
            rheaders = {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as e:
            resp, status = e, e.code
            rheaders = {k.lower(): v for k, v in e.headers.items()} if e.headers else {}
        ttfb = (time.monotonic() - t0) * 1000
        if status in (301, 302, 303, 307, 308) and rheaders.get("location"):
            try:
                resp.close()
            except Exception:
                pass
            cur = urllib.parse.urljoin(cur, rheaders["location"])
            continue
        # 分块读并逐块查总截止：滴流源站每块都赶在 socket timeout 内，
        # 只有总截止能终止它（拉订阅与测活同理）。
        limit = max_bytes if truncate else max_bytes + 1
        chunks: list[bytes] = []
        got = 0
        try:
            while got < limit:
                if time.monotonic() > deadline:
                    raise TimeoutError("响应超时（慢速滴流）")
                # read1 单次 recv 即返回；read(n) 会攒满 n 才返回，
                # 滴流时总截止检查永远够不着（实测挂死）。
                chunk = resp.read1(min(32 * 1024, limit - got))
                if not chunk:
                    break
                chunks.append(chunk)
                got += len(chunk)
                if truncate and media_stop_bytes and got >= media_stop_bytes:
                    head = b"".join(chunks)[:64].lstrip()[:7]
                    if head != b"#EXTM3U":  # 媒体直链：魔数已够，主动断开
                        break
        finally:
            try:
                resp.close()
            except Exception:
                pass
        body = b"".join(chunks)
        if not truncate and len(body) > max_bytes:
            raise ValueError(f"响应超过上限 {max_bytes // 1024 // 1024}MB")
        return status, rheaders, body, cur, ttfb
    raise ValueError("重定向次数过多")


# ---------- 解析 ----------
@dataclass
class RawChannel:
    name: str
    url: str
    group: str = ""
    tvg_id: str = ""
    logo: str = ""
    headers: dict = field(default_factory=dict)


# 属性单/双引号都认（单引号 group-title='测试频道' 此前整行属性丢失，
# 测试频道泄漏进正常分组，关输出也拦不住；与 fnStream 同口径）
_ATTR_RE = re.compile(r"""([\w-]+)=(?:\"([^\"]*)\"|'([^']*)')""")


def _parse_attrs(text: str) -> dict:
    return {k.lower(): (dq if dq else sq) for k, dq, sq in _ATTR_RE.findall(text)}


def _extinf_name(rest: str) -> tuple[dict, str]:
    """#EXTINF 后半段 -> (属性, 台名)：引号外第一个逗号才算分隔
    （台名含逗号此前被 rsplit 截断；属性值含逗号不误切）。"""
    quote = ""
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("\"", "'") and i > 0 and rest[i - 1] == "=":
            quote = ch
        elif ch == ",":
            return _parse_attrs(rest[:i]), rest[i + 1:].strip()
    return _parse_attrs(rest), ""


def _split_url_headers(url: str) -> tuple[str, dict]:
    """m3u/txt 常见 url|User-Agent=xxx&Referer=yyy 后缀与 url$线路备注。
    此前后缀整段当 URL 测活必死、整线永不输出（fnStream/iDuanJuTV 均认此形态）。"""
    headers: dict = {}
    if "|" in url:
        url, _, suffix = url.partition("|")
        url = url.strip()
        m = re.search(r"(?:user-agent|ua)=([^&|]+)", suffix, re.I)
        r = re.search(r"(?:referer|referrer)=([^&|]+)", suffix, re.I)
        if m:
            headers["User-Agent"] = urllib.parse.unquote(m.group(1).strip())
        if r:
            headers["Referer"] = urllib.parse.unquote(r.group(1).strip())
    if "$" in url:
        base, _, note = url.partition("$")
        if note and not re.search(r"[/?&=]", note):
            url = base.strip()
    return url, headers


def parse_m3u(text: str) -> list[RawChannel]:
    out: list[RawChannel] = []
    cur: RawChannel | None = None
    pending_group = ""
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line:
            continue
        if line.startswith("#EXTINF"):
            attrs, name = _extinf_name(line.split(":", 1)[1] if ":" in line else "")
            cur = RawChannel(name=name or attrs.get("tvg-name", "未命名"),
                             url="", group=attrs.get("group-title", "") or pending_group,
                             tvg_id=attrs.get("tvg-id", ""), logo=attrs.get("tvg-logo", ""))
        elif line.startswith("#EXTGRP:"):
            pending_group = line[8:].strip()
            if cur is not None and not cur.group:
                cur.group = pending_group
        elif line.startswith("#EXTVLCOPT:"):
            kv = line[11:].strip()
            if cur is not None and "=" in kv:
                k, v = kv.split("=", 1)
                k = k.strip().lower()
                if k in ("http-user-agent", "user-agent"):
                    cur.headers["User-Agent"] = v.strip()
                elif k in ("http-referrer", "http-referer", "referrer", "referer"):
                    cur.headers["Referer"] = v.strip()
        elif line.startswith("#"):
            continue
        else:
            if cur is None:
                cur = RawChannel(name=line.rsplit("/", 1)[-1] or "未命名", url="", group=pending_group)
            cur.url, suffix_headers = _split_url_headers(line)
            for k, v in suffix_headers.items():
                cur.headers.setdefault(k, v)  # EXTVLCOPT 优先
            if cur.name and cur.url:
                out.append(cur)
            cur = None
    return out


def parse_txt(text: str) -> list[RawChannel]:
    out: list[RawChannel] = []
    group = ""
    for raw in text.lstrip("\ufeff").splitlines():
        line = raw.strip().lstrip("\ufeff")
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^(.*?)\s*[,，]\s*#genre#\s*$", line, re.I)
        if m:
            group = m.group(1).strip()
            continue
        parts = re.split(r"[,，]", line, maxsplit=1)
        if len(parts) == 2:
            name, url = parts[0].strip(), parts[1].strip()
            # txt 多线路以 # 分隔，但仅 # 后跟协议才切（不误伤 URL fragment）
            for u in re.split(r"#(?=[A-Za-z][A-Za-z0-9+.-]*://)", url):
                u = u.strip()
                if u:
                    u, headers = _split_url_headers(u)
                    if u:
                        out.append(RawChannel(name=name, url=u, group=group, headers=headers))
    return out


def parse_subscription(text: str) -> list[RawChannel]:
    text = text.lstrip("\ufeff")
    head = text[:4096]
    if "#EXTM3U" in head or "#EXTINF" in head:
        return parse_m3u(text)
    return parse_txt(text)


# ---------- 分类归一 ----------
_SUFFIX_RE = re.compile(r"[\s\-_·]*(高清|超清|标清|蓝光|HD|FHD|UHD|4K|8K|1080P|720P|HEVC|H\.?265|IPV6|V6)$", re.I)
_BRACKET_RE = re.compile(r"[（(【\[][^）)】\]]*[）)】\]]")


def normalize_name(name: str) -> str:
    n = _BRACKET_RE.sub("", name or "").strip()
    n = re.sub(r"\s+", "", n)
    prev = None
    while prev != n:
        prev = n
        n = _SUFFIX_RE.sub("", n).strip()
    # CCTV-5 / CCTV5 统一；保留 CCTV5+ 与 CCTV5 的区别
    n = re.sub(r"(?i)^CCTV[-_ ]?(\d+)", r"CCTV\1", n)
    n = re.sub(r"(?i)^CGTN[-_ ]?", "CGTN", n)
    return n.upper() if re.fullmatch(r"[A-Za-z0-9+ ]+", n or "") else n


_TEST_KW = ("测试频道", "測試頻道", "成人", "18+", "18＋", "18禁", "福利", "adult")
# 台名也查成人关键词（分组写「其他」时成人台名不得泄漏到正常组）；
# 「福利」不查台名（福利彩票类正常台），裸「18」不查（18台类正常台名），
# 「成人教育/成人高考」是正常教育台，例外不归测试频道。
_TEST_NAME_KW = ("测试频道", "測試頻道", "成人", "18+", "18＋", "18禁", "情色", "adult")
_TEST_NAME_EXCEPT = ("成人教育", "成人高考", "成人自考")
_HKMT_KW = ("香港", "澳门", "澳門", "台湾", "台灣", "TVB", "凤凰", "鳳凰", "翡翠", "明珠",
            "VIUTV", "HOY", "东森", "東森", "中天", "民视", "民視", "三立", "年代", "纬来",
            "緯來", "八大", "台视", "台視", "华视", "華視", "公视", "公視", "港澳", "港台",
            "RTHK", "澳视", "澳視", "莲花", "蓮花", "NOW新闻", "NOW 新闻", "有线新闻", "有線新聞")
_GD_KW = ("广东", "廣東", "珠江", "南方卫视", "南方衛視", "大湾区", "大灣區", "深圳", "广州",
          "廣州", "佛山", "东莞", "東莞", "中山", "珠海", "惠州", "汕头", "汕頭", "湛江",
          "江门", "江門", "肇庆", "肇慶", "梅州", "汕尾", "河源", "阳江", "陽江", "清远",
          "清遠", "潮州", "揭阳", "揭陽", "云浮", "雲浮", "茂名", "韶关", "韶關", "岭南", "嶺南")
_FOREIGN_NEWS_KW = ("CNN", "BBC", "FOX NEWS", "FOXNEWS", "NHK", "DW", "FRANCE 24", "FRANCE24",
                    "AL JAZEERA", "ALJAZEERA", "半岛", "半島", "CNA", "SKY NEWS", "EURONEWS",
                    "BLOOMBERG", "CNBC", "ABC NEWS", "CBS NEWS", "NBC NEWS", "MSNBC",
                    "KBS WORLD", "ARIRANG", "RT NEWS", "CGTN", "国外新闻", "國外新聞",
                    "国际新闻", "國際新聞", "WORLD NEWS")
# CGTN 属中央口径，下方中央判定在国外新闻之前，不会被国外新闻抢走。


def classify(name: str, raw_group: str = "") -> str:
    """归入指定六类之一；不属六类返回「其他」，成人/测试返回「测试频道」（均不输出）。

    判定顺序：测试 > 广东地方 > 4K > 中央 > 港澳台 > 国外新闻 > 卫视。
    广东在卫视之前：广东卫视归广东地方频道；4K 在中央之前：CCTV-4K 归 4K频道。
    """
    g = (raw_group or "").strip()
    gl = g.lower()
    nl = (name or "").lower()
    name_hit = any(k in nl for k in _TEST_NAME_KW) and not (
        any(x in nl for x in _TEST_NAME_EXCEPT)
        and not any(k in nl for k in ("18+", "18＋", "18禁", "情色", "adult", "测试频道", "測試頻道")))
    if any(k.lower() in gl for k in _TEST_KW) or name_hit:
        return "测试频道"
    probe = f"{name} {g}".upper()
    if any(k.upper() in probe for k in _GD_KW):
        return "广东地方频道"
    if "4K" in probe or "UHD" in probe:
        return "4K频道"
    if any(k in probe for k in ("CCTV", "CGTN", "央视", "中央")):
        return "中央"
    if any(k.upper() in probe for k in _HKMT_KW):
        return "港澳台"
    if any(k.upper() in probe for k in _FOREIGN_NEWS_KW):
        return "国外新闻"
    if "卫视" in probe or "衛視" in probe:
        return "卫视"
    # 源分组直接写了六类名时兜底认领（台名无关键词的港澳台/国外新闻等）
    for known in TARGET_GROUPS:
        if known in g:
            return known
    if "央视" in g or "中央" in g:
        return "中央"
    return "其他"


# ---------- 频道库合并 ----------
def merge_channels(sources: list[dict], raw_by_source: dict[str, list[RawChannel]],
                   prev_lines: dict[str, dict]) -> list[dict]:
    """同台多线路合并。prev_lines: url -> 上轮测活记录（保留历史）。"""
    channels: dict[str, dict] = {}
    for src in sources:
        if not src.get("enabled", True):
            continue
        for rc in raw_by_source.get(src["id"], []):
            if not rc.url:
                continue
            key = normalize_name(rc.name) or rc.name
            group = classify(rc.name, rc.group)
            ch = channels.get(key)
            if ch is None:
                ch = {"key": key, "name": rc.name, "group": group, "tvg_id": rc.tvg_id,
                      "logo": rc.logo, "lines": []}
                channels[key] = ch
            # 组别投票：测试频道口径一旦命中不被覆盖；其余取更靠前的组
            if group == "测试频道":
                ch["group"] = "测试频道"
            elif ch["group"] != "测试频道" and GROUP_ORDER.index(group) < GROUP_ORDER.index(ch["group"]):
                ch["group"] = group
            if not ch["tvg_id"] and rc.tvg_id:
                ch["tvg_id"] = rc.tvg_id
            if not ch["logo"] and rc.logo:
                ch["logo"] = rc.logo
            if any(l["url"] == rc.url for l in ch["lines"]):
                continue
            prev = prev_lines.get(rc.url, {})
            line = {"url": rc.url, "source_id": src["id"], "source_name": src.get("name", ""),
                    "headers": dict(rc.headers),
                    "status": prev.get("status", "unknown"),
                    "latency_ms": prev.get("latency_ms"),
                    "speed_kbps": prev.get("speed_kbps"),
                    "checks": prev.get("checks", 0), "oks": prev.get("oks", 0),
                    "fail_streak": prev.get("fail_streak", 0),
                    "last_ok": prev.get("last_ok"), "last_check": prev.get("last_check"),
                    "next_check": prev.get("next_check", 0),
                    "error": prev.get("error", ""),
                    **{k: prev.get(k) for k in
                       ("width", "height", "codec", "fps", "bitrate_kbps",
                        "margin", "deep_at", "deep_error")}}
            scheme = urllib.parse.urlsplit(rc.url).scheme.lower()
            if scheme in UNTESTABLE_SCHEMES:
                line["status"] = "untestable"
            ch["lines"].append(line)
    result = list(channels.values())
    for ch in result:
        ch["lines"].sort(key=line_rank2)
    result.sort(key=lambda c: (GROUP_ORDER.index(c["group"]), c["name"]))
    return result


def line_rank(line: dict) -> tuple:
    order = {"ok": 0, "untestable": 1, "unknown": 2, "suspect": 3, "dead": 4}
    return (order.get(line.get("status", "unknown"), 2),
            line.get("latency_ms") if line.get("latency_ms") is not None else 1e9)


def channel_status(ch: dict) -> str:
    sts = [l["status"] for l in ch["lines"]]
    if "ok" in sts:
        return "ok"
    if "untestable" in sts:
        return "untestable"
    if "unknown" in sts:
        return "unknown"
    if "suspect" in sts:
        return "suspect"
    return "dead"


# ---------- L1 两段测活 ----------
def _is_playlist(body: bytes, url: str, ctype: str) -> bool:
    return body.lstrip()[:7] == b"#EXTM3U" or "mpegurl" in ctype or url.split("?")[0].endswith(".m3u8")


def _pick_segment(text: str, base: str) -> str:
    """主清单取最低码率变体（省流量），媒体清单取最后一个分片。"""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    variants: list[tuple[int, str]] = []
    for i, l in enumerate(lines):
        if l.startswith("#EXT-X-STREAM-INF"):
            bw = 0
            m = re.search(r"BANDWIDTH=(\d+)", l)
            if m:
                bw = int(m.group(1))
            for j in range(i + 1, len(lines)):
                if not lines[j].startswith("#"):
                    variants.append((bw, urllib.parse.urljoin(base, lines[j])))
                    break
    if variants:
        variants.sort()
        return variants[0][1]
    segs = [l for l in lines if not l.startswith("#")]
    if segs:
        return urllib.parse.urljoin(base, segs[-1])
    # EXT-X-MAP 初始化段
    m = re.search(r'#EXT-X-MAP:URI="([^"]+)"', text)
    if m:
        return urllib.parse.urljoin(base, m.group(1))
    return ""


def _media_magic_ok(body: bytes) -> bool:
    if len(body) < 4:
        return False
    if body[0] == 0x47:  # TS sync
        return True
    if body[4:8] == b"ftyp":  # MP4/fMP4
        return True
    if body[:3] == b"FLV" or body[:4] == b"\x1a\x45\xdf\xa3":  # FLV / WebM-MKV
        return True
    if body[:3] == b"ID3" or body[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
        return True
    return False


def check_line(line: dict, timeout: float = 8.0, allow_private: bool = False) -> dict:
    """两段验证：清单可达 → 分片魔数。返回更新后的测活字段。"""
    url = line["url"]
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    now = int(time.time())
    base = {"last_check": now, "checks": line.get("checks", 0) + 1}
    if scheme in UNTESTABLE_SCHEMES:
        return {**base, "status": "untestable", "error": f"{scheme} 协议不可测，保留"}
    if scheme not in ("http", "https"):
        return {**base, "status": "dead", "error": f"不支持的协议 {scheme}",
                "fail_streak": line.get("fail_streak", 0) + 1}
    headers = line.get("headers") or {}
    t0 = time.monotonic()
    try:
        # 清单限额 512KB、媒体直链读够 64KB 魔数即断开：源站忽略 Range
        # 返回完整流时溢出不算失败（此前误杀直链 FLV/大分片台）
        status, rheaders, body, final, ttfb = http_get(
            url, headers, timeout=timeout, max_bytes=512 * 1024,
            allow_private=allow_private, range_bytes=256 * 1024,
            truncate=True, media_stop_bytes=64 * 1024)
        if status == 403:
            raise ValueError("403（可能 UA/Referer 不对或源站拦截）")
        if status >= 400:
            raise ValueError(f"HTTP {status}")
        ctype = rheaders.get("content-type", "")
        total = len(body)
        if _is_playlist(body, final, ctype):
            text = body.decode("utf-8", "ignore")
            if "#EXTM3U" not in text[:64]:
                raise ValueError("清单内容异常（疑似错误页）")
            seg = _pick_segment(text, final)
            if seg and seg != final:
                if "#EXT-X-STREAM-INF" in text:
                    # 变体清单再取一层
                    s2, h2, b2, f2, _ = http_get(seg, headers, timeout=timeout,
                                                 max_bytes=512 * 1024, allow_private=allow_private,
                                                 truncate=True)
                    if s2 >= 400:
                        raise ValueError(f"变体清单 HTTP {s2}")
                    seg2 = _pick_segment(b2.decode("utf-8", "ignore"), f2)
                    if not seg2:
                        raise ValueError("变体清单无分片")
                    seg = seg2
                s3, h3, b3, f3, _ = http_get(seg, headers, timeout=timeout,
                                             max_bytes=128 * 1024, allow_private=allow_private,
                                             range_bytes=128 * 1024, truncate=True)
                if s3 >= 400:
                    raise ValueError(f"分片 HTTP {s3}")
                if not _media_magic_ok(b3):
                    raise ValueError("分片内容非媒体数据")
                total += len(b3)
        else:
            if not _media_magic_ok(body):
                raise ValueError("直链内容非媒体数据（疑似错误页）")
        elapsed = max(time.monotonic() - t0, 0.001)
        return {**base, "status": "ok", "latency_ms": round(ttfb),
                "speed_kbps": round(total * 8 / elapsed / 1000),
                "oks": line.get("oks", 0) + 1, "fail_streak": 0,
                "last_ok": now, "next_check": 0, "error": ""}
    except Exception as e:
        streak = line.get("fail_streak", 0) + 1
        # 失败退避：5min → 15min → 45min → 2h 封顶；连续 3 轮失败判 dead
        backoff = min(300 * (3 ** (streak - 1)), 7200)
        return {**base, "status": "dead" if streak >= 3 else "suspect",
                "fail_streak": streak, "next_check": now + backoff,
                "error": str(e)[:200]}


def check_lines(lines: list[dict], concurrency: int = 32, per_host: int = 4,
                timeout: float = 8.0, allow_private: bool = False,
                force: bool = False) -> list[dict]:
    """并发测活，同 host 限流；未到退避时间的线路跳过（force 除外）。

    同一 (URL, 请求头) 挂多个频道时只测一次、结果回填全部线路
    （此前按 URL 建 dict 只落一台，其余永远 unknown 永不输出）。
    组内任一线路到期即整组测，口径一致；每条线路的计数按自身历史算。"""
    import threading
    now = int(time.time())

    def key_of(l: dict) -> tuple:
        return (l["url"], tuple(sorted((l.get("headers") or {}).items())))

    groups: dict[tuple, list[dict]] = {}
    for l in lines:
        groups.setdefault(key_of(l), []).append(l)
    todo = [g[0] for g in groups.values()
            if force or any(not l.get("next_check") or l["next_check"] <= now for l in g)]
    # 调度器只在全局+同 host 都有空位时才提交：此前 pool 线程先占满
    # 再阻塞等同 host 信号量，几千线路同 CDN 时有效并发塌到 per_host，
    # 其它 host 全部饿死排队（实测瞬间完成的 host 被拖到慢 host 之后）。
    by_key: dict[tuple, dict] = {}
    if todo:
        conc = max(1, min(concurrency, 64))
        per = max(1, per_host)
        from collections import deque
        cond = threading.Condition()
        queues: dict[str, deque] = {}
        for line in todo:
            host = urllib.parse.urlsplit(line["url"]).hostname or ""
            queues.setdefault(host, deque()).append(line)
        pending = len(todo)
        running = 0
        host_running: dict[str, int] = {}
        errors: list[BaseException] = []

        def run(line: dict, host: str):
            nonlocal running
            try:
                res = check_line(line, timeout=timeout, allow_private=allow_private)
                with cond:
                    by_key[key_of(line)] = res
            except BaseException as e:  # check_line 内部已兜底，这里防调度层吞错
                with cond:
                    errors.append(e)
            finally:
                with cond:
                    running -= 1
                    host_running[host] -= 1
                    cond.notify_all()

        with ThreadPoolExecutor(max_workers=conc) as pool:
            with cond:
                while pending or running:
                    progressed = False
                    for host, q in queues.items():
                        while q and running < conc and host_running.get(host, 0) < per:
                            line = q.popleft()
                            pending -= 1
                            running += 1
                            host_running[host] = host_running.get(host, 0) + 1
                            pool.submit(run, line, host)
                            progressed = True
                        if running >= conc:
                            break
                    if pending or running:
                        if not progressed:
                            cond.wait(timeout=1.0)
        if errors:
            raise errors[0]
    out: list[dict] = []
    for l in lines:
        res = by_key.get(key_of(l))
        if not res:
            out.append({})
            continue
        r = dict(res)
        # 状态/延迟/错误同 URL 共享；计数与退避按本线路自身历史重算
        r["checks"] = l.get("checks", 0) + 1
        if r.get("status") == "ok":
            r["oks"] = l.get("oks", 0) + 1
            r["fail_streak"] = 0
        elif r.get("status") in ("suspect", "dead"):
            streak = l.get("fail_streak", 0) + 1
            r["fail_streak"] = streak
            r["status"] = "dead" if streak >= 3 else "suspect"
            r["next_check"] = r.get("last_check", now) + min(300 * (3 ** (streak - 1)), 7200)
        out.append(r)
    return out


# ---------- 双格式输出 ----------
def output_lines(ch: dict, limit: int = 5) -> list[dict]:
    """最优线路：ok 按 line_rank2（状态→余量→分辨率→成功率→延迟）排序，
    不可测保留、可疑且曾成功垫底，dead/未知不输出；每台最多 limit 条（默认最优 5 条）。"""
    ok = [l for l in ch["lines"] if l["status"] == "ok"]
    unt = sorted((l for l in ch["lines"] if l["status"] == "untestable"), key=line_rank2)
    sus = sorted((l for l in ch["lines"] if l["status"] == "suspect" and l.get("last_ok")),
                 key=line_rank2)
    return (sorted(ok, key=line_rank2) + unt + sus)[:max(0, limit)]


def best_lines(ch: dict, limit: int = 5) -> list[dict]:
    """每台最优 limit 条路线（output_lines 别名，语义入口）。"""
    return output_lines(ch, limit)


def target_channels(channels: list[dict]) -> list[dict]:
    """只保留指定六类，按六类顺序+台名排序。"""
    out = [c for c in channels if c.get("group") in TARGET_GROUPS and not c.get("hidden")]
    out.sort(key=lambda c: (TARGET_GROUPS.index(c["group"]), c["name"]))
    return out


def search_channels(channels: list[dict], keyword: str) -> list[dict]:
    """搜索聚合：在合并后的频道库里按台名/归一台名/分类搜索（大小写、空格、连字符不敏感）。"""
    kw = normalize_name(keyword or "").upper()
    if not kw:
        return list(channels)
    out = []
    for ch in channels:
        hay = normalize_name(ch.get("name", "")).upper()
        if kw in hay or kw in (ch.get("group") or "") or kw in (ch.get("key") or "").upper():
            out.append(ch)
    return out


def render_m3u(channels: list[dict], include_test: bool = False,
               epg_url: str = "", limit: int = 5) -> str:
    head = "#EXTM3U"
    if epg_url:  # EPG 头：播放器自动拉节目单（地址由服务端按订阅令牌拼）
        safe = epg_url.replace('"', "'").replace("\n", " ").replace("\r", " ")
        head += f' x-tvg-url="{safe}" url-tvg="{safe}"'
    parts = [head]
    for ch in channels:
        if ch.get("hidden"):
            continue
        if ch["group"] not in TARGET_GROUPS and not (include_test and ch["group"] == "测试频道"):
            continue
        for line in output_lines(ch, limit):
            def q(v: str) -> str:  # 属性值里的引号/换行不得撑破 EXTINF 行
                return str(v or "").replace('"', "'").replace("\n", " ").replace("\r", " ")
            attrs = f'tvg-id="{q(ch["tvg_id"])}" tvg-logo="{q(ch["logo"])}" group-title="{q(ch["group"])}"'
            parts.append(f"#EXTINF:-1 {attrs},{q(ch['name'])}")
            hdrs = line.get("headers") or {}
            for key, opt in (("User-Agent", "http-user-agent"), ("Referer", "http-referrer")):
                if hdrs.get(key):  # 头值换行不得注入伪 EXTINF/伪线路
                    v = str(hdrs[key]).replace("\r", " ").replace("\n", " ").strip()
                    parts.append(f"#EXTVLCOPT:{opt}={v}")
            parts.append(str(line["url"]).replace("\r", "").replace("\n", "").strip())
    return "\n".join(parts) + "\n"


def render_txt(channels: list[dict], include_test: bool = False, limit: int = 5) -> str:
    parts: list[str] = []
    cur_group = None
    for ch in channels:
        if ch.get("hidden"):
            continue
        if ch["group"] not in TARGET_GROUPS and not (include_test and ch["group"] == "测试频道"):
            continue
        lines = output_lines(ch, limit)
        if not lines:
            continue
        if ch["group"] != cur_group:
            cur_group = ch["group"]
            parts.append(f"{cur_group},#genre#")
        # 台名逗号/#genre# 此前撑破 txt 行（频道丢失或伪造分组）；
        # URL fragment 在 txt 里会被消费端切成伪线路，fragment 本就不发
        # 给服务器，去掉不影响播放。m3u 输出保留完整台名与 fragment。
        name = re.sub(r"[,，\r\n]", "、", str(ch["name"])).strip().lstrip("#").strip() or "未命名"
        urls = [str(l["url"]).split("#", 1)[0].replace("\r", "").replace("\n", "").strip()
                for l in lines]
        parts.append(f"{name}," + "#".join(u for u in urls if u))
    return "\n".join(parts) + "\n"
# ---------- 第二期：L2 深测 / EPG 台标 / 选线排序 ----------
import gzip as _gzip
import json as _json
import shutil as _shutil
import subprocess as _subprocess
import xml.etree.ElementTree as _ET
from xml.sax.saxutils import escape as _xml_escape, quoteattr as _xml_quoteattr

DEEP_FIELDS = ("width", "height", "codec", "fps", "bitrate_kbps",
               "margin", "deep_at", "deep_error")


def parse_variants(text: str, base: str) -> list[dict]:
    """主清单变体表：带宽/分辨率/帧率/编码（深测选最高档、兜底元数据）。"""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    out = []
    for i, l in enumerate(lines):
        if not l.startswith("#EXT-X-STREAM-INF"):
            continue
        attrs = _parse_attrs(l.split(":", 1)[1] if ":" in l else "")
        # BANDWIDTH/RESOLUTION/FRAME-RATE 无引号，_parse_attrs 只认引号值，单独抓
        def num(pat):
            m = re.search(pat, l, re.I)
            return m.group(1) if m else ""
        bw = num(r"BANDWIDTH=(\d+)")
        res = num(r"RESOLUTION=(\d+x\d+)")
        fr = num(r"FRAME-RATE=([\d.]+)")
        codecs = attrs.get("codecs", "")
        w = h = 0
        if "x" in res:
            try:
                w, h = (int(x) for x in res.split("x", 1))
            except ValueError:
                w = h = 0
        for j in range(i + 1, len(lines)):
            if not lines[j].startswith("#"):
                out.append({"url": urllib.parse.urljoin(base, lines[j]),
                            "bandwidth": int(bw) if bw else 0,
                            "width": w, "height": h,
                            "fps": float(fr) if fr else 0,
                            "codecs": codecs})
                break
    return out


def _codec_name(codecs: str) -> str:
    c = (codecs or "").lower()
    if "avc1" in c or "h264" in c:
        return "h264"
    if "hev1" in c or "hvc1" in c or "hevc" in c or "h265" in c:
        return "hevc"
    if "av01" in c:
        return "av1"
    if "vp09" in c or "vp9" in c:
        return "vp9"
    return c.split(",")[0].strip()[:16]


def ffprobe_bytes(data: bytes, timeout: float = 15.0) -> dict:
    """对已下载分片字节跑 ffprobe（pipe 输入，ffprobe 本身不联网，
    不绕 SSRF/请求头校验）。无 ffprobe 或解析失败返回 {}。"""
    exe = _shutil.which("ffprobe")
    if not exe or not data:
        return {}
    try:
        p = _subprocess.run(
            [exe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height,codec_name,avg_frame_rate,r_frame_rate,bit_rate",
             "-show_entries", "format=bit_rate,duration",
             "-of", "json", "-i", "pipe:0"],
            input=data, capture_output=True, timeout=timeout)
        if p.returncode != 0 or len(p.stdout) > 1024 * 1024:
            return {}
        info = _json.loads(p.stdout.decode("utf-8", "ignore") or "{}")
    except Exception:
        return {}
    streams = info.get("streams") or []
    if not streams:
        return {}
    st = streams[0]
    fps = 0.0
    for k in ("avg_frame_rate", "r_frame_rate"):
        v = str(st.get(k) or "")
        if "/" in v:
            try:
                a, b = v.split("/", 1)
                if float(b):
                    fps = float(a) / float(b)
                    break
            except ValueError:
                pass
    bitrate = 0
    for v in (st.get("bit_rate"), (info.get("format") or {}).get("bit_rate")):
        try:
            if v and int(v) > 0:
                bitrate = int(v) // 1000
                break
        except (TypeError, ValueError):
            pass
    return {"width": int(st.get("width") or 0), "height": int(st.get("height") or 0),
            "codec": str(st.get("codec_name") or "")[:16],
            "fps": round(fps, 2) if fps else 0, "bitrate_kbps": bitrate}


def deep_check_line(line: dict, timeout: float = 10.0,
                    allow_private: bool = False) -> dict:
    """L2 深测：取最高档变体分片限量下载测速率，ffprobe 解分辨率/编码/帧率，
    速率余量 = 实测速率 / 码率。无 ffprobe 时用变体元数据兜底（明示来源）。
    只更新深测字段，不改 L1 status（深测失败不判死线路）。"""
    now = int(time.time())
    url = line["url"]
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in ("http", "https"):
        return {"deep_at": now, "deep_error": f"{scheme} 协议不可深测"}
    headers = line.get("headers") or {}
    meta: dict = {}
    try:
        _t_first = time.monotonic()
        status, rheaders, body, final, _ = http_get(
            url, headers, timeout=timeout, max_bytes=512 * 1024,
            allow_private=allow_private, range_bytes=256 * 1024,
            truncate=True, media_stop_bytes=64 * 1024)
        _first_elapsed = max(time.monotonic() - _t_first, 0.001)
        if status >= 400:
            raise ValueError(f"HTTP {status}")
        seg_url, seg_body, elapsed = "", b"", 0.0
        if _is_playlist(body, final, rheaders.get("content-type", "")):
            text = body.decode("utf-8", "ignore")
            if "#EXTM3U" not in text[:64]:
                raise ValueError("清单内容异常")
            variants = parse_variants(text, final)
            if variants:
                best = max(variants, key=lambda v: (v["height"], v["bandwidth"]))
                meta = {"width": best["width"], "height": best["height"],
                        "codec": _codec_name(best["codecs"]),
                        "fps": round(best["fps"], 2) if best["fps"] else 0,
                        "bitrate_kbps": best["bandwidth"] // 1000 if best["bandwidth"] else 0}
                s2, h2, b2, f2, _ = http_get(best["url"], headers, timeout=timeout,
                                             max_bytes=512 * 1024,
                                             allow_private=allow_private, truncate=True)
                if s2 >= 400:
                    raise ValueError(f"变体清单 HTTP {s2}")
                seg_url = _pick_segment(b2.decode("utf-8", "ignore"), f2)
            else:
                seg_url = _pick_segment(text, final)
                # 媒体清单 EXT-X-STREAM-INF 不在，码率未知，靠 ffprobe
            if not seg_url:
                raise ValueError("清单无分片")
        else:
            seg_url, seg_body = final, body  # 直链：首段字节已在手
        if not seg_body:
            t0 = time.monotonic()
            s3, h3, seg_body, f3, _ = http_get(
                seg_url, headers, timeout=timeout, max_bytes=2 * 1024 * 1024,
                allow_private=allow_private, range_bytes=2 * 1024 * 1024,
                truncate=True, media_stop_bytes=2 * 1024 * 1024)
            elapsed = max(time.monotonic() - t0, 0.001)
            if s3 >= 400:
                raise ValueError(f"分片 HTTP {s3}")
            if not _media_magic_ok(seg_body):
                raise ValueError("分片内容非媒体数据")
        else:
            elapsed = _first_elapsed
            if not _media_magic_ok(seg_body):
                raise ValueError("直链内容非媒体数据")
        speed_kbps = round(len(seg_body) * 8 / elapsed / 1000)
        probed = ffprobe_bytes(seg_body)
        out = dict(meta)
        for k, v in probed.items():  # ffprobe 实测优先于清单声明
            if v:
                out[k] = v
        bitrate = out.get("bitrate_kbps") or 0
        margin = round(speed_kbps / bitrate, 2) if bitrate else None
        return {"width": out.get("width") or None, "height": out.get("height") or None,
                "codec": out.get("codec") or "", "fps": out.get("fps") or None,
                "bitrate_kbps": bitrate or None, "margin": margin,
                "speed_kbps": speed_kbps, "deep_at": now,
                "deep_error": "" if probed else "无 ffprobe，用清单元数据"}
    except Exception as e:
        return {"deep_at": now, "deep_error": str(e)[:200]}


def deep_check_lines(lines: list[dict], concurrency: int = 4,
                     timeout: float = 10.0, allow_private: bool = False) -> list[dict]:
    """深测并发封顶 8（ffprobe 进程+大分片下载，吃 CPU/带宽），同 URL 只测一次。"""
    seen: dict[tuple, dict] = {}
    todo = []
    for l in lines:
        k = (l["url"], tuple(sorted((l.get("headers") or {}).items())))
        if k not in seen:
            seen[k] = {}
            todo.append((k, l))
    if todo:
        with ThreadPoolExecutor(max_workers=max(1, min(concurrency, 8))) as pool:
            futs = {pool.submit(deep_check_line, l, timeout, allow_private): k
                    for k, l in todo}
            for fut, k in futs.items():
                try:
                    seen[k] = fut.result()
                except Exception as e:
                    seen[k] = {"deep_at": int(time.time()), "deep_error": str(e)[:200]}
    return [dict(seen[(l["url"], tuple(sorted((l.get("headers") or {}).items())))])
            for l in lines]


def _height_tier(line: dict) -> int:
    h = line.get("height") or 0
    for tier, floor in ((4, 2000), (3, 1000), (2, 700), (1, 400)):
        if h >= floor:
            return tier
    return 0


def line_rank2(line: dict) -> tuple:
    """选线排序：状态 → 余量不足(<1 必卡)垫底 → 分辨率档 → 余量(封顶3)
    → 历史成功率 → 延迟。无深测数据不惩罚（排在已测同档之后）。"""
    order = {"ok": 0, "untestable": 1, "unknown": 2, "suspect": 3, "dead": 4}
    margin = line.get("margin")
    starved = 1 if (margin is not None and margin < 1.0) else 0
    checks = line.get("checks") or 0
    rate = (line.get("oks") or 0) / checks if checks else 0.5
    return (order.get(line.get("status", "unknown"), 2), starved,
            -_height_tier(line), -(min(margin, 3.0) if margin is not None else 0),
            -round(rate, 2),
            line.get("latency_ms") if line.get("latency_ms") is not None else 1e9)


# ---------- EPG / 台标 ----------
def parse_xmltv(data: bytes, max_programmes: int = 200000) -> dict:
    """XMLTV 解析：channels{id:{name,logo}} + programmes[{channel,start,stop,title,desc}]。
    拒绝 DOCTYPE/实体（防 XXE/实体膨胀），gzip 自动解（解压封顶 64MB）。"""
    if data[:2] == b"\x1f\x8b":
        # 流式解压封顶：gzip 炸弹先全解压再查大小会先爆内存
        import io as _io
        try:
            with _gzip.GzipFile(fileobj=_io.BytesIO(data)) as gz:
                data = gz.read(64 * 1024 * 1024 + 1)
        except Exception as e:
            raise ValueError(f"EPG gzip 解压失败: {e}")
        if len(data) > 64 * 1024 * 1024:
            raise ValueError("EPG 解压后超过 64MB 上限")
    head = data[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in data[:65536].lower():
        raise ValueError("EPG 含 DOCTYPE/实体声明，已拒绝")
    try:
        root = _ET.fromstring(data)
    except Exception as e:
        raise ValueError(f"EPG XML 解析失败: {e}")
    channels: dict[str, dict] = {}
    programmes: list[dict] = []
    for ch in root.iter("channel"):
        cid = (ch.get("id") or "").strip()
        if not cid:
            continue
        name = ""
        logo = ""
        for el in ch:
            if el.tag == "display-name" and not name:
                name = (el.text or "").strip()
            elif el.tag == "icon" and not logo:
                logo = (el.get("src") or "").strip()
        channels[cid] = {"name": name, "logo": logo}
    for pr in root.iter("programme"):
        if len(programmes) >= max_programmes:
            break
        cid = (pr.get("channel") or "").strip()
        if not cid:
            continue
        title = desc = ""
        for el in pr:
            if el.tag == "title" and not title:
                title = (el.text or "").strip()
            elif el.tag == "desc" and not desc:
                desc = (el.text or "").strip()[:500]
        programmes.append({"channel": cid, "start": pr.get("start") or "",
                           "stop": pr.get("stop") or "", "title": title, "desc": desc})
    return {"channels": channels, "programmes": programmes}


def match_epg(channels: list[dict], epg: dict, overrides: dict) -> dict:
    """频道→EPG id 匹配：人工修正 > tvg-id 精确 > 台名归一。返回 {key: epg_id}。"""
    by_id = epg.get("channels") or {}
    by_name: dict[str, str] = {}
    for cid, info in by_id.items():
        for cand in (cid, info.get("name") or ""):
            k = normalize_name(cand)
            if k and k not in by_name:
                by_name[k] = cid
    out: dict[str, str] = {}
    for ch in channels:
        ov = overrides.get(ch["key"]) or {}
        forced = str(ov.get("epg_id") or "").strip()
        if forced and forced in by_id:
            out[ch["key"]] = forced
        elif ch.get("tvg_id") and ch["tvg_id"] in by_id:
            out[ch["key"]] = ch["tvg_id"]
        elif ch["key"] in by_name:
            out[ch["key"]] = by_name[ch["key"]]
    return out


def render_xmltv(channels: list[dict], epg: dict, matched: dict,
                 include_test: bool = True) -> str:
    """只输出频道库内已匹配台的子集节目单（不整包转发上游 EPG）。"""
    by_id = epg.get("channels") or {}
    keep: dict[str, dict] = {}  # epg_id -> 频道（同 epg_id 多台只出一份）
    for ch in channels:
        if ch.get("hidden"):
            continue
        if ch["group"] not in TARGET_GROUPS and not (include_test and ch["group"] == "测试频道"):
            continue
        eid = matched.get(ch["key"])
        if eid and eid not in keep:
            keep[eid] = ch
    parts = ['<?xml version="1.0" encoding="UTF-8"?>', "<tv>"]
    for eid, ch in keep.items():
        logo = ch.get("logo") or (by_id.get(eid) or {}).get("logo") or ""
        parts.append(f"<channel id={_xml_quoteattr(eid)}>")
        parts.append(f"<display-name>{_xml_escape(ch['name'])}</display-name>")
        if logo.startswith(("http://", "https://")):
            parts.append(f"<icon src={_xml_quoteattr(logo)}/>")
        parts.append("</channel>")
    for pr in epg.get("programmes") or []:
        if pr["channel"] not in keep:
            continue
        parts.append(f"<programme start={_xml_quoteattr(pr['start'])} "
                     f"stop={_xml_quoteattr(pr['stop'])} "
                     f"channel={_xml_quoteattr(pr['channel'])}>")
        parts.append(f"<title>{_xml_escape(pr['title'])}</title>")
        if pr.get("desc"):
            parts.append(f"<desc>{_xml_escape(pr['desc'])}</desc>")
        parts.append("</programme>")
    parts.append("</tv>")
    return "\n".join(parts) + "\n"


def logo_from_template(template: str, ch: dict) -> str:
    """台标库模板 {id}/{name} 填充；只认 http/https，填充值 URL 编码。"""
    t = (template or "").strip()
    if not t.startswith(("http://", "https://")):
        return ""
    url = t.replace("{id}", urllib.parse.quote(ch.get("tvg_id") or ch["key"], safe=""))
    url = url.replace("{name}", urllib.parse.quote(ch["name"], safe=""))
    if "{" in url or "}" in url:
        return ""
    return url
