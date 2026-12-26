# tv-search（TV 搜索 · 测活 · 分类 · 最优 5 条路线）

空壳工具：**不内置任何频道、订阅地址或账号**，不提供、不分发直播内容。
订阅源全部由用户自己提供，合法性自负。引擎源自 fnIPTV 抽取的独立项目，纯 Python 标准库，零依赖。

## 功能

- **搜索聚合**：多订阅（m3u/txt，地址或本地文件）聚合、同台多线路合并、台名归一（CCTV-5 ≠ CCTV5+），按台名/分类搜索。
- **只按列表提取（2026-12-25）**：仓库根 `channels.txt` 为分组频道列表（25 组），只提取列表内频道、分组以列表为准，列表外不进不测活；`alias.txt` 为别名表（主名,别名…，别名可 `re:` 正则），源台名与列表频道重叠（别名/正则命中）时路线添加到该列表频道名下。`--no-template` 可关模板走原分类口径，`--channels/--alias` 可换表。
- **测活分级**：L1 两段验证（清单 → 最新分片魔数校验，带源自带 UA/Referer、跟随 302、SSRF 默认拦私网逐跳校验、同 host 限流、失败退避）；L2 深测（`--deep`，ffprobe 分辨率/编码/帧率 + 速率余量，无 ffprobe 时清单元数据兜底）。
- **分类（香港/台湾/澳门分开，国外四国全取、其他国家只取中文）**：中文在前、测试最后，所有成人直播频道归并测试频道全部显示：
  1. 中央　2. 卫视　3. 香港频道　4. 台湾频道　5. 澳门频道　6. 4K频道　7. 广东/上海/江苏/湖南/其他地方频道　8. 体育/影视/少儿/纪实/音乐/新闻/财经/生活/教育频道（中文）　9. 新加坡/马来西亚/美国/英国频道（国外全取）　10. 日本/韩国/泰国/越南/印度尼西亚/菲律宾/印度/巴基斯坦/孟加拉/缅甸/柬埔寨/蒙古/加拿大/墨西哥/巴西/阿根廷/法国/德国/意大利/西班牙/葡萄牙/荷兰/波兰/俄罗斯/乌克兰/土耳其/澳大利亚/新西兰/南非/埃及/沙特/阿联酋/卡塔尔/以色列/伊朗等其他国家频道（只取中文频道，非中文不输出）　11. 国际其他（无法判定国家地区的中文频道）　12. 平台直播　13. 轮播频道　14. 测试频道（所有成人直播频道归并，含日本成人台/台湾松视台）
  - 香港/台湾/澳门按台名专名分开（TVB/HOY/NOW/RTHK 归香港，TVBS/东森/三立/ELTA 归台湾，澳视/莲花归澳门），源分组明示香港/台湾/澳门时按源分组；BBC/Sky/DAZN 归英国，CNN/HBO/Disney/ESPN 归美国，源分组写台湾也不串组；DW/France 24/NHK World/KBS World 等其他国家非中文台不取，DW中文/NHK新闻资讯台等中文台保留并归本国组。
  - 广东卫视/深圳卫视归广东地方频道；东方/江苏/湖南卫视不归地方、留卫视组；CCTV-4K 归 4K频道；CGTN 归中央；CNA 归新加坡频道；平台直播/轮播整源强制分类（源后缀 `|group:平台直播`），源站认 UA 用 `|ua:<UA>`、大源限量用 `|cap:<n>`、只取某分类用 `|only:<分类>`。
  - **分辨率门槛（两档）**：**中央、卫视**——已证测通且实测 ≥1920×1080 的线路优先（有已证线只出已证线）；无已证线时分辨率未知但测通的线路保底 1 条；已证低于 1920×1080 的线路去掉（全部测通线都做分辨率实测，防真高清线没测到被误判未知）；**其它所有分组**（含地方/港台澳/主题/国外/平台/轮播/测试频道）分层补齐最优 5 条：先测通且 ≥1080p（实测高度 ≥1080）的线路，够 5 条时 720 线全去掉，不足 5 条才用 ≥720p 线补齐，无 720 线保底最高分辨率 1 条，低清/未知不补位（测通低清/未知优先，无测通时不可测/国内可疑线保底，海外可疑线不凑数；`report.json` 的 `hd_channels` 逐台列分辨率并标注 `fallback` 保底）。
- **订阅排序**：中央打头，其后卫视、香港、台湾、澳门、4K、地方、主题、国外、国际、平台/轮播/歌手2026，测试频道最后；组内主频道在前（中央 CCTV-1→2→3…→17 号序、卫视北京→东方（上海）→天津…行政区划序、港台澳主台在前、地方省市序），其余自然序（数字按数值，NOW sports 2 在 10 前），不按台名字符串乱序。
- **mp4 直链过滤**：路径以 `.mp4` 结尾的电影/轮播点播文件直接过滤，不加入检测、不输出。
- **最优 5 条路线**：每台按 状态 → 速率余量 → 分辨率档 → 历史成功率 → 延迟 排序，只输出最优 5 条（`--top` 可改）；dead/未知不输出，不可测协议（udp/rtp 等）保留。
- **搜索后生成订阅（一键）**：`subscribe` 搜索聚合 → 测活 → 分类 → 每台最优 5 条 → 写 `live.m3u`/`live.txt`/`report.json` → 起 serve 订阅端点并打印订阅地址；`search <关键词> --subscribe` 只把命中台生成订阅。`--no-serve` 只生成文件不常驻，`--token` 给订阅地址加令牌，`--public-url` 按域名/反代前缀打印对外地址。
- **订阅地址形态**：`http://<本机IP>:34511/live.m3u` 与 `http://<本机IP>:34511/live.txt`（带令牌时 `?token=<令牌>`）；serve 只出这两个端点（+`/healthz`），不开目录列表，`report.json` 等其它路径 404，错令牌 403。

## 用法

```bash
# 一键：搜索聚合 → 测活 → 分类 → 最优 5 条 → 生成订阅地址/文件（常驻 serve）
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

# 只测活 + 分类 + 每台最优 5 条，输出文件到 output/（不 serve）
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

`.github/workflows/main.yml` 每 6 小时（cron `17 */6 * * *` UTC）自动读取 `sources.txt` 公开源，搜索聚合 → 测活 → 分类 → 每台最优 5 条（不足取全部存活），更新仓库根目录 `tv.m3u` / `tv.txt` / `tv-report.json` 并提交；也可手动触发。保护：存活线路 <50 或较上一版暴跌过半时拒绝覆盖、保留上一版。

订阅地址：
- `https://raw.githubusercontent.com/funwukong/tv-search/main/tv.m3u`
- `https://raw.githubusercontent.com/funwukong/tv-search/main/tv.txt`
