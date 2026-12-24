# tv-search（TV 搜索 · 测活 · 分类 · 最优 5 条路线）

空壳工具：**不内置任何频道、订阅地址或账号**，不提供、不分发直播内容。
订阅源全部由用户自己提供，合法性自负。引擎源自 fnIPTV 抽取的独立项目，纯 Python 标准库，零依赖。

## 功能

- **搜索聚合**：多订阅（m3u/txt，地址或本地文件）聚合、同台多线路合并、台名归一（CCTV-5 ≠ CCTV5+），按台名/分类搜索。
- **测活分级**：L1 两段验证（清单 → 最新分片魔数校验，带源自带 UA/Referer、跟随 302、SSRF 默认拦私网逐跳校验、同 host 限流、失败退避）；L2 深测（`--deep`，ffprobe 分辨率/编码/帧率 + 速率余量，无 ffprobe 时清单元数据兜底）。
- **分类**：只取指定六类，按此顺序输出，其余（电影/体育/少儿/成人测试等）过滤不输出：
  1. 港澳台　2. 中央　3. 卫视　4. 4K频道　5. 国外新闻　6. 广东地方频道
  - 广东卫视/深圳卫视归广东地方频道；CCTV-4K 归 4K频道；CGTN 归中央。
- **最优 5 条路线**：每台按 状态 → 速率余量 → 分辨率档 → 历史成功率 → 延迟 排序，只输出最优 5 条（`--top` 可改）；dead/未知不输出，不可测协议（udp/rtp 等）保留。
- **双格式输出**：`live.m3u`（tvg-id/logo/group-title/请求头保留）+ `live.txt`（genre 分组）+ `report.json` 统计；`serve` 以 HTTP 提供订阅地址。

## 用法

```bash
# 搜索（多源聚合）
python -m tvsearch search 湖南 --source https://example.com/live.m3u --source ./local.txt
python -m tvsearch search CCTV --source https://example.com/live.m3u --check

# 测活 + 六类分类 + 每台最优 5 条，输出到 output/
python -m tvsearch build --source https://example.com/live.m3u --source ./local.txt
python -m tvsearch build --source https://example.com/live.m3u --deep --top 5

# 提供订阅地址给播放器 / fnStream 直播订阅
python -m tvsearch serve --dir output --port 34511
# http://<本机IP>:34511/live.m3u
```

内网订阅源需加 `--allow-private`（默认拦截私网防 SSRF）。

## 测试

```bash
python -m unittest discover -s tests -v
```

## 说明

- 测活会向源站请求清单与少量分片（每线约 64–128KB），请控制频率，勿对源站造成压力。
- 本项目只做用户自备订阅的搜索、检测、分类与整理，不抓取、不内置、不再分发任何频道内容。
