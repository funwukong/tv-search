#!/usr/bin/env python3
"""tv-search 核心：搜索聚合、分类归一、L1/L2 测活、最优线路、双格式输出。纯标准库。

源自 fnIPTV 引擎抽取的独立项目。空壳：不内置任何频道、订阅地址或账号。
"""
from __future__ import annotations

import ipaddress
import unicodedata
import json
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
# 分类与排序口径（2026-12-25 池田定版）：中央打头，其后卫视、香港、
# 台湾、澳门、4K、地方、主题、国外（只取新加坡/马来西亚/美国/英国
# 全取，其他国家只取中文频道，非中文归内部「国外非中文频道」不输出、
# 不测活）、国际、平台/轮播/歌手2026，所有成人直播频道归并「测试
# 频道」全部显示排最后。组内按主频道序+自然序（见 channel_sort_key），
# 不按台名字符串排（防 CCTV-1/11/12/2 乱序）。
FILTERED_GROUP = "国外非中文频道"
GROUP_ORDER = ["中央", "卫视", "香港频道", "台湾频道", "澳门频道", "4K频道",
               "广东地方频道", "上海地方频道", "江苏地方频道", "湖南地方频道",
               "体育频道", "影视频道", "少儿频道", "纪实频道", "时尚频道", "娱乐频道",
               "生活频道", "教育频道", "新闻频道", "财经频道", "音乐频道",
               "新加坡频道", "马来西亚频道", "美国频道", "英国频道",
               "日本频道", "韩国频道",
               "泰国频道", "越南频道", "印度尼西亚频道", "菲律宾频道",
               "印度频道", "巴基斯坦频道", "孟加拉频道", "缅甸频道",
               "柬埔寨频道", "蒙古频道", "加拿大频道",
               "墨西哥频道", "巴西频道", "阿根廷频道",
               "法国频道", "德国频道", "意大利频道", "西班牙频道",
               "葡萄牙频道", "荷兰频道", "波兰频道", "俄罗斯频道",
               "乌克兰频道", "土耳其频道", "澳大利亚频道", "新西兰频道",
               "南非频道", "埃及频道", "沙特频道", "阿联酋频道",
               "卡塔尔频道", "以色列频道", "伊朗频道", "巴林频道",
               "阿尔及利亚频道", "摩洛哥频道", "罗马尼亚频道",
               "国际其他", "国际频道",
               "日本成人台", "台湾松视台", "测试频道", FILTERED_GROUP]
TARGET_GROUPS = [g for g in GROUP_ORDER if g != FILTERED_GROUP]
# 国外全取四国；其余国家组只保留中文频道（见 classify）
FULL_FOREIGN_GROUPS = {"新加坡频道", "马来西亚频道", "美国频道", "英国频道"}
COUNTRY_GROUPS = GROUP_ORDER[GROUP_ORDER.index("新加坡频道"):
                             GROUP_ORDER.index("国际其他")]
# 所有成人直播频道归并「测试频道」：内部分类分日本成人台/台湾松视台/
# 泛成人测试频道，对外显示名（m3u group-title/txt
# 分组/报告/搜索）一律「测试频道」。
DISPLAY_GROUP_NAMES = {"日本成人台": "测试频道", "台湾松视台": "测试频道",
                       "测试频道": "测试频道"}


def display_group(group: str) -> str:
    return DISPLAY_GROUP_NAMES.get(group, group)
# 分辨率口径（2026-12-25 池田定版、2026-12-26 修订，两档）：
# 所有分组（含中央/卫视）每台至少保留 5 条线路（不足 5 条出全部）：
# 已证 >=门槛测通优先（中央/卫视 >=1920x1080、其它 >=720p 且
# >=1080p 在前），其次分辨率未知但测通，不足 5 条用次优可用线
# （不可测/可疑/未测，国内源优先）补齐到 5；已证低于门槛与
# dead 线一律去掉，不补位。
STRICT_HD_GROUPS = {"中央", "卫视"}
MIN_RESOLUTION_GROUPS = {
    g: (1920, 1080) if g in STRICT_HD_GROUPS else (1280, 720)
    for g in TARGET_GROUPS
}


def meets_resolution(line: dict, group: str) -> bool:
    """线路是否达该组分辨率门槛：中央/卫视宽高双达 1920x1080；
    其它组 >=720p 按实测高度 >=720（宽度未知/窄画幅不误杀）。"""
    if group in STRICT_HD_GROUPS:
        return (line.get("width") or 0) >= 1920 and (line.get("height") or 0) >= 1080
    return (line.get("height") or 0) >= 720


def strict_resolution_unknown(line: dict) -> bool:
    """中央/卫视分辨率是否未知：宽高未双达 1920x1080，且任一已知维度
    都没有证明低于门槛。任一已知宽 <1920 或高 <1080 即已证低于，去掉；
    只知一维且该维达标、另一维未知，仍算未知可保底。"""
    width = line.get("width") or 0
    height = line.get("height") or 0
    if width >= 1920 and height >= 1080:
        return False
    return not ((0 < width < 1920) or (0 < height < 1080))


MIN_HEIGHT_GROUPS = {g: v[1] for g, v in MIN_RESOLUTION_GROUPS.items()}
UNTESTABLE_SCHEMES = {"udp", "rtp", "rtsp", "rtmp", "mms", "p2p", "p3p", "p4p",
                      "p5p", "p6p", "p7p", "p8p", "p9p", "sop", "tvbus", "mk",
                      "mitv", "zlive", "c38", "sp", "webview", "mybox"}

def decode_text(data: bytes) -> str:
    """订阅文本解码：UTF-8 优先，GBK/Big5 兜底（国内源常见 GBK）。"""
    for enc in ("utf-8-sig", "gb18030", "big5"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "ignore")


def is_mp4_url(url: str) -> bool:
    """mp4 直链（多为电影/轮播点播文件，不是直播流）：2026-12-25 池田
    要求直接过滤、不加入检测、不输出。只认路径以 .mp4 结尾（忽略
    query/fragment/大小写/编码），m3u8 清单与分片不受影响。"""
    try:
        path = urllib.parse.unquote(urllib.parse.urlsplit(url or "").path)
    except Exception:
        return False
    return path.lower().endswith(".mp4")


# 已失效地址（2026-12-26 池田要求过滤）：提取阶段排除、不测活、不输出
BLOCKED_HOSTS = {"194.147.100.152"}


def is_blocked_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlsplit(url or "").hostname or "").lower()
    except Exception:
        return False
    return host in BLOCKED_HOSTS


# 只取电视直播（2026-12-26 池田要求）：平台直播/轮播/歌手MV/影视点播
# VOD 标题型条目一律排除，测试频道只保留成人直播频道本身。
_NON_TV_GROUP_KW = ("平台直播", "轮播", "輪播", "歌手2026", "歌手", "MV",
                    "点播", "點播", "VOD", "影视点播", "影視點播", "视频点播",
                    "短视频", "短視頻", "一起看", "点歌", "點歌", "集锦", "集錦",
                    "HIGHLIGHTS", "HIGHLIGHT")
_NON_TV_NAME_KW = ("轮播", "輪播", "点播", "點播", "点歌台", "點歌台",
                   "加更版", "后花园", "後花園", "精选合集", "精選合集",
                   "集锦", "集錦", "HIGHLIGHTS", "HIGHLIGHT",
                   "1本道", "豆传媒", "豆傳媒", "SWAG ", "SWIC-", "ED Mosaic",
                   "EDEA-", "都市OL", "公共浴場", "公共浴场")
_NON_TV_URL_RE = re.compile(
    r"(?i)((^|/)vod(/|\?|$)|/video/m3u8/20\d\d/\d\d/\d\d/"
    r"|cdn2020\.com|ddyunbo\.com|baoliaopu|reguabao|avbox\.mov"
    r"|iesdouyin\.com/aweme|kwimgs\.com/bs3/video|yximgs\.com/bs3/video"
    r"|newcntv\.qcloudcdn\.com/asp/hls/"
    r"|ottiptv\.cc/(huya|douyu|bili|yy|kugou)|lunbo\.ottiptv\.cc"
    r"|bhytv\.pages\.dev"
    r"|pull[^/]*\.yximgs\.com/gifshow"
    r"|douyincdn\.com/third/stream-|/(huya|douyu|bilibili|kugou)/\d+"
    r"|mgtv\.ottiptv\.cc/(vod|live)/"
    r"|kind=highlights|highlight-media|/api/members/watch/"
    r"|streamable\.com/video/|/video/mp4(?:-mobile)?/)")
_CHANNEL_MARK_RE = re.compile(
    r"(?i)(频道|頻道|电视|電視|卫视|衛視|新闻|新聞|体育|體育|少儿|少兒|"
    r"纪实|紀實|纪录|紀錄|电影|電影|影视|影視|音乐|音樂|财经|財經|生活|"
    r"教育|时尚|時尚|综合|綜合|公共|都市|民生|文旅|农业|農業|戏曲|戲曲|"
    r"购物|購物|娱乐|娛樂|综艺|綜藝|精彩|精采|剧场|劇場|CCTV|CGTN|TV\b|CHANNEL|NEWS|SPORT|MOVIE|CINEMA|MUSIC)")


