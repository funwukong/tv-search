"""EPG XMLTV 解析/匹配/渲染与台标模板（自 core 拆出）。"""
from __future__ import annotations
import gzip as _gzip
import urllib.parse
import xml.etree.ElementTree as _ET
from xml.sax.saxutils import escape as _xml_escape, quoteattr as _xml_quoteattr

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
            k = _normalize_name(cand)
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
        if ch["group"] not in _TARGET_GROUPS and not (include_test and ch["group"] == "测试频道"):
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


def _bind(normalize_name, target_groups):
    global _normalize_name, _TARGET_GROUPS
    _normalize_name, _TARGET_GROUPS = normalize_name, target_groups
