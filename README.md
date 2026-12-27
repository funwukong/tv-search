# tv-search（TV 搜索 · 测活 · 分类 · 最优 5 条路线）

空壳工具：**不内置任何频道、订阅地址或账号**。定时产物 tv.m3u 由 sources.txt 公开源测活生成，含测试频道（成人归并）；不需要的用 tv-no-test.m3u。订阅源合法性自负。引擎源自 fnIPTV 抽取的独立项目，纯 Python 标准库，零依赖。

## 功能

- **搜索聚合**：多订阅（m3u/txt，地址或本地文件）聚合、同台多线路合并、台名归一（CCTV-5 ≠ CCTV5+），按台名/分类搜索。
- **全分类（2026-12-26）**：所有国家地区电视台按国家地区分组全取，不分中文/非中文，成人全部归测试频道最后，时尚频道保留。默认启用仓库根 `channels-all.txt`+`alias.txt` 列表模板（只按列表提取、别名路线并入，测试/音乐/时尚/纪实放宽门控）；`--channels` 换清单，`--no-template` 走全分类。
- **测活分级**：L1 两段验证（清单 → 最新分片魔数校验，带源自带 UA/Referer、跟随 302、SSRF 默认拦私网逐跳校验、同 host 限流、失败退避）；L2 深测（`--deep`，ffprobe 分辨率/编码/帧率 + 速率余量，无 ffprobe 时清单元数据兜底）。
- **分类（香港/台湾/澳门分开，所有国家地区全取）**：中文在前、测试最后，所有成人直播频道归并测试频道全部显示：
  1. 中央　2. 卫视　3. 香港频道　4. 台湾频道　5. 澳门频道　6. 4K频道　7. 广东/上海/江苏/湖南/其他地方频道　8. 体育/影视/少儿/纪实/音乐/新闻/财经/生活/时尚/教育频道　9. 新加坡/马来西亚/美国/英国频道（国外全取）　10. 日本/韩国/泰国/越南/印度尼西亚/菲律宾/印度/巴基斯坦/孟加拉/缅甸/柬埔寨/蒙古/加拿大/墨西哥/巴西/阿根廷/法国/德国/意大利/西班牙/葡萄牙/荷兰/波兰/俄罗斯/乌克兰/土耳其/澳大利亚/新西兰/南非/埃及/沙特/阿联酋/卡塔尔/以色列/伊朗等其他国家频道（全取）　11. 国际其他（无法判定国家地区）　12. 平台直播　13. 轮播频道　14. 测试频道（所有成人直播频道归并，含日本成人台/台湾松视台）
  - 香港/台湾/澳门按台名专名分开（TVB/HOY/NOW/RTHK 归香港，TVBS/东森/三立/ELTA 归台湾，澳视/莲花归澳门），源分组明示香港/台湾/澳门时按源分组；BBC/Sky/DAZN 归英国，CNN/HBO/Disney/ESPN 归美国，源分组写台湾也不串组；DW/France 24/NHK World/KBS World 等各国台全取并归本国组。
  - 广东卫视/深圳卫视归广东地方频道；东方/江苏/湖南卫视不归地方、留卫视组；CCTV-4K 归 4K频道；CGTN 归中央；CNA 归新加坡频道；平台直播/轮播整源强制分类（源后缀 `|group:平台直播`），源站认 UA 用 `|ua:<UA>`、大源限量用 `|cap:<n>`、只取某分类用 `|only:<分类>`。
  - **只收活线**：只收录测活测通的线路，suspect/未测/dead 不收录；无活线时保底 1 条不可测线（tvbus/p2p 等需专用引擎）；已证低于720P去掉，分辨率参与排序。每台默认最优 5 条（中央/卫视/4K 10 条），同 URL 去重、限量时 host 多样化防单 CDN 全灭，活线不足出全部活线，`--top 0` 全部保留。活线<2 的台自动补测一轮，报告列缺线台/单线台。失效地址 194.147.100.152 与 mp4 提取阶段过滤、不测活。
- **订阅排序**：中央打头，其后卫视、香港、台湾、澳门、4K、地方、主题、国外、国际、平台/轮播/歌手2026，测试频道最后；组内主频道在前（中央 CCTV-1→2→3…→17 号序、卫视北京→东方（上海）→天津…行政区划序、港台澳主台在前、地方省市序），其余自然序（数字按数值，NOW sports 2 在 10 前），不按台名字符串乱序。
- **mp4 直链过滤**：路径以 `.mp4` 结尾的电影/轮播点播文件直接过滤，不加入检测、不输出。
- **最优路线**：每台只出测通活线（无活线保底不可测线），按分辨率 → 国内源 → 延迟排序，默认 5 条/央卫4K 10 条（`--top` 可改，0=全部）。
- **搜索后生成订阅（一键）**：`subscribe` 搜索聚合 → 测活 → 分类 → 每台最优 5 条 → 写 `live.m3u`/`live.txt`/`report.json` → 起 serve 订阅端点并打印订阅地址；`search <关键词> --subscribe` 只把命中台生成订阅。`--no-serve` 只生成文件不常驻，`--token` 给订阅地址加令牌，`--public-url` 按域名/反代前缀打印对外地址。
- **订阅地址形态**：`http://<本机IP>:34511/live.m3u` 与 `http://<本机IP>:34511/live.txt`（带令牌时 `?token=<令牌>`）；serve 只出 live.m3u/live.txt/epg.xml 三个端点（+`/healthz`，ETag/连接上限，对外无令牌会警告），不开目录列表，`report.json` 等其它路径 404，错令牌 403。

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

`.github/workflows/main.yml` 每 6 小时（cron `17 */6 * * *` UTC）自动读取 `sources.txt` 公开源，搜索聚合 → 测活 → 分类 → 每台最优 5 条（不足取全部存活），更新仓库根目录 `tv.m3u` / `tv.txt` / `tv-report.json` 并提交；也可手动触发。保护（按台数比较，限线口径变化不误伤）：台数/线路 <50、台数较上一版跌破一半，或中央/卫视/港台任一组有线台数跌破三成时拒绝覆盖。另出 `tv-no-test.m3u`（不含测试频道）；`--exclude-test` 同效。`--epg <XMLTV>` 生成 epg.xml 并回填台标，`--logo-template` 台标模板，`--state` 跨轮测活状态。

订阅地址：
- `https://raw.githubusercontent.com/funwukong/tv-search/main/tv.m3u`
- `https://raw.githubusercontent.com/funwukong/tv-search/main/tv.txt`
