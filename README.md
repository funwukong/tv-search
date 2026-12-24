# tv-search（TV 搜索 · 测活 · 分类 · 最优 5 条路线）

空壳工具：**不内置任何频道、订阅地址或账号**，不提供、不分发直播内容。
订阅源全部由用户自己提供，合法性自负。引擎源自 fnIPTV 抽取的独立项目，纯 Python 标准库，零依赖。

## 功能

- **搜索聚合**：多订阅（m3u/txt，地址或本地文件）聚合、同台多线路合并、台名归一（CCTV-5 ≠ CCTV5+），按台名/分类搜索。
- **测活分级**：L1 两段验证（清单 → 最新分片魔数校验，带源自带 UA/Referer、跟随 302、SSRF 默认拦私网逐跳校验、同 host 限流、失败退避）；L2 深测（`--deep`，ffprobe 分辨率/编码/帧率 + 速率余量，无 ffprobe 时清单元数据兜底）。
- **分类**：只取指定分类，按此顺序输出，其余（电影/体育/少儿/泛成人测试等）过滤不输出：
  1. 港澳台　2. 中央　3. 卫视　4. 4K频道　5. 国外新闻　6. 广东地方频道　7. 上海地方频道　8. 江苏地方频道　9. 湖南地方频道　10. 新加坡频道　11. 马来西亚频道　12. 测试频道（日本成人台+台湾松视系列台 18+，单独分组、显示名测试频道）
  - 广东卫视/深圳卫视归广东地方频道；东方/江苏/湖南卫视不归地方、留卫视组；CCTV-4K 归 4K频道；CGTN 归中央；CNA 归新加坡频道。
  - **日本成人台（18+）列为「测试频道」**单独分组（内部分类日本成人台，对外显示名测试频道）：只认日本成人 CS/成人向专名（如 V Paradise、Pigoo、おとなの歓楽街、セクシーエンタメ、刺激ストロング、アイドル・グラビア）或「日本/Japan + 成人/Adult」上下文；裸 NSFW、国外成人台不进本组，泛成人仍过滤。未成年请勿使用本分组。
  - **台湾松视系列台（18+）同列「测试频道」**：松视/松視1-4台及同系列彩虹台/E/K/电影、潘朵啦/潘朵拉频道/玩美/完美/粉红、惊艳台、香蕉台、极限电影（含繁体）；欧美版冒名与松视天美不进本组。
  - **分辨率门槛**：中央、卫视、地方频道（广东/上海/江苏/湖南）要 1920×1080 或以上，其他频道至少 1280×720。存活线路逐条实测分辨率（变体声明/ffprobe），以最高分辨率为主排序、国内可达源优先；有达标线只输出达标线最优 5 条，无达标线每台保底 1 条最高分辨率线路（海外出口测不通不等于国内不活，保底线供国内网络再试，`report.json` 的 `hd_channels` 逐台列分辨率并标注 `fallback` 保底）。
- **最优 5 条路线**：每台按 状态 → 速率余量 → 分辨率档 → 历史成功率 → 延迟 排序，只输出最优 5 条（`--top` 可改）；dead/未知不输出，不可测协议（udp/rtp 等）保留。
- **搜索后生成订阅（一键）**：`subscribe` 搜索聚合 → 测活 → 指定分类 → 每台最优 5 条 → 写 `live.m3u`/`live.txt`/`report.json` → 起 serve 订阅端点并打印订阅地址；`search <关键词> --subscribe` 只把命中台生成订阅。`--no-serve` 只生成文件不常驻，`--token` 给订阅地址加令牌，`--public-url` 按域名/反代前缀打印对外地址。
- **订阅地址形态**：`http://<本机IP>:34511/live.m3u` 与 `http://<本机IP>:34511/live.txt`（带令牌时 `?token=<令牌>`）；serve 只出这两个端点（+`/healthz`），不开目录列表，`report.json` 等其它路径 404，错令牌 403。

## 用法

```bash
# 一键：搜索聚合 → 测活 → 指定分类 → 最优 5 条 → 生成订阅地址/文件（常驻 serve）
python -m tvsearch subscribe --source https://example.com/live.m3u --source ./local.txt
# 打印订阅地址，填到播放器 / fnStream 直播订阅：
#   http://<本机IP>:34511/live.m3u
#   http://<本机IP>:34511/live.txt
python -m tvsearch subscribe --source https://example.com/live.m3u --keyword 湖南 --token mytoken
#   http://<本机IP>:34511/live.m3u?token=mytoken
python -m tvsearch subscribe --source https://example.com/live.m3u --no-serve   # 只生成文件
python -m tvsearch subscribe --source https://example.com/live.m3u --public-url https://tv.example.com

# 搜索（多源聚合）；加 --subscribe 搜索后直接生成订阅
python -m tvsearch search 湖南 --source https://example.com/live.m3u --source ./local.txt
python -m tvsearch search 湖南 --source https://example.com/live.m3u --subscribe

# 只测活 + 指定分类 + 每台最优 5 条，输出文件到 output/（不 serve）
python -m tvsearch build --source https://example.com/live.m3u --deep --top 5

# 把已生成的订阅目录提供订阅地址
python -m tvsearch serve --dir output --port 34511
```

内网订阅源需加 `--allow-private`（默认拦截私网防 SSRF）。

## 测试

```bash
python -m unittest discover -s tests -v
```

## 说明

- 测活会向源站请求清单与少量分片（每线约 64–128KB），请控制频率，勿对源站造成压力。
- 本项目只做用户自备订阅的搜索、检测、分类与整理，不抓取、不内置、不再分发任何频道内容。

## GitHub 定时运行（每 6 小时）

`.github/workflows/main.yml` 每 6 小时（cron `17 */6 * * *` UTC）自动读取 `sources.txt` 公开源，搜索聚合 → 测活 → 指定分类 → 每台最优 5 条（不足取全部存活），更新仓库根目录 `tv.m3u` / `tv.txt` / `tv-report.json` 并提交；也可手动触发。保护：存活线路 <50 或较上一版暴跌过半时拒绝覆盖、保留上一版。

订阅地址：
- `https://raw.githubusercontent.com/funwukong/tv-search/main/tv.m3u`
- `https://raw.githubusercontent.com/funwukong/tv-search/main/tv.txt`