def is_non_tv_entry(name: str, raw_group: str = "", url: str = "") -> bool:
    """非电视直播条目判定：平台/轮播/歌手MV/点播分组、VOD 地址形态、
    影片标题型台名（带集期/日期/编号、长句无频道标记）。"""
    g = (raw_group or "").strip()
    n = (name or "").strip()
    if any(k.lower() in g.lower() for k in _NON_TV_GROUP_KW):
        # 分组写轮播/MV 但台名本身是电视频道（湖南卫视/MTV音乐）不误杀
        if not _CHANNEL_MARK_RE.search(n):
            return True
    primary_url = (url or "").split("#", 1)[0]
    if _NON_TV_URL_RE.search(primary_url):
        return True
    # 平台中继地址：台名是真电视频道时保留线路，主播/片名条目排除
    if re.search(r"(?i)(huyazhibo\.|douyuu\.pages\.dev"
                 r"|live\.metshop\.top/(huya|yy|douyu)"
                 r"|goodiptv\.club/douyu|45\.192\.97\.170:8880/play/)",
                 primary_url) and not _CHANNEL_MARK_RE.search(n):
        return True
    if any(k.lower() in n.lower() for k in _NON_TV_NAME_KW):
        return True
    if re.fullmatch(r"20\d\d[-/]\d\d[-/]\d\d[ T]\d\d:\d\d(:\d\d)?", n):
        return True
    if re.search(r"(第\d+[期集回话話]|加更|EP\d+\b|精选\d+首|精選\d+首|"
                 r"19\d\d年春晚|20\d\d年春晚)", n):
        return True
    # 番号型点播标题（DLDSS-579 娼婦 …/XJX-0911.约炮…）：标题被空格
    # 切成短段时旧 \S{6,} 漏检，adult2 实测漏 29 条
    if re.match(r"(?i)^[A-Z]{2,}-?\d{3,}[\s.].{4,}", n):
        return True
    if re.search(r"[！？!?:：；;].{6,}", n) and not _CHANNEL_MARK_RE.search(n):
        return True
    # 长中文标题且无频道标记：多为影片/节目单集标题，非频道名
    if len(n) >= 16 and len(re.findall(r"[一-鿿]", n)) >= 12 \
            and not _CHANNEL_MARK_RE.search(n):
        return True
    return False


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
    （台名含逗号此前被 rsplit 截断；属性值含逗号不误切）。
    非标准形态 -1,tvg-id=".." group-title="..",台名（passwd.bond
    myiptv）：时长后逗号后跟属性时，该逗号不是台名分隔，先剥掉。"""
    m = re.match(r"\s*-?\d+(?:\.\d+)?\s*,\s*(?=[\w-]+=(?:\"|'))", rest)
    if m:
        rest = rest[m.end():]
    quote = ""
    for i, ch in enumerate(rest):
        if quote:
            if ch == quote:
                quote = ""
        elif ch in ("\"", "'") and i > 0 and rest[i - 1] == "=":
            quote = ch
        elif ch == ",":
            # Roku fast-channels 非标准形态：属性间也用逗号分隔
            # (-1 tvg-id="..", tvg-name="..", group-title="..",台名)，
            # 逗号后跟属性时不是台名分隔，跳过继续找
            if re.match(r"\s*[\w-]+=(?:\"|')", rest[i + 1:]):
                continue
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


def tvbox_live_urls(text: str) -> list[str]:
    """TVBox 配置 JSON 的 lives[].url 订阅地址（ljlfct01「直播」即此形态，
    本身不是播放列表，指向的 txt/m3u 才是）。非 JSON/无 lives 返回空。"""
    try:
        data = json.loads((text or "").lstrip("\ufeff"))
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    out = []
    for item in data.get("lives") or []:
        if isinstance(item, dict):
            url = str(item.get("url") or "").strip()
            if url.startswith(("http://", "https://")) and url not in out:
                out.append(url)
    return out


# ---------- 分类归一 ----------
_SUFFIX_RE = re.compile(r"[\s\-_·]*(高清|超清|标清|蓝光|HD|FHD|UHD|4K|8K|1080P|720P|HEVC|H\.?265|IPV6|V6)$", re.I)
_BRACKET_RE = re.compile(r"[（(【\[][^）)】\]]*[）)】\]]")


_CCTV_DESC = ("综合", "财经", "综艺", "中文国际", "体育", "电影", "军事", "农业",
              "电视剧", "纪录", "科教", "戏曲", "新闻", "少儿", "音乐", "社会与法",
              "农村", "国防军事", "奥林匹克")


# 繁->简归一表（台名匹配忽略简繁差异：東森新聞=东森新闻、緯來體育=纬来体育；
# 旧表只有 18 字，港澳台繁体台名大批对不上清单/同台拆两台）
_TRAD2SIMP_PAIRS = "視视電电頻频紅红臺台灣湾驚惊艷艳豔艳極极國国際际鳳凤衛卫廣广東东門门綜综藝艺聞闻體体娛娱樂乐蘇苏陝陕遼辽寧宁龍龙劇剧場场兒儿紀纪錄录實实时时財财經经農农戲戏購购鄉乡縣县區区陽阳陰阴雲云貴贵慶庆濟济濱滨瀋沈爾尔烏乌魯鲁齊齐蘭兰銀银漢汉長长瀟潇贛赣閩闽粵粤瓊琼滬沪晉晋鬆松綠绿藍蓝黃黄鐵铁鋼钢礦矿歡欢興兴間间愛爱達达運运动动靂雳鏡镜華华緯纬來来語语內内肅肃镜镜壹壹寰寰宇宇森森時时"
_TRAD2SIMP = str.maketrans({_TRAD2SIMP_PAIRS[i]: _TRAD2SIMP_PAIRS[i + 1]
                            for i in range(0, len(_TRAD2SIMP_PAIRS) - 1, 2)})


_CCTV_STD = {1:"综合",2:"财经",3:"综艺",4:"中文国际",5:"体育",6:"电影",
             7:"国防军事",8:"电视剧",9:"纪录",10:"科教",11:"戏曲",
             12:"社会与法",13:"新闻",14:"少儿",15:"音乐",16:"奥林匹克",
             17:"农业农村"}
_CGTN_STD = {"":"CGTN英语","英语":"CGTN英语","ENGLISH":"CGTN英语",
             "法语":"CGTN法语","FRANCAIS":"CGTN法语","FRANÇAIS":"CGTN法语",
             "西班牙语":"CGTN西班牙语","西语":"CGTN西班牙语","ESPANOL":"CGTN西班牙语",
             "阿拉伯语":"CGTN阿拉伯语","阿语":"CGTN阿拉伯语","ARABIC":"CGTN阿拉伯语",
             "俄语":"CGTN俄语","RUSSIAN":"CGTN俄语",
             "纪录":"CGTN纪录","记录":"CGTN纪录","外语纪录":"CGTN纪录",
             "DOCUMENTARY":"CGTN纪录"}
_CCTV_PAID = ("风云剧场","风云足球","风云音乐","怀旧剧场","第一剧场","高尔夫网球",
              "女性时尚","央视文化精品","文化精品","电视指南","央视台球","兵器科技",
              "卫生健康","发现之旅","老故事","梨园","中国天气","重温经典","世界地理",
              "书画","收藏天下","地理","中学生","老电影","精品","付费","台球")
_SAT_STD = {"上海卫视":"东方卫视","内蒙卫视":"内蒙古卫视","福建海峡卫视":"海峡卫视",
            "农林卫视":"中国农林卫视","福建卫视":"东南卫视"}

def canonical_name(name: str) -> str:
    """中央/卫视标准台名归一（补齐防重复）：变体名统一到标准名，
    非中央卫视台返回空串。"""
    n = unicodedata.normalize("NFKC", name or "").strip().translate(_TRAD2SIMP)
    n = re.sub(r"[（(【\[][^）)】\]]*[）)】\]]", "", n)
    n = re.sub(r"\s+", "", n)
    n = re.sub(r"(?i)(超高清|高清|超清|标清|蓝光|HD|FHD|UHD|1080P|720P|HEVC|H\.?265|IPV6|V6)+$", "", n)
    up = n.upper()
    m = re.fullmatch(r"(?i)CCTV[-_]?(4K|8K)(超高清|频道)?", n)
    if m:
        return f"CCTV-{m.group(1).upper()}"
    m = re.fullmatch(r"(?i)CCTV[-_]?(\d+)(\+)?(.*)", n)
    if m and int(m.group(1)) in _CCTV_STD:
        num, plus, rest = int(m.group(1)), m.group(2) or "", m.group(3) or ""
        rest = re.sub(r"频道$", "", rest)
        if plus:
            return "CCTV-5+ 体育赛事"
        if rest in ("港澳版", "欧洲", "美洲") and num in (1, 4):
            return f"CCTV-{num} {rest}"
        return f"CCTV-{num} {_CCTV_STD[num]}"
    m = re.fullmatch(r"(?i)CG[NT]N[-_]?(.*)", n)
    if m:
        key = re.sub(r"频道$", "", m.group(1) or "").upper()
        if key in _CGTN_STD:
            return _CGTN_STD[key]
    m = re.fullmatch(r"(?i)CETV[-_]?(\d+)(频道|台)?", n) or \
        re.fullmatch(r"中国教育[-_]?(\d+)(频道|台)?", n)
    if m:
        return f"CETV-{m.group(1)}"
    base = re.sub(r"(?i)^(CCTV|CCTB|央视|中央新影)[-_ ]?", "", n)
    base = re.sub(r"频道$", "", base)
    if base in _CCTV_PAID:
        return f"CCTV-{base}"
    if n in _SAT_STD:
        return _SAT_STD[n]
    return ""


def normalize_name(name: str) -> str:
    canon = canonical_name(name)
    if canon:
        return re.sub(r"\s+", "", canon)
    # 繁简同台合并（松視1台=松视1台、彩虹電影=彩虹电影）；NFKC 把
    # 全角字母/数字（ＣＣＴＶ５）折成半角
    name = unicodedata.normalize("NFKC", name or "").translate(_TRAD2SIMP)
    # 只剥分辨率/状态括号（720p/Geo-blocked 等）；国家括号保留，
    # 防 Channel 5 (Ukraine) 与新加坡 Channel 5 误合并
    n = re.sub(r"[（(【\[]([^）)】\]]*)[）)】\]]",
               lambda m: "" if re.fullmatch(
                   r"(?i)\d+p|geo-?blocked|not 24/7|hd|fhd|uhd|4k|8k|ipv6|nsfw"
                   r"|.*年齢制限.*|r1[58]\+?|primehome",
                   m.group(1).strip()) else m.group(1), name or "").strip()
    # 高畫質/高画质是画质标注不是台名（潘朵啦高畫質玩美台=潘朵啦玩美台）
    n = re.sub(r"高[畫画]質|高画质", "", n)
    n = n.strip(")）]】")  # 嵌套括号剥完残留的右括号
    n = re.sub(r"\s+", "", n)
    prev = None
    while prev != n:
        prev = n
        n = _SUFFIX_RE.sub("", n).strip()
        # 蓝光1/高清2 等线路后缀是同一台多线路，不是不同台
        n = re.sub(r"(蓝光|高清|超清|标清|HD|FHD)\d+$", "", n, flags=re.I).strip()
    # CCTV-5 / CCTV5 统一；保留 CCTV5+ 与 CCTV5 的区别
    n = re.sub(r"(?i)^CCTV[-_ ]?(\d+)", r"CCTV\1", n)
    n = re.sub(r"(?i)^CGTN[-_ ]?", "CGTN", n)
    # CCTV13新闻 与 CCTV-13 (720p) 是同一台：剥 CCTV/CGTN 频道描述后缀
    if re.match(r"(?i)^(CCTV|CGTN)", n):
        for desc in sorted(_CCTV_DESC, key=len, reverse=True):
            if n.endswith(desc) and len(n) > len(desc) + 3:
                n = n[: -len(desc)]
                break
    # 大小写与分隔符不敏感（TVB翡翠台=tvb翡翠台、Channel-5=channel 5）：
    # 汉字 upper 无影响，英文段统一大写，分隔符 -_·. 去掉
    n = re.sub(r"[-_·・.]", "", n)
    return n.upper()


_TRAD_SIMP = str.maketrans({
    "頻": "频", "道": "道", "電": "电", "視": "视", "綜": "综", "藝": "艺",
    "聞": "闻", "體": "体", "娛": "娱", "樂": "乐", "衛": "卫", "澳": "澳",
    "門": "门", "灣": "湾", "臺": "台", "國": "国", "際": "际", "華": "华",
    "語": "语", "廣": "广", "東": "东", "蘇": "苏", "陝": "陕", "遼": "辽",
    "寧": "宁", "龍": "龙", "鳳": "凤", "劇": "剧", "場": "场", "兒": "儿",
    "紀": "纪", "錄": "录", "實": "实", "時": "时", "尚": "尚", "財": "财",
    "經": "经", "農": "农", "戲": "戏", "購": "购", "鄉": "乡", "縣": "县",
    "區": "区", "陽": "阳", "陰": "阴", "雲": "云", "貴": "贵", "慶": "庆",
    "濟": "济", "濱": "滨", "瀋": "沈", "哈": "哈", "爾": "尔", "烏": "乌",
    "魯": "鲁", "齊": "齐", "蘭": "兰", "銀": "银", "漢": "汉", "長": "长",
    "瀟": "潇", "湘": "湘", "贛": "赣", "閩": "闽", "粵": "粤", "桂": "桂",
    "瓊": "琼", "滬": "沪", "津": "津", "渝": "渝", "冀": "冀", "晉": "晋",
    "蒙": "蒙", "吉": "吉", "黑": "黑", "皖": "皖", "豫": "豫", "鄂": "鄂",
    "川": "川", "黔": "黔", "滇": "滇", "藏": "藏", "甘": "甘", "青": "青",
    "新": "新", "鬆": "松", "視": "视", "驚": "惊", "艷": "艳", "豔": "艳",
    "極": "极", "限": "限", "朵": "朵", "啦": "啦", "紅": "红", "綠": "绿",
    "藍": "蓝", "黃": "黄", "銀": "银", "鐵": "铁", "鋼": "钢", "礦": "矿",
})
_SATELLITE_FULL = {"上海卫视": "东方卫视", "内蒙卫视": "内蒙古卫视",
                   "广西卫视": "广西卫视", "东南卫视": "东南卫视"}


def display_name(name: str) -> str:
    """台名归一规范：CCTV-1 格式、卫视全称、繁简统一。"""
    canon = canonical_name(name)
    if canon:
        return canon
    n = (name or "").strip().translate(_TRAD_SIMP)
    n = re.sub(r"\s+", " ", n)
    m = re.match(r"(?i)^CCTV[-_ ]?(\d+)(\+)?(?:\s*(.*))?$", n)
    if m:
        desc = (m.group(3) or "").strip()
        # 描述后缀与标准名重复时去掉（CCTV-6 电影频道 -> CCTV-6 电影）
        desc = re.sub(r"频道$", "", desc)
        return f"CCTV-{m.group(1)}{m.group(2) or ''}" + (f" {desc}" if desc else "")
    if n in _SATELLITE_FULL:
        return _SATELLITE_FULL[n]
    return n


_TEST_KW = ("测试频道", "測試頻道", "成人", "18+", "18＋", "18禁", "福利", "adult")
# 台名也查成人关键词（分组写「其他」时成人台名不得泄漏到正常组）；
# 「福利」不查台名（福利彩票类正常台），裸「18」不查（18台类正常台名），
# 「成人教育/成人高考」是正常教育台，例外不归测试频道。
_TEST_NAME_KW = ("测试频道", "測試頻道", "成人", "18+", "18＋", "18禁", "情色", "adult")
_TEST_NAME_EXCEPT = ("成人教育", "成人高考", "成人自考")
# 香港/台湾/澳门分开分组（2026-12-25）：台名专名优先于源分组（TVBS 是
# 台湾台、不得被 TVB 子串带进香港；东森/三立等台湾专名、TVB/翡翠/HOY/
# NOW/RTHK 等香港专名、澳视/莲花等澳门专名，源分组写港澳台也不串组）
_HK_NAME_KW = ("香港", "HONG KONG", "凤凰", "鳳凰", "翡翠", "VIUTV", "VIU TV",
               "HOY", "RTHK", "港台电视", "港台電視", "有线新闻", "有線新聞",
               "有线18", "有線 18", "本港台", "无线新闻", "無線新聞", "无线星河",
               "無線星河", "无线千禧", "無線千禧", "无线功夫", "無線功夫",
               "美亚电影", "美亞電影", "天映", "耀才财经", "星空卫视", "星空衛視",
               "阳光卫视", "陽光衛視", "卫视中文", "衛視中文", "卫视动作", "衛視動作", "NOW新闻", "NOW 新闻", "NOW新聞",
               "NOW财经", "NOW財經", "NOW华剧", "NOW華劇", "NOW星影",
               "NOW爆谷", "NOW直播", "NOW SPORTS", "NOW NEWS", "NOW PRIME",
               "NOW ROCK", "NOW GOLF", "NOW英超", "NOW 英超")
# 明珠单独判（杭州明珠是浙江地方台）；TVB 须不跟 S（TVBS 台湾）
_HK_NAME_RE = re.compile(r"(?i)(?<![A-Z])TVB(?!S)|(?<!杭州)(?<!西湖)明珠|(?<![A-Z])J2(?![0-9A-Z])")
_TW_NAME_KW = ("台湾", "台灣", "TAIWAN", "东森", "東森", "中天", "民视", "民視",
               "三立", "年代", "纬来", "緯來", "八大", "台视", "台視", "华视",
               "華視", "公视", "公視", "中视", "中視", "TVBS", "非凡", "壹电视",
               "壹電視", "壹电影", "壹電影", "镜新闻", "鏡新聞", "寰宇", "爱尔达",
               "愛爾達", "ELTA", "博斯", "靖天", "靖洋", "龙华", "龍華", "龙祥",
               "龍祥", "曼迪", "大爱", "大愛", "DAAI", "人间卫视", "人間衛視",
               "佛卫", "佛衛", "华藏", "華藏", "国兴卫视", "國興衛視", "东风卫视",
               "東風衛視", "客家电视", "客家電視", "原住民", "国会频道", "國會頻道",
               "好消息", "GOOD TV", "唯心", "创世电视", "創世電視", "生命电视",
               "生命電視", "无上师", "無上師", "SUPREME MASTER", "番薯台",
               "高点综合", "高點綜合", "麦卡贝", "麥卡貝", "霹雳", "霹靂",
               "金光布袋", "猪哥亮", "豬哥亮", "大立电视", "大立電視", "ETTODAY",
               "EBC", "CTI", "SET INEWS", "SETI NEWS", "FTV", "TTV", "CTS",
               "GTV", "MOMO", "HAMI", "JET综合", "JET 綜合", "ELEVEN体育",
               "ELEVEN體育", "EYE戏剧", "EYE 戲劇", "EYE旅游", "EYE 旅遊",
               "TITV", "MNEWS", "采昌", "達文西", "达文西", "靖天日本",
               "纬来日本", "緯來日本", "龙华日韩", "龍華日韓", "韩国娱乐台",
               "韓國娛樂台")
_MO_NAME_KW = ("澳门", "澳門", "MACAU", "MACAO", "澳视", "澳視", "澳亚卫视",
               "澳亞衛視", "莲花卫视", "蓮花衛視", "澳门莲花", "澳門蓮花",
               "澳门卫视", "澳門衛視")
# 中文频道判定（其他国家只取中文频道）：明示中文/华语/国语/粤语等，或
# 台名以汉字为主；假名/谚文/西里尔/阿拉伯/泰文等非中文脚本、明示俄语/
# 英语/日语等非中文语言的不是中文频道（RT俄语纪录、DW News 不得靠
# 台名里几个汉字混进中文口径）
_CHINESE_MARK_KW = ("中文", "华语", "華語", "华人", "華人", "国语", "國語",
                    "普通话", "普通話", "粤语", "粵語", "汉语", "漢語",
                    "CHINESE", "MANDARIN", "CANTONESE")
_NON_CHINESE_LANG_KW = ("俄语", "俄語", "英语", "英語", "英文", "日语", "日語",
                        "韩语", "韓語", "法语", "法語", "德语", "德語",
                        "西班牙语", "西班牙語", "阿拉伯语", "阿拉伯語",
                        "泰语", "泰語", "越南语", "越南語", "印地语", "印地語",
                        "RUSSIAN LANGUAGE", "ENGLISH LANGUAGE")
_NON_CHINESE_SCRIPT_RE = re.compile(
    r"[぀-ヿ가-힣Ѐ-ӿ؀-ۿ฀-๿ऀ-ॿঀ-৿]")


def is_chinese_channel(name: str, raw_group: str = "") -> bool:
    probe = f"{name or ''} {raw_group or ''}".upper()
    if any(k.upper() in probe for k in _CHINESE_MARK_KW):
        return True
    if any(k.upper() in probe for k in _NON_CHINESE_LANG_KW):
        return False
    if _NON_CHINESE_SCRIPT_RE.search(name or ""):
        return False
    # 汉字 >=2 视为中文台名（韩国娱乐台/越南坚江频道/探索频道）；单个汉字
    # 或纯英文台名不算（KBS World/NHK World/DW News 归过滤）
    return len(re.findall(r"[一-鿿]", name or "")) >= 2
_GD_KW = ("广东", "廣東", "珠江", "南方卫视", "南方衛視", "大湾区", "大灣區", "深圳", "广州",
          "廣州", "佛山", "东莞", "東莞", "中山", "珠海", "惠州", "汕头", "汕頭", "湛江",
          "江门", "江門", "肇庆", "肇慶", "梅州", "汕尾", "河源", "阳江", "陽江", "清远",
          "清遠", "潮州", "揭阳", "揭陽", "云浮", "雲浮", "茂名", "韶关", "韶關", "岭南", "嶺南")
_FOREIGN_NEWS_KW = ("CNN", "BBC", "FOX NEWS", "FOXNEWS", "NHK", "DW", "FRANCE 24", "FRANCE24",
                    "AL JAZEERA", "ALJAZEERA", "半岛", "半島", "SKY NEWS", "EURONEWS",
                    "BLOOMBERG", "CNBC", "ABC NEWS", "CBS NEWS", "NBC NEWS", "MSNBC",
                    "KBS WORLD", "ARIRANG", "RT NEWS", "CGTN", "国外新闻", "國外新聞",
                    "国际新闻", "國際新聞", "WORLD NEWS")
# CGTN 属中央口径，下方中央判定在国外新闻之前，不会被国外新闻抢走。
_SH_KW = ("上海", "SMG", "炫动", "第一财经", "东方影视", "东方财经", "哈哈少儿")
_JS_KW = ("江苏", "南京", "苏州", "无锡", "常州", "徐州", "南通", "扬州", "盐城",
          "淮安", "连云港", "泰州", "镇江", "宿迁")
_HN_KW = ("湖南", "长沙", "株洲", "湘潭", "衡阳", "邵阳", "岳阳", "常德", "张家界",
          "益阳", "郴州", "永州", "怀化", "娄底", "湘西", "芒果")
_SG_KW = ("新加坡", "SINGAPORE", "MEDIACORP", "SURIA", "VASANTHAM")
# CNA 须独立词（Tacna 含 cna 子串曾误归新加坡）；Channel 5/8/U 须台名主体
# （Channel 5 (Ukraine) 不是新加坡台）；CH5/CH8/CHU 为新加坡台简称。
_SG_RE = re.compile(r"(?i)(?<![A-Za-z])CNA(?![A-Za-z])"
                    r"|^CHANNEL\s*(5|8|U)\s*(\(\d+p\)\s*)?$|^CH(5|8|U)\s*(\(\d+p\)\s*)?$"
                    r"|(?<![0-9A-Za-z])(8频道|U频道|5频道)")
_MY_KW = ("马来西亚", "MALAYSIA", "ASTRO", "NTV7", "8TV", "BERNAMA", "DIDIKTV",
          "AWESOME TV", "SUKE", "ALHIJRAH", "BERITA RTM", "SUKAN RTM")
# 裸 TV1/TV2/TV3/TV9 全球多国同名（TV3 Algeria、TV9 Bangla 曾误归马来西亚），
# 只认带 Malaysia/马来西亚上下文的（_MY_KW 已覆盖）与 RTM 独立词。
_MY_RE = re.compile(r"(?i)(?<![A-Za-z])RTM(?![A-Za-z])")
# 日本成人台（18+，单独分组）：只认日本成人 CS/成人向专名，或「日本/Japan +
# 成人/Adult/NSFW」上下文；裸 NSFW/Adult 不认（TV Asahi (NSFW) 是普通台、
# 国外成人台不进本组、归泛成人测试频道同样显示）。
_JP_ADULT_KW = ("v paradise", "vパラダイス", "パラダイスtv", "パラダイス tv",
                "paradise tv", "pigoo", "ピゴー",
                "playboy channel japan", "プレイボーイチャンネル", "プレイボーイ チャンネル",
                "レインボーチャンネル", "rainbow channel japan",
                "ミッドナイト・ブルー", "ミッドナイトブルー", "midnight blue japan",
                "クイーンビー", "queen bee japan",
                "ピンクチェリー", "pink cherry japan",
                "おとなの歓楽街", "men’s neco", "men's neco", "mens neco",
                "セクシーエンタメ", "刺激ストロング", "アイドル・グラビア",
                "アイドルグラビア", "日本成人", "japanese adult", "japan adult")


def _is_japanese_adult(name: str, raw_group: str = "") -> bool:
    probe = f"{name or ''} {raw_group or ''}".lower()
    compact = re.sub(r"\s+", "", probe)
    # 刺激ストロングSPORTS 是体育变体，不是成人台
    if "刺激ストロングsports" in compact or "刺激ストロング sport" in probe:
        probe = probe.replace("刺激ストロング", "")
        compact = compact.replace("刺激ストロング", "")
    if any(k in probe or re.sub(r"\s+", "", k) in compact for k in _JP_ADULT_KW):
        return True
    # 日本上下文只认台名：源分组写 Japan 时 TV Asahi (NSFW) 这类普通台
    # 会被组名带进成人组（2026-12-24 atsushi444/JapanTV 源实证）
    japan_ctx = any(k in (name or "").lower() for k in ("日本", "japan", "japanese"))
    adult_ctx = any(k in probe for k in ("成人", "adult", "nsfw", "xxx", "18+",
                                         "18禁", "アダルト", "おとな", "情色"))
    return japan_ctx and adult_ctx


# 台湾松视系列台（18+，列为测试频道）：松视/松視1-4台及同系列彩虹台/E/K/电影、
# 潘朵啦/潘朵拉频道/玩美/完美/粉红、惊艳台、香蕉台、极限电影（含繁体
# 彩虹頻道/彩虹電影/潘朵拉頻道/驚艷台/驚豔台/潘朵拉粉紅/極限電影/彩虹K頻道）。
# 欧美版是国外成人台冒名、松视天美是另一系列，均不进本组；
# 松潘/松阳等地方台不误伤（只认松视/松視）。
_TW_SONGSHI_KW = ("松视", "松視", "彩虹台", "彩虹频道", "彩虹頻道",
                  "彩虹e", "彩虹k", "彩虹电影", "彩虹電影",
                  "潘朵啦", "潘朵拉", "潘多拉玩美", "潘多拉完美", "潘多拉粉红",
                  "潘多拉粉紅", "潘朵拉粉红", "潘朵拉粉紅",
                  "惊艳台", "驚艷台", "驚豔台", "惊艳频道", "驚艷頻道", "驚豔頻道",
                  "惊艳成人", "驚艷成人", "驚豔成人", "香蕉台", "香蕉频道", "香蕉頻道",
                  "极限电影", "極限電影", "極限电影", "极限電影")
_TW_SONGSHI_EXCEPT = ("欧美", "歐美", "天美")


def _is_taiwan_songshi(name: str, raw_group: str = "") -> bool:
    nl = (name or "").lower()
    if any(k in nl for k in _TW_SONGSHI_EXCEPT):
        return False
    return any(k in nl for k in _TW_SONGSHI_KW)


_SPORT_KW = ("体育", "體育", "SPORT", "ESPN", "足球", "篮球", "籃球", "高尔夫",
             "赛车", "賽車", "搏击", "武术", "武術", "钓鱼", "釣魚", "五星体育",
             "劲爆", "勁爆", "乒乓", "羽毛球", "网球", "網球", "F1", "NBA", "世界杯")
_MOVIE_KW = ("电影", "電影", "影院", "剧场", "劇場", "电视剧", "電視劇", "影视",
             "影視", "HBO", "CINEMAX", "星空电影", "华语电影", "華語電影")
_KIDS_KW = ("少儿", "少兒", "儿童", "兒童", "卡通", "动漫", "動漫", "动画", "動畫",
            "优漫", "優漫", "金鹰卡通", "金鷹卡通", "BABY", "KIDS")
_DOC_KW = ("纪实", "紀實", "纪录", "紀錄", "探索", "DISCOVERY", "国家地理",
           "國家地理", "NAT GEO", "NATIONAL GEOGRAPHIC", "BBC EARTH",
           "LOVE NATURE", "ANIMAL PLANET", "SMITHSONIAN", "CURIOSITY",
           "DOCUBOX", "HISTORY", "动物世界", "動物世界", "动物星球", "動物星球",
           "历史频道", "歷史頻道", "求索", "凤凰纪实", "鳳凰紀實")
_ENT_KW = ("娱乐", "娛樂", "综艺", "綜藝", "文娱", "文娛", "华娱", "華娛",
           "ENTERTAINMENT", "星卫娱乐", "星衛娛樂")
_FASHION_KW = ("时尚", "時尚", "时装", "時裝", "潮流", "美妆", "美妝",
               "FASHION", "VOGUE", "ELLE TV", "GLAMOUR", "BAZAAR", "LUXE TV")
_MUSIC_KW = ("音乐", "音樂", "MTV", "MV频道", "MV頻道", "音乐之声", "音樂之聲")
_NEWS_KW = ("新闻", "新聞", "资讯", "資訊", "NEWS", "INEWS")
_FIN_KW = ("财经", "財經", "证券", "證券", "股票", "期货", "期貨", "金融",
           "股市", "CNBC", "BLOOMBERG", "第一财经", "第一財經")
_LIFE_KW = ("生活", "购物", "購物", "家居", "美食", "旅游", "旅遊", "时尚", "時尚",
            "健康", "养生", "養生", "棋牌", "戏曲", "戲曲", "文化", "佛教", "宗教",
            "农业", "農業", "农村", "農村", "乡村", "鄉村")
_EDU_KW = ("教育", "科教", "课堂", "課堂", "CETV", "读书", "讀書", "考试", "考試")
_LOCAL_KW = ("北京", "天津", "河北", "山西", "内蒙古", "內蒙古", "内蒙", "內蒙",
             "乌兰察布", "烏蘭察布", "乌海", "烏海", "呼伦贝尔", "呼倫貝爾",
             "通辽", "通遼", "鄂尔多斯", "鄂爾多斯", "锡林郭勒", "錫林郭勒",
             "阿拉善", "辽宁", "遼寧",
             "吉林", "黑龙江", "黑龍江", "安徽", "福建", "江西", "山东", "山東",
             "河南", "湖北", "广西", "廣西", "海南", "四川", "贵州", "貴州",
             "云南", "雲南", "西藏", "陕西", "陝西", "甘肃", "甘肅", "青海",
             "宁夏", "寧夏", "新疆", "XINJIANG", "重庆", "重慶", "浙江", "杭州", "地方频道",
             "海口", "石家庄", "龍游", "龙游", "清河", "太原", "呼和浩特", "沈阳",
             "長春", "长春", "哈尔滨", "合肥", "福州", "南昌", "济南", "郑州",
             "武汉", "南宁", "成都", "贵阳", "昆明", "拉萨", "西安", "兰州",
             "西宁", "银川", "乌鲁木齐",
             "地方頻道", "省台", "市台", "县台", "縣台")
# 国家地区判定（台名+源分组）两遍：先明示国名/城市（ABC News Australia
# 是澳大利亚台、不得被 ABC 品牌带进美国；Channel 5 (Ukraine) 同理），
# 再代表台品牌（BBC/CNN/HBO/Disney 等源分组写台湾也不串组）。
# 印度尼西亚在印度之前；短拉丁词按词边界匹配防子串误伤。
_COUNTRY_EXPLICIT_KW = [
    ("新加坡频道", ("新加坡", "SINGAPORE")),
    ("马来西亚频道", ("马来西亚", "馬來西亞", "MALAYSIA", "MALAYSIAN")),
    ("美国频道", ("美国", "美國", "USA", "UNITED STATES", "AMERICA", "AMERICAN")),
    ("英国频道", ("英国", "英國", "UNITED KINGDOM", "BRITAIN", "BRITISH",
                  "ENGLAND", "SCOTLAND", "WALES", "LONDON")),
    ("日本频道", ("日本", "JAPAN", "JAPANESE", "TOKYO", "OSAKA")),
    ("韩国频道", ("韩国", "韓國", "KOREA", "KOREAN", "SEOUL", "ARIRANG")),
    ("泰国频道", ("泰国", "泰國", "THAILAND", "BANGKOK")),
    ("越南频道", ("越南", "VIETNAM", "VIETNAMESE")),
    ("印度尼西亚频道", ("印度尼西亚", "印度尼西亞", "印尼", "INDONESIA",
                        "INDONESIAN", "JAKARTA")),
    ("菲律宾频道", ("菲律宾", "菲律賓", "PHILIPPINES", "FILIPINO", "MANILA")),
    ("印度频道", ("印度", "INDIA", "HINDI", "DELHI", "MUMBAI")),
    ("巴基斯坦频道", ("巴基斯坦", "PAKISTAN", "PAKISTANI")),
    ("孟加拉频道", ("孟加拉", "BANGLADESH", "BANGLA", "DHAKA")),
    ("缅甸频道", ("缅甸", "緬甸", "MYANMAR", "BURMA")),
    ("柬埔寨频道", ("柬埔寨", "CAMBODIA", "KHMER")),
    ("蒙古频道", ("蒙古国", "蒙古國", "MONGOLIA", "MONGOLIAN", "ULAANBAATAR")),
    ("加拿大频道", ("加拿大", "CANADA", "CANADIAN", "TORONTO")),
    ("墨西哥频道", ("墨西哥", "MEXICO", "MEXICAN")),
    ("巴西频道", ("巴西", "BRAZIL", "BRASIL", "BRAZILIAN")),
    ("阿根廷频道", ("阿根廷", "ARGENTINA", "ARGENTINE")),
    ("法国频道", ("法国", "法國", "FRANCE", "FRENCH", "PARIS")),
    ("德国频道", ("德国", "德國", "GERMANY", "GERMAN", "BERLIN")),
    ("意大利频道", ("意大利", "ITALY", "ITALIAN")),
    ("西班牙频道", ("西班牙", "SPAIN", "SPANISH", "MADRID")),
    ("葡萄牙频道", ("葡萄牙", "PORTUGAL", "PORTUGUESE", "LISBON")),
    ("荷兰频道", ("荷兰", "荷蘭", "NETHERLANDS", "HOLLAND", "DUTCH", "AMSTERDAM")),
    ("波兰频道", ("波兰", "波蘭", "POLAND", "POLISH", "WARSAW")),
    ("俄罗斯频道", ("俄罗斯", "俄羅斯", "RUSSIA", "RUSSIAN", "MOSCOW")),
    ("乌克兰频道", ("乌克兰", "烏克蘭", "UKRAINE", "UKRAINIAN", "KYIV", "KIEV")),
    ("土耳其频道", ("土耳其", "TURKEY", "TURKISH", "TURKIYE", "ISTANBUL")),
    ("澳大利亚频道", ("澳大利亚", "澳大利亞", "澳洲", "AUSTRALIA",
                      "AUSTRALIAN", "SYDNEY")),
    ("新西兰频道", ("新西兰", "新西蘭", "NEW ZEALAND", "AUCKLAND")),
    ("南非频道", ("南非", "SOUTH AFRICA", "SOUTH AFRICAN")),
    ("埃及频道", ("埃及", "EGYPT", "EGYPTIAN", "CAIRO")),
    ("沙特频道", ("沙特", "SAUDI", "RIYADH")),
    ("阿联酋频道", ("阿联酋", "阿聯酋", "EMIRATES", "DUBAI", "ABU DHABI")),
    ("卡塔尔频道", ("卡塔尔", "卡塔爾", "QATAR")),
    ("以色列频道", ("以色列", "ISRAEL", "ISRAELI", "JERUSALEM")),
    ("伊朗频道", ("伊朗", "IRAN", "IRANIAN", "TEHRAN", "PERSIANA")),
    ("巴林频道", ("巴林", "BAHRAIN")),
    ("阿尔及利亚频道", ("阿尔及利亚", "阿爾及利亞", "ALGERIA", "ALGERIAN")),
    ("摩洛哥频道", ("摩洛哥", "MOROCCO", "MOROCCAN", "ARRYADIA")),
    ("罗马尼亚频道", ("罗马尼亚", "羅馬尼亞", "ROMANIA", "ROMANIAN")),
]
_COUNTRY_BRAND_KW = [
    ("新加坡频道", ("MEDIACORP", "CHANNEL NEWSASIA")),
    ("马来西亚频道", ("ASTRO", "BERNAMA", "NTV7")),
    ("美国频道", ("CNN", "FOX NEWS", "FOXNEWS", "ABC NEWS", "CBS NEWS",
                  "CBS SPORTS", "NBC NEWS", "MSNBC", "BLOOMBERG", "CNBC",
                  "ESPN", "HBO", "CINEMAX", "DISCOVERY",
                  "NATIONAL GEOGRAPHIC", "NAT GEO", "DISNEY", "NICKELODEON",
                  "NICK JR", "NICKTOONS", "PARAMOUNT", "HALLMARK", "HGTV",
                  "FOOD NETWORK", "TRAVEL CHANNEL", "ANIMAL PLANET",
                  "CARTOON NETWORK", "BOOMERANG", "LIFETIME", "MTV",
                  "DREAMWORKS", "AMC")),
    ("英国频道", ("BBC", "CBEEBIES", "SKY NEWS", "SKY SPORTS", "DAZN", "ITV")),
    ("日本频道", ("NHK", "テレビ", "放送", "TV ASAHI", "ASAHI TV", "FUJI TV",
                  "NIPPON TV", "TOKYO MX", "AT-X")),
    ("韩国频道", ("KBS", "ARIRANG", "JTBC", "MBN", "TVN", "MNET", "EBS", "CGN")),
    ("泰国频道", ("THAI PBS",)),
    ("越南频道", ("VTV",)),
    ("印度频道", ("DOORDARSHAN", "ASIANET", "BOLLYWOOD", "PITAARA",
                  "GOLDMINES", "DANGAL")),
    ("巴基斯坦频道", ("PTV",)),
    ("加拿大频道", ("CBC", "KARTOON")),
    ("法国频道", ("FRANCE 24", "EURONEWS", "TV5MONDE", "MEZZO", "TRACE")),
    ("德国频道", ("DW", "KIKA", "ZDF")),
    ("意大利频道", ("RAI",)),
    ("俄罗斯频道", ("RT NEWS", "RT DOC", "RUSSIA 24", "RODNOE")),
    ("土耳其频道", ("MINIKA", "TRT")),
    ("南非频道", ("SABC",)),
    ("卡塔尔频道", ("AL JAZEERA", "ALJAZEERA", "BEIN", "半岛电视台", "半島電視台")),
]


def _kw_hit(kws, probe_upper: str) -> bool:
    for k in kws:
        ku = k.upper()
        if ku.isascii() and len(ku) <= 3:
            if re.search(r"(?<![A-Z])" + re.escape(ku) + r"(?![A-Z])",
                         probe_upper):
                return True
        elif ku in probe_upper:
            return True
    return False


def _country_group(name: str, probe_upper: str) -> str:
    # 日文假名/韩文谚文台名直接判定（JP/KR 源台名常无英文国名）
    if re.search(r"[぀-ヿ]", name or ""):
        return "日本频道"
    if re.search(r"[가-힣]", name or ""):
        return "韩国频道"
    for table in (_COUNTRY_EXPLICIT_KW, _COUNTRY_BRAND_KW):
        for grp, kws in table:
            if _kw_hit(kws, probe_upper):
                return grp
    return ""


_PLATFORM_KW = ("虎牙", "斗鱼", "鬥魚", "B站", "哔哩", "嗶哩", "BILIBILI", "抖音",
                "快手", "TWITCH", "TIKTOK", "酷狗", "来疯", "來瘋", "百战",
                "百戰", "平台直播", "一起看", "YY直播", "YY轮播", "YY輪播")
_ROTATE_KW = ("轮播", "輪播", "经典电视剧", "經典電視劇", "影视轮播", "影視輪播")


def classify(name: str, raw_group: str = "") -> str:
    """分类归一（2026-12-25 口径）：香港/台湾/澳门分开分组；国外频道只取
    新加坡/马来西亚/美国/英国全取，其他国家只取中文频道，非中文归内部
    FILTERED_GROUP 不输出；所有成人直播频道归并「测试频道」排最后。

    判定顺序：日本成人台/台湾松视台 > 测试 > 广东地方 > 4K > 新加坡 >
    马来西亚 > 港/台/澳台名专名 > 卫视(台名带卫视) > 中央 > 国家地区
    （四国全取/其他国家中文才留）> 港/台/澳源分组 > 体育 > 上海/江苏/
    湖南地方 > 平台直播 > 轮播 > 中文主题组（少儿/纪实/影视/音乐/财经/
    教育/生活/地方/新闻，非中文主题台过滤）> 国际其他（只留中文）。
    广东卫视/深圳卫视归广东地方；东方/江苏/湖南卫视不归地方、留卫视组；
    4K 在中央之前：CCTV-4K 归 4K频道；CNA 归新加坡频道；BBC 归英国、
    CNN/HBO/Disney 归美国，源分组写台湾也不串组。
    """
    g = (raw_group or "").strip()
    gl = g.lower()
    nl = (name or "").lower()
    if is_non_tv_entry(name, g):
        return FILTERED_GROUP
    name_hit = any(k in nl for k in _TEST_NAME_KW) and not (
        any(x in nl for x in _TEST_NAME_EXCEPT)
        and not any(k in nl for k in ("18+", "18＋", "18禁", "情色", "adult", "测试频道", "測試頻道")))
    if _is_japanese_adult(name, g):
        return "日本成人台"
    if _is_taiwan_songshi(name, g):
        return "台湾松视台"
    # 松视欧美版/天美同属成人直播，归并测试频道显示
    if any(k in nl for k in _TW_SONGSHI_EXCEPT) and any(
            k in nl for k in ("松视", "松視", "彩虹", "潘朵", "潘多", "香蕉", "惊艳", "驚")):
        return "测试频道"
    # 非成人画质测试/演示台归4K频道组（池田 2026-12-27 澄清：与成人
    # 测试频道分开）；带成人关键词的仍归测试频道
    if not any(k in nl for k in ("成人", "18+", "18＋", "18禁", "情色", "adult")) \
            and any(k in nl for k in (
            "画质测试", "畫質測試", "演示频道", "演示頻道", "演示台", "测试卡",
            "測試卡", "4k测试", "4k測試", "uhd演示", "hdr演示", "demo channel",
            "test pattern", "画质演示", "畫質演示")):
        return "4K频道"
    if any(k.lower() in gl for k in _TEST_KW) or name_hit:
        return "测试频道"
    probe = f"{name} {g}".upper()
    name_upper = (name or "").upper()
    if canonical_name(name).startswith(("CCTV-", "CGTN", "CETV-")):
        return "4K频道" if canonical_name(name) in ("CCTV-4K", "CCTV-8K") else "中央"
    if re.sub(r"\s+", "", name or "") in ("广东卫视", "深圳卫视", "廣東衛視"):
        return "卫视"
    chinese = is_chinese_channel(name, g)
    if any(k.upper() in probe for k in _GD_KW):
        return "广东地方频道"
    if "4K" in probe or "UHD" in probe:
        return "4K频道"
    # 新加坡/马来西亚专名在港台澳之前（Astro 华语台源分组常写台湾，实为马来西亚）
    if any(k.upper() in probe for k in _SG_KW) or _SG_RE.search(name or ""):
        return "新加坡频道"
    if any(k.upper() in probe for k in _MY_KW) or _MY_RE.search(name or ""):
        return "马来西亚频道"
    # 港/台/澳台名专名（澳门 > 台湾 > 香港：TVBS 台湾先于 TVB 香港子串）
    if any(k.upper() in name_upper for k in _MO_NAME_KW):
        return "澳门频道"
    if any(k.upper() in name_upper for k in _TW_NAME_KW):
        return "台湾频道"
    if any(k.upper() in name_upper for k in _HK_NAME_KW) or _HK_NAME_RE.search(name or ""):
        return "香港频道"
    # 台名带卫视一律卫视组，在中央之前：源分组「央视卫视」曾把湖南/东方卫视
    # 误归中央。广东/深圳/凤凰/澳亚/人间等卫视已在上方归位；东方/江苏/湖南
    # 卫视不归地方。
    if "卫视" in (name or "") or "衛視" in (name or ""):
        return "卫视"
    if "CHC" in name_upper or "世界地理" in (name or ""):
        return "影视频道" if "CHC" in name_upper else "纪实频道"
    if "SKYNEWS" in name_upper.replace(" ", "") or "SKY NEWS" in name_upper:
        return "英国频道"
    if "半岛" in (name or "") or "半島" in (name or ""):
        return "卡塔尔频道"
    if any(k in name_upper for k in ("CCTV", "CGTN", "CETV", "央视", "中央新影")):
        return "中央"
    # 英文时尚品牌优先于国家判定：Fashion TV India/Paris/Japan 等
    # 地区版是时尚台，不得被国名带进印度/法国/日本组
    if any(k in name_upper for k in ("FASHION", "VOGUE", "ELLE TV",
                                     "GLAMOUR", "BAZAAR")):
        return "时尚频道"
    # 去地方组守卫：沪粤苏湘以外地方台借纪实/娱乐/时尚/新闻/财经主题词
    # 也不收录（海口生活娱乐/石家庄文化娱乐/吉林纪录片等）
    if any(k.upper() in probe for k in _LOCAL_KW) and not any(
            k.upper() in probe for k in _GD_KW + _SH_KW + _JS_KW + _HN_KW) and any(
            k.upper() in probe for k in _DOC_KW + _ENT_KW + _FASHION_KW
            + _NEWS_KW + _FIN_KW):
        return FILTERED_GROUP
    # 探索/纪实品牌优先于国家判定：Discovery/国家地理/动物星球/BBC Earth
    # 归纪实频道多列出来，不再埋进美国/英国组（池田 2026-12-27 点名探索少）
    if any(k.upper() in probe for k in _DOC_KW):
        return "纪实频道"
    # 娱乐/综艺台归娱乐频道组多列出来（娱乐新闻仍归新闻组，见下方例外）
    if "娱乐新闻" not in (name or "") and "娛樂新聞" not in (name or "") and \
            any(k.upper() in probe for k in _ENT_KW):
        return "娱乐频道"
    # 新闻/财经台归对应组多列出来（池田 2026-12-27）；沪粤苏湘以外
    # 地方新闻/财经台仍不收录（去地方组口径）
    _kept_local = any(k.upper() in probe for k in _GD_KW + _SH_KW + _JS_KW + _HN_KW)
    # 沪粤苏湘地方新闻台留地方组（上海新闻综合/南京新闻综合），不挪新闻组
    _kept_local_news = _kept_local and any(k in (name or "") for k in (
        "上海", "广州", "深圳", "南京", "苏州", "长沙", "湖南", "江苏", "广东"))
    if any(k.upper() in probe for k in _FIN_KW) and not _kept_local_news:
        if any(k.upper() in probe for k in _LOCAL_KW) and not _kept_local \
                and "第一财经" not in (name or "") and "第一財經" not in (name or ""):
            return FILTERED_GROUP
        return "财经频道"
    if any(k.upper() in probe for k in _NEWS_KW) and not _kept_local_news \
            and not (any(k in g for k in ("国外", "國外", "海外"))
                     and not any(k.upper() in name_upper for k in _NEWS_KW)):
        if any(k.upper() in probe for k in _LOCAL_KW) and not _kept_local:
            return FILTERED_GROUP
        return "新闻频道"
    # 国家地区：新加坡/马来西亚/美国/英国全取，其他国家只取中文频道
    country = _country_group(name, probe)
    if country:
        return country  # 全分类：所有国家地区全取，不分中文/非中文
    # 港/台/澳源分组明示（台名无专名时按源分组分开；泛「港澳台」分组
    # 残余多为台湾有线台单，归台湾频道，不再保留港澳台合组）
    if any(k in g for k in ("澳门", "澳門")) or "MACAU" in g.upper() or "MACAO" in g.upper():
        return "澳门频道"
    if any(k in g for k in ("台湾", "台灣")) or "TAIWAN" in g.upper():
        return "台湾频道"
    if "香港" in g or "HONG KONG" in g.upper():
        return "香港频道"
    if any(k in g for k in ("港澳台", "港澳臺", "港澳", "港台")):
        return "台湾频道"
    # 源分组明示国外/国际但判定不出国家：只留中文归国际其他，非中文过滤，
    # 不落中文新闻/影视组
    if any(k in g for k in ("国外", "國外", "国际", "國際", "海外")):
        return "国际其他"
    if any(k.upper() in probe for k in _SPORT_KW):
        # 中文体育台留体育组；国外非中文体育台（BeIN 等已在国家判定过滤，
        # 无国别英文体育台）不进中文组
        return "体育频道"
    if any(k.upper() in probe for k in _SH_KW):
        return "上海地方频道"
    if any(k.upper() in probe for k in _JS_KW):
        return "江苏地方频道"
    if any(k.upper() in probe for k in _HN_KW):
        return "湖南地方频道"
    if "卫视" in probe or "衛視" in probe:
        return "卫视"
    # 平台直播/轮播整源同类不按中文过滤（主播名/片名形态各异）；
    # 其余中文主题组只留中文台，国外非中文台（Asianet/KiKA/Minika 等
    # 已在国家判定过滤，无国别英文台）不混进少儿/影视/纪实等中文组
    if any(k.upper() in probe for k in _PLATFORM_KW + _ROTATE_KW):
        return FILTERED_GROUP
    if any(k.upper() in probe for k in _FASHION_KW):
        return "时尚频道"
    for kw, grp in ((_KIDS_KW, "少儿频道"), (_DOC_KW, "纪实频道"),
                    (_MOVIE_KW, "影视频道"), (_MUSIC_KW, "音乐频道"),
                    (_FIN_KW, "财经频道"), (_EDU_KW, "教育频道"),
                    (_LIFE_KW, "生活频道")):
        if any(k.upper() in probe for k in kw):
            return grp
    # 去掉地方频道组（池田 2026-12-27）：上海/广东/江苏/湖南地方已在
    # 上方保留，其它地方台不收录（四川新闻/杭州明珠等直接过滤）
    if any(k.upper() in probe for k in _LOCAL_KW):
        return FILTERED_GROUP
    if any(k.upper() in probe for k in _NEWS_KW):
        return "新闻频道"
    # 源分组直接写了分类名时兜底认领（国外非中文不借分组名混入）
    for known in TARGET_GROUPS:
        if known in g:
            return known
    # 无法判定：只留中文归国际其他，英文无名台按国外非中文过滤
    return "国际其他"



# ---------- 频道列表模板（只按列表提取 + alias 重叠路线合并） ----------
# 2026-12-25 池田上传 channels.txt（分组频道名单）+ alias.txt（主名,别名…，
# 别名可 re: 正则）：只提取列表内的频道，列表外一律不进、不测活；源台名
# 与列表名重叠（别名/正则命中某列表频道）时，其路线添加到该列表频道
# 名下。列表内已有的变体名各自保留（列表明确列了就不擅自并台），别名
# 只补列表外变体；同一别名指向多个列表频道视为歧义，不猜、不合并。
GATED_GROUPS = {"中央", "卫视", "广东地方频道", "上海地方频道", "江苏地方频道", "湖南地方频道"}

# 测试/音乐/时尚/纪实放宽清单门控（2026-12-26）：成人直播源台名与清单名
# 对不上，按清单精确匹配会整批挡掉致测试频道 0 台；音乐/时尚/纪实同口径。
# 这几组不按清单台名匹配：整源强制该组、或分类判定为该组的电视直播
# 条目直接收录归对应组（测试频道最后）；MV/点播标题/VOD 地址仍由
# is_non_tv_entry 过滤，只留直播频道本身。其它分组清单口径不变。
TEST_GROUPS = {"测试频道", "日本成人台", "台湾松视台"}
RELAXED_GROUPS = TEST_GROUPS | {"音乐频道", "时尚频道", "纪实频道", "娱乐频道",
                               "新闻频道", "财经频道"}


def relaxed_live_group(name: str, raw_group: str = "", url: str = "",
                       force_group: str = "") -> str | None:
    """放宽门控条目应归的组；非放宽组/非电视直播返回 None。"""
    if is_non_tv_entry(name, raw_group, url):
        return None
    group = classify(name, raw_group)
    if group in RELAXED_GROUPS:
        return group
    if force_group in RELAXED_GROUPS:
        return force_group
    return None


def is_adult_live_entry(name: str, raw_group: str = "", url: str = "",
                        force_group: str = "") -> bool:
    return relaxed_live_group(name, raw_group, url, force_group) in TEST_GROUPS

class ChannelTemplate:
    hybrid = False  # True: 中央/卫视/地方按清单门控，其它分组全分类
    def __init__(self, list_text: str, alias_text: str = ""):
        self.entries: dict[str, tuple[str, str]] = {}  # norm -> (name, group)
        self.groups: list[str] = []
        cur = ""
        for ln in (list_text or "").splitlines():
            ln = ln.strip().strip("\ufeff")
            if not ln or ln.startswith("#"):
                continue
            m = re.match(r"【(.+?)】", ln)
            if m:
                cur = m.group(1).strip()
                if cur not in self.groups:
                    self.groups.append(cur)
                continue
            if cur:
                self.entries.setdefault(normalize_name(ln) or ln, (ln, cur))
        self._alias: dict[str, tuple[str, str] | None] = {}
        self._alias_exact: dict[str, tuple[str, str] | None] = {}
        self._regex: list[tuple[re.Pattern, tuple[str, str]]] = []
        for ln in (alias_text or "").splitlines():
            ln = ln.strip()
            if not ln or ln.startswith("#") or "," not in ln:
                continue
            main, rest = ln.split(",", 1)
            main = main.strip()
            target = self.entries.get(normalize_name(main) or main)
            aliases = []
            # re: 正则以 $ 结尾、其后逗号分隔（正则内可含逗号）
            while rest.startswith("re:"):
                m = re.match(r"re:(.+?\$)(?:,(.*))?$", rest, re.S)
                if not m:
                    break
                aliases.append("re:" + m.group(1))
                rest = m.group(2) or ""
            aliases += [a.strip() for a in rest.split(",") if a.strip()]
            if target is None:
                # 主名不在列表：若某个别名正是列表频道，则整行别名归该频道
                hits = {self.entries[normalize_name(a)] for a in aliases
                        if not a.startswith("re:")
                        and normalize_name(a) in self.entries}
                if len(hits) == 1:
                    target = hits.pop()
                else:
                    continue
            for a in aliases + [main]:
                if a.startswith("re:"):
                    try:
                        self._regex.append((re.compile(a[3:]), target))
                    except re.error:
                        continue
                else:
                    k = normalize_name(a) or a
                    if k in self.entries:
                        continue  # 列表内变体保留自身，不被别名吞并
                    prev = self._alias.get(k, target)
                    self._alias[k] = prev if prev == target else None
                    ek = re.sub(r"\s+", "", a).upper()
                    prev = self._alias_exact.get(ek, target)
                    self._alias_exact[ek] = prev if prev == target else None
        self._cache: dict[str, tuple[str, str] | None] = {}

    def resolve(self, name: str) -> tuple[str, str] | None:
        """源台名 -> (列表频道名, 列表分组)；列表外且别名无命中返回 None。"""
        if name in self._cache:
            return self._cache[name]
        hit = self.entries.get(normalize_name(name) or name)
        if hit is None:
            hit = self._alias_exact.get(re.sub(r"\s+", "", name or "").upper())
        if hit is None:
            hit = self._alias.get(normalize_name(name) or name)
        if hit is None:
            hits = {t for rx, t in self._regex if rx.search(name or "")}
            hit = hits.pop() if len(hits) == 1 else None
        self._cache[name] = hit
        return hit


# ---------- 频道库合并 ----------
def merge_channels(sources: list[dict], raw_by_source: dict[str, list[RawChannel]],
                   prev_lines: dict[str, dict], template=None) -> list[dict]:
    """同台多线路合并。prev_lines: url -> 上轮测活记录（保留历史）。"""
    channels: dict[str, dict] = {}
    for src in sources:
        if not src.get("enabled", True):
            continue
        for rc in raw_by_source.get(src["id"], []):
            if not rc.url or is_mp4_url(rc.url) or is_blocked_url(rc.url) \
                    or is_non_tv_entry(rc.name, rc.group, rc.url) \
                    or (template is None and (src.get("force_group") or "") in (
                        "平台直播", "轮播频道", "歌手2026")):
                continue
            # 去掉地方频道组：清单地方台整组不收录，娱乐/纪实/时尚放宽
            # 也不得把其它地方台带进来（沪粤苏湘地方清单组不受影响）
            if template is not None:
                _hit = template.resolve(rc.name)
                if _hit is not None and _hit[1] == "地方频道":
                    continue
            relaxed = relaxed_live_group(rc.name, rc.group, rc.url,
                                         src.get("force_group") or "")
            relaxed_hit = template.resolve(rc.name) \
                if template is not None and relaxed else None
            if template is not None and not relaxed:
                # 只按列表提取：列表外且别名无命中不进；命中则路线归
                # 列表频道、分组按列表（不被源分组/强制分类改组）。
                # hybrid（中央/卫视/地方清单）：清单外但属门控分组不进，
                # 其它分组走下方全分类。
                # 测试/音乐/时尚/纪实例外（relaxed）：不按清单台名门控，落到下方
                # 合并归对应组；命中清单时借清单名作合并键防同台拆两台。
                hit = template.resolve(rc.name)
                if hit is None:
                    if getattr(template, "hybrid", False) and \
                            classify(rc.name, rc.group) not in GATED_GROUPS:
                        pass  # 落到下方全分类合并
                    else:
                        continue
                else:
                    key = normalize_name(hit[0]) or hit[0]
                    group = hit[1]
                    ch = channels.get(key)
                    if ch is None:
                        ch = {"key": key, "name": display_name(hit[0]), "group": group,
                              "tvg_id": rc.tvg_id, "logo": rc.logo, "lines": []}
                        channels[key] = ch
                    else:
                        # 清单分组权威：先被放宽组（源分组含成人/新闻等）
                        # 建台的清单台，分组纠回清单组，不被源分组劫持
                        ch["group"] = group
                    if not ch["tvg_id"] and rc.tvg_id:
                        ch["tvg_id"] = rc.tvg_id
                    if not ch["logo"] and rc.logo:
                        ch["logo"] = rc.logo
                    if any(l["url"] == rc.url for l in ch["lines"]):
                        continue
                    prev = prev_lines.get(rc.url, {})
                    line = {"url": rc.url, "source_id": src["id"],
                            "source_name": src.get("name", ""),
                            "headers": dict(rc.headers),
                            "status": prev.get("status", "unknown"),
                            "latency_ms": prev.get("latency_ms"),
                            "speed_kbps": prev.get("speed_kbps"),
                            "checks": prev.get("checks", 0), "oks": prev.get("oks", 0),
                            "fail_streak": prev.get("fail_streak", 0),
                            "last_ok": prev.get("last_ok"),
                            "last_check": prev.get("last_check"),
                            "next_check": prev.get("next_check", 0),
                            "error": prev.get("error", ""),
                            **{k: prev.get(k) for k in
                               ("width", "height", "codec", "fps", "bitrate_kbps",
                                "margin", "deep_at", "deep_error")}}
                    if urllib.parse.urlsplit(rc.url).scheme.lower() in UNTESTABLE_SCHEMES:
                        line["status"] = "untestable"
                    ch["lines"].append(line)
                    continue
            key = normalize_name(relaxed_hit[0]) if relaxed_hit else \
                (normalize_name(rc.name) or rc.name)
            group = classify(rc.name, rc.group)
            if relaxed:
                group = relaxed
            if relaxed_hit:
                # 清单台不被源分组劫持：CCTV/卫视条目出现在成人/新闻
                # 源分组里仍归中央/卫视（2026-12-27 ljlfct01 子源
                # 逐个加入后央卫主台整批被投票改到测试频道）
                group = relaxed_hit[1]
            # 源强制分类（平台直播/轮播/体育等整源同类，主播名无关键词可判）：
            # 成人判定不被强制覆盖；国外非中文过滤只被平台直播/轮播强制
            # 覆盖（主播名无国别），体育/音乐整源不得把国外非中文台复活；
            # 已判定港台澳/中央/四国等地区组的台不被主题强制改组。
            force = src.get("force_group") or ""
            if force in TARGET_GROUPS and group not in (
                    "测试频道", "日本成人台", "台湾松视台") and (
                    group in ("体育频道", "影视频道", "少儿频道", "纪实频道",
                              "音乐频道", "新闻频道", "财经频道", "生活频道", "时尚频道",
                              "教育频道", "国际其他")):
                group = force
            ch = channels.get(key)
            if ch is None:
                ch = {"key": key, "name": display_name(relaxed_hit[0] if relaxed_hit else rc.name), "group": group, "tvg_id": rc.tvg_id,
                      "logo": rc.logo, "lines": []}
                channels[key] = ch
            # 组别投票：成人专名（日本成人台/台湾松视台）命中优先于泛成人
            # 测试口径；测试频道一旦命中不被普通组覆盖；其余取更靠前的组
            if group in ("日本成人台", "台湾松视台"):
                ch["group"] = group
            elif group == "测试频道" and ch["group"] not in ("日本成人台", "台湾松视台"):
                ch["group"] = "测试频道"
            elif ch["group"] not in ("测试频道", "日本成人台", "台湾松视台") and \
                    GROUP_ORDER.index(group) < GROUP_ORDER.index(ch["group"]):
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
    result.sort(key=channel_sort_key)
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
        meta = {}
        if b"<MPD" in body[:4096] or final.split("?")[0].endswith(".mpd"):
            text = body.decode("utf-8", "ignore")
            if "<MPD" not in text or not re.search(r"<(Representation|AdaptationSet|SegmentTemplate|BaseURL)", text):
                raise ValueError("DASH 清单内容异常")
            m = re.search(r'width="(\d+)"[^>]*height="(\d+)"|height="(\d+)"[^>]*width="(\d+)"', text)
            if m:
                vals = [int(x) for x in m.groups() if x]
                meta = {"width": max(vals), "height": min(vals)}
        elif _is_playlist(body, final, ctype):
            text = body.decode("utf-8", "ignore")
            if "#EXTM3U" not in text[:64]:
                raise ValueError("清单内容异常（疑似错误页）")
            variants = parse_variants(text, final)
            if variants:
                best = max(variants, key=lambda v: (v["height"], v["bandwidth"]))
                if best["height"]:
                    meta = {"width": best["width"], "height": best["height"],
                            "codec": _codec_name(best["codecs"]),
                            "fps": round(best["fps"], 2) if best["fps"] else 0,
                            "bitrate_kbps": best["bandwidth"] // 1000 if best["bandwidth"] else 0}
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
                if not meta.get("height"):
                    meta.update({k: v for k, v in ffprobe_bytes(b3).items() if v})
        else:
            if not _media_magic_ok(body):
                raise ValueError("直链内容非媒体数据（疑似错误页）")
            meta.update({k: v for k, v in ffprobe_bytes(body).items() if v})
        elapsed = max(time.monotonic() - t0, 0.001)
        return {**base, **meta, "status": "ok", "latency_ms": round(ttfb),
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
        conc = max(1, min(concurrency, 128))  # 调用方传 96，此前封顶 64 使整轮贴着 workflow 40 分钟上限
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
_DOMESTIC_HOST_KW = ("cctv", "cntv", "myqcloud", "aliyuncs", "alicdn", "bdstatic",
                     "miguvideo", "cmvideo", "bestv", "kankanews", "jstv",
                     "1905.com", "chinamobile", "chinaunicom", "chinatelecom")
_DOMESTIC_SRC_KW = ("fanmingming", "vbskycn", "huashijie", "kimentanm",
                    "china iptv", "hujingguang", "iptv-web", "wangjiayun",
                    # 2026-12-24 池田指定源中的国内向维护源（均当日有提交）；
                    # judy-gotv/BuddyChewChew 为海外聚合不列入，未测通不保底
                    "supprise0901", "zilong7728", "itcoffe", "ljlfct01",
                    "isw866",
                    # 2026-12-25 snow20222022 livelist 梳理并入的国内向源
                    # （镜像/重复已去重，带 token 与实测不可用未并入）
                    "suxuang", "guovin", "mlzlzj", "yoursmile66", "wirili",
                    "yang-1989", "vinkerq", "gaotianliuyun", "iyouhun",
                    "tv1288", "445569", "ottiptv", "develop202", "52top",
                    "ibert.me", "wangziduoqing", "ztha.top")


def is_domestic_line(line: dict) -> bool:
    """国内可达源优先：国内向订阅源或国内 CDN/运营商 host。
    海外出口测不通不等于国内不活，保底与同分辨率排序时优先这类线路。"""
    host = (urllib.parse.urlsplit(line.get("url", "")).hostname or "").lower()
    if host.endswith(".cn") or any(k in host for k in _DOMESTIC_HOST_KW):
        return True
    src = ((line.get("source_name") or "") + " " + (line.get("source_url") or "")).lower()
    return any(k.replace(" ", "") in src.replace(" ", "") for k in _DOMESTIC_SRC_KW)


def _res_rank(line: dict) -> tuple:
    """最高分辨率为主：分辨率降序 → 国内源优先 → 余量不足垫底 → 延迟。"""
    margin = line.get("margin")
    return (0 if is_domestic_line(line) else 1,
            1 if "://[" in (line.get("url") or "") else 0,
            -(line.get("height") or 0), -(line.get("width") or 0),
            1 if (margin is not None and margin < 1.0) else 0,
            line.get("latency_ms") if line.get("latency_ms") is not None else 1e9)


_DOMESTIC_GROUPS = {"香港频道", "台湾频道", "澳门频道", "中央", "卫视",
                    "广东地方频道", "上海地方频道",
                    "江苏地方频道", "湖南地方频道"}
# 日本成人台/台湾松视台台数少，每台保底 1 条（海外测不通不等于国内不活）
_FALLBACK_GROUPS = _DOMESTIC_GROUPS | {"日本成人台", "台湾松视台", "测试频道"}


def _fallback_rank(line: dict) -> tuple:
    """保底最高一条：分辨率最高优先（未知垫底），同分辨率国内源优先。"""
    margin = line.get("margin")
    return (-(line.get("height") or 0), -(line.get("width") or 0),
            0 if is_domestic_line(line) else 1,
            1 if "://[" in (line.get("url") or "") else 0,
            1 if (margin is not None and margin < 1.0) else 0,
            line.get("latency_ms") if line.get("latency_ms") is not None else 1e9)


def _proven_below(line: dict, group: str) -> bool:
    """已证低于该组门槛：中央/卫视任一已知维度低于 1920x1080；
    其它组已知高度 <720。分辨率未知不算已证低于。"""
    if group in STRICT_HD_GROUPS:
        return not meets_resolution(line, group) and not strict_resolution_unknown(line)
    height = line.get("height") or 0
    return 0 < height < 720


def _fallback_line(ch: dict) -> list[dict]:
    """兼容旧入口：无达标线时次优可用线补齐（见 output_lines 分层）。"""
    return output_lines(ch, 5)


def proven_below_720(line: dict) -> bool:
    """已证低于720P：任一已知维度低于1280x720。未知不算已证低清。"""
    w, h = line.get("width") or 0, line.get("height") or 0
    return bool((w and w < 1280) or (h and h < 720))

def effective_limit(ch: dict, limit: int = 0) -> int:
    """分档上限：limit=5（默认订阅）时中央/卫视/4K 给 10 线保健壮，
    其余 5 线；limit=0 全部保留（显式要求时），其它值原样。"""
    if limit == 5 and ch.get("group") in ("中央", "卫视", "4K频道"):
        return 10
    return limit

def _diverse_pick(lines: list[dict], limit: int) -> list[dict]:
    """限量选线时同 host 轮转，避免 5 条全挂同一 CDN 一起死。"""
    if not limit or len(lines) <= limit:
        return lines[:limit] if limit else lines
    picked, rest, seen_hosts = [], [], set()
    for l in lines:
        host = urllib.parse.urlsplit(l.get("url", "")).hostname or ""
        (rest if host in seen_hosts else picked).append(l)
        seen_hosts.add(host)
        if len(picked) >= limit:
            return picked
    return (picked + rest)[:limit]

def output_lines(ch: dict, limit: int = 0) -> list[dict]:
    """收录测通活线（未已证低于720P），同 URL+请求头去重，按
    分辨率/国内源/延迟排序，限量时 host 多样化。无活线时保底
    1 条不可测线（tvbus/p2p 等需专用引擎，海外测不了不等于死），
    suspect/dead/未测仍不收（报告单列缺线台）。limit=0 全部活线。"""
    lines, seen = [], set()
    for l in ch["lines"]:
        if l.get("status") != "ok" or proven_below_720(l) \
                or is_mp4_url(l.get("url", "")) or is_blocked_url(l.get("url", "")):
            continue
        k = (l.get("url", ""), tuple(sorted((l.get("headers") or {}).items())))
        if k in seen:
            continue
        seen.add(k); lines.append(l)
    lines.sort(key=lambda l: (-(l.get("height") or 0), -(l.get("width") or 0),
                              *_res_rank(l)))
    if not lines:
        fb = [l for l in ch["lines"] if l.get("status") == "untestable"
              and not is_mp4_url(l.get("url", "")) and not is_blocked_url(l.get("url", ""))]
        return fb[:1]
    return _diverse_pick(lines, effective_limit(ch, limit))

def best_lines(ch: dict, limit: int = 0) -> list[dict]:
    """每台最优 limit 条路线（output_lines 别名，语义入口）。"""
    return output_lines(ch, limit)


def _natural_key(name: str) -> tuple:
    """自然序：数字按数值比（CCTV-2 在 CCTV-10 前、NOW sports 2 在 10 前）。"""
    parts = re.split(r"(\d+)", (name or "").upper())
    return tuple((0, int(x), "") if x.isdigit() else (1, 0, x) for x in parts)


# 组内主频道序（关键词命中即按此序，余下自然序）：中央 CCTV 号序、
# 卫视行政区划序（北京、上海东方打头）、港台澳主台在前、地方省市序。
_GROUP_PRIORITY = {
    "卫视": ["北京卫视", "东方卫视", "上海卫视", "天津卫视", "重庆卫视",
             "河北卫视", "山西卫视", "内蒙古卫视", "内蒙卫视", "辽宁卫视",
             "吉林卫视", "黑龙江卫视", "江苏卫视", "浙江卫视", "安徽卫视",
             "东南卫视", "江西卫视", "山东卫视", "河南卫视", "湖北卫视",
             "湖南卫视", "广东卫视", "广西卫视", "海南卫视", "四川卫视",
             "贵州卫视", "云南卫视", "西藏卫视", "陕西卫视", "甘肃卫视",
             "青海卫视", "宁夏卫视", "寧夏衛視", "新疆卫视", "深圳卫视",
             "兵团卫视", "延边卫视", "康巴卫视", "安多卫视", "三沙卫视",
             "厦门卫视", "海峡卫视", "旅游卫视", "农林卫视", "中国教育",
             "教育卫视", "卡酷少儿", "少儿卫视"],
    "香港频道": ["翡翠", "明珠", "TVB新闻", "无线新闻", "無線新聞", "凤凰中文",
                 "鳳凰中文", "凤凰资讯", "鳳凰資訊", "凤凰香港", "鳳凰香港",
                 "HOYTV", "HOY76", "HOY77", "HOY78", "VIUTV", "港台电视31",
                 "港台電視31", "港台电视32", "港台電視32", "本港", "有线新闻",
                 "有線新聞"],
    "台湾频道": ["台视", "臺視", "中视", "中視", "华视", "華視", "民视", "民視",
                 "公视", "公視", "TVBS新闻", "TVBS", "三立台湾", "三立台灣",
                 "三立综合", "三立綜合", "三立新闻", "三立新聞", "东森综合",
                 "東森綜合", "东森新闻", "東森新聞", "东森电影", "東森電影",
                 "东森戏剧", "東森戲劇", "中天综合", "中天綜合", "中天新闻",
                 "中天新聞", "中天娱乐", "中天娛樂", "八大综合", "八大綜合",
                 "八大戏剧", "八大戲劇", "八大娱乐", "八大娛樂"],
    "澳门频道": ["澳视澳门", "澳視澳門", "澳门资讯", "澳門資訊", "澳门综艺",
                 "澳門綜藝", "澳门体育", "澳門體育", "莲花", "蓮花", "澳亚",
                 "澳亞", "澳门卫视", "澳門衛視", "澳视葡文", "澳視葡文"],
    "4K频道": ["CCTV4K", "CCTV8K", "北京卫视4K", "北京4K", "河北4K", "苏州4K", "蘇州4K"],
    "广东地方频道": ["大湾区卫视", "大灣區衛視", "南方卫视", "南方衛視", "广东公共",
                     "廣東公共", "广东新闻", "廣東新聞", "珠江", "广东体育",
                     "廣東體育", "广东影视", "廣東影視", "广州", "廣州", "深圳",
                     "珠海", "汕头", "汕頭", "佛山", "韶关", "韶關", "河源",
                     "梅州", "惠州", "汕尾", "东莞", "東莞", "中山", "江门",
                     "江門", "阳江", "陽江", "湛江", "茂名", "肇庆", "肇慶",
                     "清远", "清遠", "潮州", "揭阳", "揭陽", "云浮", "雲浮"],
    "上海地方频道": ["上海新闻综合", "上海新聞綜合", "东方影视", "東方影視",
                     "第一财经", "第一財經", "五星体育", "五星體育", "纪实人文",
                     "紀實人文", "生活时尚", "生活時尚", "上海教育", "外语", "外語"],
    "江苏地方频道": ["江苏新闻", "江蘇新聞", "江苏城市", "江蘇城市", "江苏综艺",
                     "江蘇綜藝", "江苏影视", "江蘇影視", "江苏教育", "江蘇教育",
                     "江苏体育", "江蘇體育", "江苏国际", "江蘇國際", "南京",
                     "无锡", "無錫", "徐州", "常州", "苏州", "蘇州", "南通",
                     "连云港", "連雲港", "淮安", "盐城", "鹽城", "扬州", "揚州",
                     "镇江", "鎮江", "泰州", "宿迁", "宿遷"],
    "湖南地方频道": ["湖南经视", "湖南經視", "湖南都市", "湖南娱乐", "湖南娛樂",
                     "湖南电影", "湖南電影", "湖南电视剧", "湖南電視劇",
                     "湖南公共", "湖南教育", "湖南国际", "湖南國際", "长沙",
                     "長沙", "株洲", "湘潭", "衡阳", "衡陽", "邵阳", "邵陽",
                     "岳阳", "岳陽", "常德", "张家界", "張家界", "益阳", "益陽",
                     "郴州", "永州", "怀化", "懷化", "娄底", "婁底", "湘西"],
    "地方频道": ["河北", "山西", "内蒙古", "內蒙古", "辽宁", "遼寧", "吉林",
                 "黑龙江", "黑龍江", "安徽", "福建", "江西", "山东", "山東",
                 "河南", "湖北", "广西", "廣西", "海南", "四川", "贵州",
                 "貴州", "云南", "雲南", "西藏", "陕西", "陝西", "甘肃",
                 "甘肅", "青海", "宁夏", "寧夏", "新疆"],
    "新加坡频道": ["8频道", "8頻道", "CH8", "5频道", "5頻道", "CH5", "U频道",
                   "U頻道", "CHU", "CNA"],
    "马来西亚频道": ["TV1", "TV2", "ASTROAEC", "ASTROAOD", "欢喜", "歡喜", "BERITARTM"],
    "测试频道": ["松视1", "松視1", "松视2", "松視2", "松视3", "松視3", "松视4",
                 "松視4", "彩虹E", "彩虹K", "彩虹电影", "彩虹電影", "香蕉",
                 "潘朵拉", "潘朵啦", "惊艳", "驚豔", "极限电影", "極限電影"],
    "台湾松视台": ["松视1", "松視1", "松视2", "松視2", "松视3", "松視3", "松视4",
                   "松視4", "彩虹E", "彩虹K", "彩虹电影", "彩虹電影", "香蕉",
                   "潘朵拉", "潘朵啦", "惊艳", "驚豔", "极限电影", "極限電影"],
}


def _compact(name: str) -> str:
    return re.sub(r"[\s\-_·]+", "", (name or "")).upper()


def _central_key(name: str) -> tuple:
    """中央组内序：CCTV-1..17 号序（5+ 紧跟 5）→ CCTV-4 欧洲/美洲/港澳
    → CGTN → CETV → CCTV 主题付费台 → 其他自然序。"""
    compact = _compact(name)
    m = re.match(r"CCTV(\d+)(\+|P(?![A-Z]))?", compact)
    if m and not re.match(r"CCTV\d+K", compact) and \
            not any(x in compact for x in ("欧洲", "歐洲", "美洲", "港澳")):
        return (0, int(m.group(1)), 1 if m.group(2) else 0, _natural_key(name))
    if compact.startswith("CCTV4") or "中文国际" in name or "中文國際" in name:
        sub = next((i for i, x in enumerate(("欧洲", "歐洲", "美洲", "港澳"))
                    if x in name), 9)
        return (1, sub, 0, _natural_key(name))
    if compact.startswith("CGTN"):
        sub = next((i for i, x in enumerate(
            ("纪录", "紀錄", "西班牙", "法语", "法語", "阿拉伯", "俄语", "俄語"))
            if x in name), 0)
        return (2, sub, 0, _natural_key(name))
    m = re.match(r"CETV(\d+)", compact)
    if m or "中国教育" in name or "中國教育" in name:
        return (3, int(m.group(1)) if m else 9, 0, _natural_key(name))
    if compact.startswith("CCTV"):
        return (4, 0, 0, _natural_key(name))
    return (5, 0, 0, _natural_key(name))


def channel_sort_key(ch: dict) -> tuple:
    """订阅排序：分组序（中央打头、测试最后）→ 组内主频道序 → 自然序。"""
    group = ch.get("group", "")
    gi = GROUP_ORDER.index(group) if group in GROUP_ORDER else len(GROUP_ORDER)
    name = ch.get("name", "")
    if group == "中央":
        return (gi, _central_key(name))
    prio = _GROUP_PRIORITY.get(group)
    if prio:
        compact = _compact(name)
        rank = next((i for i, kw in enumerate(prio) if _compact(kw) in compact),
                    len(prio))
        return (gi, (rank, _natural_key(name)))
    return (gi, (0, _natural_key(name)))


def target_channels(channels: list[dict]) -> list[dict]:
    """只保留全分类，按订阅排序（中央打头、组内主频道序、测试最后）。"""
    out = [c for c in channels if c.get("group") in TARGET_GROUPS and not c.get("hidden")]
    out.sort(key=channel_sort_key)
    return out


def search_channels(channels: list[dict], keyword: str) -> list[dict]:
    """搜索聚合：在合并后的频道库里按台名/归一台名/分类搜索（大小写、空格、连字符不敏感）。"""
    kw = normalize_name(keyword or "").upper()
    if not kw:
        return list(channels)
    out = []
    for ch in channels:
        hay = normalize_name(ch.get("name", "")).upper()
        if kw in hay or kw in (ch.get("group") or "") or \
                kw in display_group(ch.get("group") or "") or kw in (ch.get("key") or "").upper():
            out.append(ch)
    return out


def render_m3u(channels: list[dict], include_test: bool = False,
               epg_url: str = "", limit: int = 0, exclude_test: bool = False,
               logo_template: str = "") -> str:
    head = "#EXTM3U"
    if epg_url:  # EPG 头：播放器自动拉节目单（地址由服务端按订阅令牌拼）
        safe = epg_url.replace('"', "'").replace("\n", " ").replace("\r", " ")
        head += f' x-tvg-url="{safe}" url-tvg="{safe}"'
    parts = [head]
    for ch in sorted(channels, key=channel_sort_key):
        if ch.get("hidden"):
            continue
        if ch["group"] not in TARGET_GROUPS and not (include_test and ch["group"] == "测试频道"):
            continue
        if exclude_test and display_group(ch["group"]) == "测试频道":
            continue
        for line in output_lines(ch, limit):
            def q(v: str) -> str:  # 属性值里的引号/换行不得撑破 EXTINF 行
                return str(v or "").replace('"', "'").replace("\n", " ").replace("\r", " ")
            logo = ch.get("logo") or logo_from_template(logo_template, ch)
            attrs = f'tvg-id="{q(ch.get("tvg_id") or ch.get("key") or ch["name"])}" tvg-logo="{q(logo)}" group-title="{q(display_group(ch["group"]))}"'
            parts.append(f"#EXTINF:-1 {attrs},{q(ch['name'])}")
            hdrs = line.get("headers") or {}
            for key, opt in (("User-Agent", "http-user-agent"), ("Referer", "http-referrer")):
                if hdrs.get(key):  # 头值换行不得注入伪 EXTINF/伪线路
                    v = str(hdrs[key]).replace("\r", " ").replace("\n", " ").strip()
                    parts.append(f"#EXTVLCOPT:{opt}={v}")
            parts.append(str(line["url"]).replace("\r", "").replace("\n", "").strip())
    return "\n".join(parts) + "\n"


def render_txt(channels: list[dict], include_test: bool = False, limit: int = 0,
               exclude_test: bool = False) -> str:
    parts: list[str] = []
    cur_group = None
    for ch in sorted(channels, key=channel_sort_key):
        if ch.get("hidden"):
            continue
        if ch["group"] not in TARGET_GROUPS and not (include_test and ch["group"] == "测试频道"):
            continue
        if exclude_test and display_group(ch["group"]) == "测试频道":
            continue
        lines = output_lines(ch, limit)
        if not lines:
            continue
        if display_group(ch["group"]) != cur_group:
            cur_group = display_group(ch["group"])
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


def resolution_check_line(line: dict, timeout: float = 10.0,
                          allow_private: bool = False) -> dict:
    """轻量分辨率实测（中央/卫视 >=1080p 门槛用）：主清单取最高档变体，
    变体声明分辨率与分片 ffprobe 实测取其一（ffprobe 优先）；媒体清单/直链
    下载限量分片 ffprobe。只更新分辨率字段，不改 L1 status。"""
    now = int(time.time())
    url = line["url"]
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme not in ("http", "https"):
        return {"deep_at": now, "deep_error": f"{scheme} 协议不可测分辨率"}
    headers = line.get("headers") or {}
    meta: dict = {}
    try:
        status, rheaders, body, final, _ = http_get(
            url, headers, timeout=timeout, max_bytes=512 * 1024,
            allow_private=allow_private, range_bytes=256 * 1024,
            truncate=True, media_stop_bytes=256 * 1024)
        if status >= 400:
            raise ValueError(f"HTTP {status}")
        seg_url, seg_body = "", b""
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
                if best["height"]:
                    # 变体已声明分辨率，不再下分片（省流量、少误杀）
                    return {"width": meta["width"] or None, "height": meta["height"],
                            "codec": meta["codec"], "fps": meta["fps"] or None,
                            "bitrate_kbps": meta["bitrate_kbps"] or None,
                            "deep_at": now, "deep_error": ""}
                s2, _h2, b2, f2, _ = http_get(best["url"], headers, timeout=timeout,
                                              max_bytes=512 * 1024,
                                              allow_private=allow_private, truncate=True)
                if s2 >= 400:
                    raise ValueError(f"变体清单 HTTP {s2}")
                seg_url = _pick_segment(b2.decode("utf-8", "ignore"), f2)
            else:
                seg_url = _pick_segment(text, final)
            if not seg_url:
                raise ValueError("清单无分片")
        else:
            seg_body = body
        if not seg_body:
            s3, _h3, seg_body, _f3, _ = http_get(
                seg_url, headers, timeout=timeout, max_bytes=768 * 1024,
                allow_private=allow_private, range_bytes=768 * 1024,
                truncate=True, media_stop_bytes=768 * 1024)
            if s3 >= 400:
                raise ValueError(f"分片 HTTP {s3}")
        if not _media_magic_ok(seg_body):
            raise ValueError("分片内容非媒体数据")
        probed = ffprobe_bytes(seg_body)
        out = dict(meta)
        for k, v in probed.items():
            if v:
                out[k] = v
        if not out.get("height"):
            return {"deep_at": now, "deep_error": "分辨率未知（无 ffprobe 或分片无视频流）"}
        return {"width": out.get("width") or None, "height": out["height"],
                "codec": out.get("codec") or "", "fps": out.get("fps") or None,
                "bitrate_kbps": out.get("bitrate_kbps") or None,
                "deep_at": now, "deep_error": ""}
    except Exception as e:
        return {"deep_at": now, "deep_error": str(e)[:200]}


def resolution_check_lines(lines: list[dict], concurrency: int = 8,
                           timeout: float = 10.0,
                           allow_private: bool = False) -> list[dict]:
    """分辨率实测并发（同 URL 只测一次、结果回填全部）。"""
    seen: dict[tuple, dict] = {}
    todo = []
    for l in lines:
        k = (l["url"], tuple(sorted((l.get("headers") or {}).items())))
        if k not in seen:
            seen[k] = {}
            todo.append((k, l))
    if todo:
        with ThreadPoolExecutor(max_workers=max(1, min(concurrency, 64))) as pool:  # 调用方传 96，此前封顶 32
            futs = {pool.submit(resolution_check_line, l, timeout, allow_private): k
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


# EPG/台标已拆到 tvsearch/epg.py，此处 re-export 保持旧入口
from . import epg as _epg
_epg._bind(normalize_name, TARGET_GROUPS)
from .epg import parse_xmltv, match_epg, render_xmltv, logo_from_template  # noqa: E402,F401
