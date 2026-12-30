import unittest
from tvsearch import core

class ClassifyTest(unittest.TestCase):
    def test_six_groups(self):
        cases = [
            ("TVB翡翠台", "", "香港频道"), ("凤凰卫视中文台", "", "香港频道"),
            ("东森新闻", "", "台湾频道"), ("澳视澳门", "", "澳门频道"),
            ("TVBS新闻", "", "台湾频道"), ("NOW新闻", "", "香港频道"),
            ("澳门莲花", "", "澳门频道"), ("无名台", "香港", "香港频道"),
            ("无名台", "台湾", "台湾频道"), ("无名台", "澳门", "澳门频道"),
            ("CCTV1综合", "", "中央"), ("CCTV-5+体育赛事", "", "中央"), ("CGTN", "", "中央"),
            ("湖南卫视", "", "卫视"), ("浙江卫视", "", "卫视"),
            ("CCTV-4K超高清", "", "4K频道"), ("广东4K", "", "广东地方频道"),
            ("CNN", "", "美国频道"), ("BBC World News", "", "新闻频道"),
            ("广东卫视", "", "卫视"), ("珠江频道", "", "广东地方频道"),
            ("深圳卫视", "", "卫视"), ("广州新闻", "", "广东地方频道"),
            ("电影频道", "", "影视频道"), ("成人频道", "", "测试频道"),
            ("无名台", "港澳台", "台湾频道"), ("无名台", "国外新闻", "国际其他"),
            # 地方扩展：东方/江苏/湖南卫视不归地方、留卫视组
            ("东方卫视", "", "卫视"), ("江苏卫视", "", "卫视"), ("湖南卫视", "", "卫视"),
            ("上海新闻综合", "", "上海地方频道"), ("第一财经", "", "财经频道"),
            ("江苏新闻", "", "江苏地方频道"), ("南京新闻综合", "", "江苏地方频道"),
            ("湖南经视", "", "湖南地方频道"), ("长沙新闻", "", "湖南地方频道"),
            ("CNA", "", "新加坡频道"), ("Channel 8", "", "新加坡频道"),
            ("Mediacorp Suria", "", "新加坡频道"),
            ("TV3 (Malaysia)", "", "马来西亚频道"), ("Astro Awani", "", "马来西亚频道"),
            ("Bernama TV", "", "马来西亚频道"), ("马来西亚新闻", "", "马来西亚频道"),
            ("Astro AEC", "台湾", "马来西亚频道"), ("CH8", "", "新加坡频道"),
            # 同名误分类回归
            # 全分类：所有国家地区全取，不分中文/非中文
            ("TV3 (Algeria)", "", "阿尔及利亚频道"), ("TV9 Bangla", "", "孟加拉频道"),
            ("Channel 5 (Ukraine)", "", "乌克兰频道"), ("Radio Uno Tacna", "", "国际其他"),
            ("Xinjiang TV 1", "", core.FILTERED_GROUP), ("BBC", "台湾", "英国频道"), ("BBC News", "", "新闻频道"), ("CNBC", "", "财经频道"),
            ("CNN", "港澳台", "美国频道"), ("HBO家庭", "台湾", "美国频道"),
            ("Disney Channel", "", "美国频道"), ("Sky News", "", "英国频道"),
            ("DW News", "", "新闻频道"), ("DW中文", "", "德国频道"),
            ("France 24", "", "法国频道"), ("France 24中文", "", "法国频道"),
            ("NHK World", "", "日本频道"), ("NHK新闻资讯台", "", "新闻频道"),
            ("KBS World", "", "韩国频道"), ("韩国电影1", "", "韩国频道"),
            ("Arirang TV", "港澳台", "韩国频道"),
            ("ABC News Australia", "", "新闻频道"),
            ("内蒙古新闻综合", "", core.FILTERED_GROUP), ("杭州明珠", "", core.FILTERED_GROUP),
            ("东方卫视", "央视卫视", "卫视"), ("湖南卫视", "央视", "卫视"),
            # 日本成人台单独分组（18+）；裸 NSFW/国外成人不进本组
            ("V Paradise", "CS放送", "日本成人台"), ("Pigoo (NSFW)", "CS", "日本成人台"),
            ("おとなの歓楽街 by MEN’S NECO", "RAKUTEN", "日本成人台"),
            ("セクシーエンタメチャンネル", "", "日本成人台"),
            ("刺激ストロング", "", "日本成人台"),
            ("アイドル・グラビア", "", "日本成人台"),
            ("日本成人频道", "", "日本成人台"),
            ("Japanese Adult TV", "", "日本成人台"),
            ("TV Asahi (NSFW)", "Tokyo", "日本频道"),
            ("刺激ストロングSPORTS", "", "日本频道"),
            ("Playboy", "ADULTO", "测试频道"), ("成人频道", "", "测试频道"),
            # 台湾松视系列台列为测试频道；欧美版/天美/松潘不进本组
            ("松視1台", "測試頻道_0799", "台湾松视台"), ("松视3台", "", "台湾松视台"),
            ("彩虹E台", "測試頻道_0799", "台湾松视台"), ("彩虹電影", "", "台湾松视台"),
            ("彩虹K頻道", "", "台湾松视台"), ("香蕉台HD", "", "台湾松视台"),
            ("潘朵啦玩美台", "", "台湾松视台"), ("潘朵啦粉紅台", "", "台湾松视台"),
            ("惊艳台", "", "台湾松视台"),
            # 池田点名补齐：彩虹台/潘朵拉频道/惊艳台/极限电影含繁体
            ("彩虹台", "", "台湾松视台"), ("彩虹頻道", "", "台湾松视台"),
            ("彩虹E台", "", "台湾松视台"), ("彩虹電影", "", "台湾松视台"),
            ("香蕉台", "", "台湾松视台"), ("潘朵拉频道", "", "台湾松视台"),
            ("潘朵拉頻道", "", "台湾松视台"), ("潘朵啦頻道", "", "台湾松视台"),
            ("驚艷台", "", "台湾松视台"), ("驚豔台HD", "測試頻道_0799", "台湾松视台"),
            ("潘朵拉粉红", "", "台湾松视台"), ("潘朵拉粉紅", "", "台湾松视台"),
            ("极限电影", "", "台湾松视台"), ("極限電影", "", "台湾松视台"),
            ("極限电影台", "測試頻道_0799", "台湾松视台"),
            ("彩虹k频道", "", "台湾松视台"), ("彩虹K頻道", "", "台湾松视台"),
            ("松视1欧美版", "", "测试频道"), ("松视天美086", "", "测试频道"),
            ("松潘新闻综合", "地方频道", core.FILTERED_GROUP),
        ]
        for name, group, want in cases:
            self.assertEqual(core.classify(name, group), want, name)

    def test_default_full_category_no_template(self):
        from tvsearch import cli
        tpl=cli.load_template(); self.assertFalse(tpl.hybrid); self.assertGreater(len(tpl.entries),3000)
        self.assertLess(core.GROUP_ORDER.index("中央"),
                        core.GROUP_ORDER.index("时尚频道"))
        self.assertLess(core.GROUP_ORDER.index("时尚频道"),
                        core.GROUP_ORDER.index("测试频道"))

    def test_cctv5_not_plus(self):
        self.assertNotEqual(core.normalize_name("CCTV-5"), core.normalize_name("CCTV5+"))
        self.assertEqual(core.normalize_name("CCTV-13 新闻"), core.normalize_name("CCTV-13 (720p)"))
        self.assertEqual(core.normalize_name("松視1台"), core.normalize_name("松视1台"))
        self.assertEqual(core.normalize_name("驚豔台HD"), core.normalize_name("惊艳台"))
        self.assertEqual(core.normalize_name("極限电影台"), core.normalize_name("极限电影台"))
        self.assertNotEqual(core.normalize_name("Channel 5 (Ukraine) (1080p)"),
                            core.normalize_name("Channel 5 (720p)"))

    def test_name_case_traditional_normalized(self):
        # 台名匹配忽略大小写/简繁/全角/分隔符差异，采更多活台不拆台
        for a, b in [("TVB翡翠台", "tvb翡翠台"), ("東森新聞台", "东森新闻台"),
                     ("緯來體育台", "纬来体育台"), ("龍華電影台", "龙华电影台"),
                     ("靖天歡樂台", "靖天欢乐台"), ("愛爾達體育台", "爱尔达体育台"),
                     ("江蘇衛視", "江苏卫视"), ("ＣＣＴＶ５", "CCTV5"),
                     ("Channel-5", "channel 5"), ("HBO電影台", "hbo电影台")]:
            self.assertEqual(core.normalize_name(a), core.normalize_name(b), (a, b))
        # 清单匹配同样归一：繁体台名命中清单简体台
        tpl = cli.load_template()
        self.assertIsNotNone(tpl.resolve("東森新聞台"))
        self.assertEqual(tpl.resolve("東森新聞台"), tpl.resolve("东森新闻台"))

    def test_template_group_not_hijacked_by_source_group(self):
        # 清单台出现在成人/新闻源分组里仍归清单组（央卫主台不进测试频道）
        tpl = cli.load_template()
        sources = [{"id": "s1", "name": "x", "enabled": True, "force_group": ""}]
        raw = {"s1": [
            core.RawChannel(name="CCTV-1综合", group="成人频道",
                            url="http://example.com/1.m3u8"),
            core.RawChannel(name="湖南卫视", group="新闻频道",
                            url="http://example.com/2.m3u8"),
            core.RawChannel(name="PORNBOX 1", group="ADULTO",
                            url="http://example.com/3.m3u8")]}
        got = {c["name"]: c["group"]
               for c in core.merge_channels(sources, raw, {}, template=tpl)}
        self.assertEqual(got["CCTV-1 综合"], "中央")
        self.assertEqual(got["湖南卫视"], "卫视")
        self.assertEqual(got["PORNBOX 1"], "测试频道")

def ch(name, group, n=8):
    return {"key": name, "name": name, "group": group, "tvg_id": "", "logo": "",
            "lines": [{"url": f"http://example.com/{name}/{i}.m3u8", "status": "ok",
                       "latency_ms": 100 + i * 10, "headers": {}, "checks": 1, "oks": 1,
                       "width": 1920, "height": 1080}
                      for i in range(n)]}

class Top5Test(unittest.TestCase):
    def test_best_five_sorted(self):
        c = ch("湖南卫视", "卫视", 8)
        c["lines"].reverse()
        best = core.best_lines(c)
        self.assertEqual(len(best), 8)  # 有多少条保留多少条
        self.assertEqual([l["latency_ms"] for l in best], [100, 110, 120, 130, 140, 150, 160, 170])

    def test_only_alive_lines_all_resolutions(self):
        # 只收测通活线：已证低于720P去掉，未知测通保留，不可测不收
        for group in ("中央", "卫视", "香港频道", "平台直播", "测试频道"):
            c = ch("测试台", group, 5)
            for line, h in zip(c["lines"], [1080, 720, 2160, None, 480]):
                line["height"] = h
            c["lines"][2]["status"] = "untestable"
            got = core.output_lines(c)
            self.assertEqual([l["height"] for l in got], [1080, 720, None], group)
        # 不限条数：活线全部保留
        c = ch("测试台", "香港频道", 8)
        for line, h in zip(c["lines"], [720, 1080, 2160, 1080, 1080, 1080, 1080, 720]):
            line.update(width=1920, height=h)
        got = core.output_lines(c)
        self.assertEqual(len(got), 8)

    def test_dead_unknown_excluded(self):
        c = ch("CCTV1", "中央", 3)
        c["lines"][0]["status"] = "dead"; c["lines"][1]["status"] = "unknown"
        got = core.output_lines(c)
        self.assertEqual(len(got), 1)  # 只收测通：dead/未测都不收
        self.assertEqual(got[0], c["lines"][2])

    def test_render_full_categories_and_top5(self):
        # 全分类：影视/国际其他输出，所有成人归并测试频道排最后全部显示
        channels = [ch("TVB翡翠台", "香港频道"), ch("电影频道", "影视频道"),
                    ch("无名台", "国际其他"), ch("成人台", "测试频道"),
                    ch("松視1台", "台湾松视台")]
        m3u = core.render_m3u(channels)
        self.assertIn("香港频道", m3u); self.assertIn("影视频道", m3u)
        self.assertIn("国际其他", m3u); self.assertIn('group-title="测试频道"', m3u)
        self.assertEqual(m3u.count("#EXTINF"), 40)
        # 测试频道在最后
        self.assertGreater(m3u.rindex('group-title="测试频道"'),
                           m3u.rindex('group-title="国际其他"'))
        txt = core.render_txt(channels)
        self.assertIn("香港频道,#genre#", txt); self.assertIn("影视频道,#genre#", txt)
        self.assertEqual(txt.count("测试频道,#genre#"), 1)
        self.assertEqual(txt.count("http://"), 40)

    def test_full_category_classify(self):
        cases = [
            ("五星体育", "", "体育频道"), ("华语电影", "", "影视频道"), ("金鹰卡通", "", "少儿频道"),
            ("Discovery探索", "", "纪实频道"), ("探索频道", "", "纪实频道"),
            ("动物星球频道", "", "纪实频道"), ("BBC Earth", "", "纪实频道"),
            ("湖南娱乐", "", "娱乐频道"), ("江苏综艺", "", "娱乐频道"),
            ("娱乐新闻台", "", "新闻频道"), ("时装频道", "", "时尚频道"),
            ("潮流频道", "", "时尚频道"), ("国家地理", "", "纪实频道"),
            ("MTV音乐", "", "美国频道"), ("音乐之声", "", "音乐频道"), ("四川新闻", "", core.FILTERED_GROUP),
            ("浙江新闻", "", core.FILTERED_GROUP), ("北京新闻", "", core.FILTERED_GROUP),
            ("财经频道", "", "财经频道"), ("购物频道", "", "生活频道"),
            ("教育频道", "", "教育频道"), ("国际频道", "", "国际其他"),
            ("Bein Sports Extra 2", "", "卡塔尔频道"),
            ("Asianet Movies", "", "印度频道"),
            ("KiKA", "", "德国频道"), ("Minika Go", "", "土耳其频道"),
            ("Fashion TV", "", "时尚频道"), ("时尚频道", "", "时尚频道"),
            ("Fashion TV India", "", "时尚频道"), ("Fashion TV Paris", "", "时尚频道"),
            ("ELLE TV", "", "时尚频道"), ("杭州西湖明珠", "", core.FILTERED_GROUP),
            ("明珠台", "", "香港频道"),
            ("虎牙直播", "", core.FILTERED_GROUP), ("经典电视剧轮播", "", core.FILTERED_GROUP),
            ("无名台", "", "国际其他"), ("无名台", "体育", "体育频道"),
            ("无名台", "电影", "影视频道"),
        ]
        for name, group, want in cases:
            self.assertEqual(core.classify(name, group), want, name)
        # 只收活线：suspect 线不收录，无活线整台不输出
        for group in ("地方频道", "中央", "测试频道"):
            c = ch("测试台", group, 2)
            for line in c["lines"]:
                line.update(status="suspect", width=None, height=None)
            self.assertEqual(core.output_lines(c), [], group)

    def test_source_suffix_group_ua_cap(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d, "plat.txt")
            f.write_text("游戏,#genre#\n" + "\n".join(
                f"主播{i},http://a.example.com/{i}.m3u8" for i in range(10)),
                encoding="utf-8")
            sources, raw = cli.load_sources(
                [f"{f}|group:平台直播|ua:okhttp/3.15|cap:3"])
            self.assertEqual(len(raw["s1"]), 3)
            self.assertEqual(sources[0]["force_group"], "平台直播")
            self.assertEqual(raw["s1"][0].headers.get("User-Agent"), "okhttp/3.15")
            channels = core.merge_channels(sources, raw, {})
            self.assertEqual(channels, [])  # 平台直播整源排除，只取电视直播

class SortingTest(unittest.TestCase):
    def test_central_first_group_and_inner_order(self):
        def c(name, group):
            x = ch(name, group, 1); return x
        channels = [c("松视1台", "测试频道"), c("台视", "台湾频道"),
                    c("NOW sports 10", "香港频道"), c("NOW sports 2", "香港频道"),
                    c("翡翠台", "香港频道"), c("湖南卫视", "卫视"),
                    c("天津卫视", "卫视"), c("东方卫视", "卫视"),
                    c("北京卫视", "卫视"), c("CCTV-11 戏曲", "中央"),
                    c("CCTV-2 财经", "中央"), c("CCTV-1 综合", "中央"),
                    c("CCTV-5+ 体育赛事", "中央"), c("CCTV-5 体育", "中央"),
                    c("CCTV-10 科教", "中央"), c("CGTN", "中央"),
                    c("CCTV-风云足球", "中央")]
        got = [(x["group"], x["name"]) for x in core.target_channels(channels)]
        self.assertEqual(got[:9], [("中央", "CCTV-1 综合"), ("中央", "CCTV-2 财经"),
                                   ("中央", "CCTV-5 体育"), ("中央", "CCTV-5+ 体育赛事"),
                                   ("中央", "CCTV-10 科教"), ("中央", "CCTV-11 戏曲"),
                                   ("中央", "CGTN"), ("中央", "CCTV-风云足球"),
                                   ("卫视", "北京卫视")])
        self.assertEqual([n for g, n in got if g == "卫视"],
                         ["北京卫视", "东方卫视", "天津卫视", "湖南卫视"])
        self.assertEqual([n for g, n in got if g == "香港频道"],
                         ["翡翠台", "NOW sports 2", "NOW sports 10"])
        self.assertEqual(got[-1][0], "测试频道")
        # render 不依赖入参顺序，中央组在香港组前、测试最后
        m3u = core.render_m3u(list(reversed(channels)))
        self.assertLess(m3u.index('group-title="中央"'),
                        m3u.index('group-title="香港频道"'))
        self.assertGreater(m3u.rindex('group-title="测试频道"'),
                           m3u.rindex('group-title="台湾频道"'))

class JapaneseAdultTest(unittest.TestCase):
    def test_only_alive_low_res_included(self):
        c = ch("V Paradise", "日本成人台", 3)
        for line, (w, h) in zip(c["lines"], [(1920, 1080), (1280, 720), (854, 480)]):
            line.update(width=w, height=h)
        self.assertEqual([l["height"] for l in core.output_lines(c)], [1080, 720])
        c = ch("Pigoo", "日本成人台", 2)
        for line, h in zip(c["lines"], [480, 576]):
            line.update(status="suspect", width=1024, height=h)
        self.assertEqual(core.output_lines(c), [])

    def test_render_separate_group_and_merge_nsfw(self):
        text = ("#EXTM3U\n#EXTINF:-1 group-title=\"CS\",Pigoo (NSFW)\n"
                "http://a.example.com/p.m3u8\n#EXTINF:-1,Pigoo\n"
                "http://b.example.com/p.m3u8\n")
        sources = [{"id": "s1", "name": "a", "enabled": True}]
        channels = core.merge_channels(sources, {"s1": core.parse_subscription(text)}, {})
        self.assertEqual(len(channels), 1)
        self.assertEqual(channels[0]["group"], "日本成人台")
        self.assertEqual(len(channels[0]["lines"]), 2)
        channels[0]["lines"][0].update(status="ok", width=1280, height=720)
        # 成人频道列为测试频道：对外显示名测试频道，内部分类仍日本成人台
        self.assertIn('group-title="测试频道"', core.render_m3u(channels))
        self.assertIn("测试频道,#genre#", core.render_txt(channels))
        self.assertNotIn("日本成人台", core.render_m3u(channels))
        self.assertNotIn("日本成人台", core.render_txt(channels))
        self.assertEqual(core.display_group("日本成人台"), "测试频道")
        self.assertEqual(len(core.search_channels(channels, "测试频道")), 1)
        # 台湾松视台同列测试频道，txt 与日本成人台合并一个分组头
        channels.append(ch("松視1台", "台湾松视台", 2))
        self.assertIn('group-title="测试频道"', core.render_m3u(channels))
        self.assertNotIn("台湾松视台", core.render_m3u(channels))
        self.assertEqual(core.render_txt(channels).count("测试频道,#genre#"), 1)
        self.assertEqual(core.display_group("台湾松视台"), "测试频道")
        self.assertEqual(len(core.search_channels(channels, "测试频道")), 2)

class SearchMergeTest(unittest.TestCase):
    def test_search_and_merge(self):
        text1 = "#EXTM3U\n#EXTINF:-1 group-title=\"卫视\",湖南卫视HD\nhttp://a.example.com/hn.m3u8\n#EXTINF:-1,CCTV1\nhttp://a.example.com/c1.m3u8\n"
        text2 = "卫视,#genre#\n湖南卫视,http://b.example.com/hn.m3u8\n"
        sources = [{"id": "s1", "name": "a", "enabled": True}, {"id": "s2", "name": "b", "enabled": True}]
        raw = {"s1": core.parse_subscription(text1), "s2": core.parse_subscription(text2)}
        channels = core.merge_channels(sources, raw, {})
        hits = core.search_channels(core.target_channels(channels), "湖南")
        self.assertEqual(len(hits), 1)
        self.assertEqual(len(hits[0]["lines"]), 2)
        self.assertEqual(hits[0]["group"], "卫视")

if __name__ == "__main__":
    unittest.main()

# ---------- 搜索后生成订阅 ----------
import json, pathlib, tempfile, threading, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from tvsearch import cli

class SubscriptionTest(unittest.TestCase):
    def test_urls_forms(self):
        urls = cli.subscription_urls(host="192.168.1.10", port=34511)
        self.assertEqual(urls, [("订阅地址", "http://192.168.1.10:34511/live.m3u",
                                 "http://192.168.1.10:34511/live.txt")])
        urls = cli.subscription_urls(token="a b", public_url="https://tv.example.com/")
        self.assertEqual(urls[0][1], "https://tv.example.com/live.m3u?token=a%20b")
        self.assertEqual(urls[0][2], "https://tv.example.com/live.txt?token=a%20b")

    def test_write_subscription_files(self):
        with tempfile.TemporaryDirectory() as d:
            target = [ch("湖南卫视", "卫视", 8), ch("CCTV1", "中央", 2)]
            report = cli.write_subscription(target, d, top=5, sources=["x"], keyword="湖南")
            self.assertEqual(report["total_lines"], 10)  # 卫视分档10线内8 + 中央2
            m3u = pathlib.Path(d, "live.m3u").read_text(encoding="utf-8")
            self.assertEqual(m3u.count("#EXTINF"), 10)
            self.assertIn("卫视,#genre#", pathlib.Path(d, "live.txt").read_text(encoding="utf-8"))
            self.assertEqual(json.loads(pathlib.Path(d, "report.json").read_text())["keyword"], "湖南")
            self.assertFalse(list(pathlib.Path(d).glob("*.tmp")))

    def _serve(self, directory, token=""):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), cli.make_handler(directory, token))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown); self.addCleanup(srv.server_close)
        return f"http://127.0.0.1:{srv.server_address[1]}"

    def test_serve_endpoints_only(self):
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, "live.m3u").write_text("#EXTM3U\n", encoding="utf-8")
            pathlib.Path(d, "live.txt").write_text("卫视,#genre#\n", encoding="utf-8")
            pathlib.Path(d, "report.json").write_text("{}", encoding="utf-8")
            base = self._serve(d)
            with urllib.request.urlopen(base + "/live.m3u") as r:
                self.assertEqual(r.status, 200)
                self.assertIn("mpegurl", r.headers["Content-Type"])
                self.assertEqual(r.read().decode(), "#EXTM3U\n")
            with urllib.request.urlopen(base + "/live.txt") as r:
                self.assertIn("卫视", r.read().decode())
            for path in ("/report.json", "/../live.m3u", "/nope", "/live.m3u/extra"):
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(base + path)
                self.assertEqual(cm.exception.code, 404, path)
            req = urllib.request.Request(base + "/live.m3u", method="HEAD")
            with urllib.request.urlopen(req) as r:
                self.assertEqual(r.status, 200); self.assertEqual(r.read(), b"")
            req = urllib.request.Request(base + "/live.m3u", data=b"x", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 405)

    def test_serve_token(self):
        with tempfile.TemporaryDirectory() as d:
            pathlib.Path(d, "live.m3u").write_text("#EXTM3U\n", encoding="utf-8")
            base = self._serve(d, token="secret1")
            for path in ("/live.m3u", "/live.m3u?token=wrong"):
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(base + path)
                self.assertEqual(cm.exception.code, 403, path)
            with urllib.request.urlopen(base + "/live.m3u?token=secret1") as r:
                self.assertEqual(r.status, 200)

class SpecifiedSourcesTest(unittest.TestCase):
    """2026-12-24 池田指定 12 源：多分类 only 限定、TVBox lives、国内源判定。"""
    def test_tvbox_live_urls(self):
        text = '{"lives":[{"name":"1号","type":0,"url":"https://x.example.com/ZB.TXT"},' \
               '{"name":"dup","url":"https://x.example.com/ZB.TXT"},' \
               '{"name":"bad","url":"clan://localhost/a.txt"}]}'
        self.assertEqual(core.tvbox_live_urls(text), ["https://x.example.com/ZB.TXT"])
        self.assertEqual(core.tvbox_live_urls("#EXTM3U\n"), [])
        self.assertEqual(core.tvbox_live_urls("not json"), [])

    def test_only_multi_group_and_tvbox_follow(self):
        with tempfile.TemporaryDirectory() as d:
            adult = pathlib.Path(d, "adult.m3u")
            adult.write_text(
                "#EXTM3U\n"
                "#EXTINF:-1,松視1台\nhttp://a.example.com/s1.m3u8\n"
                "#EXTINF:-1,ADULT 7/24 | JAPAN 1\nhttp://a.example.com/j1.m3u8\n"
                "#EXTINF:-1,TVB翡翠台\nhttp://a.example.com/tvb.m3u8\n"
                "#EXTINF:-1,Some Adult\nhttp://a.example.com/x.m3u8\n",
                encoding="utf-8")
            sub = pathlib.Path(d, "zb.txt")
            sub.write_text("卫视,#genre#\n湖南卫视,http://b.example.com/hn.m3u8\n",
                           encoding="utf-8")
            cfg = pathlib.Path(d, "live.json")
            cfg.write_text(json.dumps({"lives": [{"name": "1号", "url": str(sub)}]}),
                           encoding="utf-8")
            # lives 子源为本地路径时 _fetch_text 走文件读取（测试形态）
            orig = core.tvbox_live_urls
            core.tvbox_live_urls = lambda t: [str(sub)] if "lives" in t else orig(t)
            try:
                sources, raw = cli.load_sources(
                    [f"{adult}|only:日本成人台,台湾松视台", str(cfg)])
            finally:
                core.tvbox_live_urls = orig
            names = [rc.name for rc in raw["s1"]]
            self.assertEqual(sorted(names), ["ADULT 7/24 | JAPAN 1", "松視1台"])
            self.assertEqual([rc.name for rc in raw["s2"]], ["湖南卫视"])

    def test_only_raw_group_with_template(self):
        # atsushi444/adult：只取 ADULTO 源分组的 24/7 直播频道，
        # 点播标题组不采集；成人整源强制测试频道
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "adult.m3u")
            p.write_text(
                "#EXTM3U\n"
                "#EXTINF:-1 group-title=\"ADULTO\",ADULT 7/24 | PORN HOUSE 1\n"
                "http://a.example.com/live1.m3u8\n"
                "#EXTINF:-1 group-title=\"DAHLIA\",DLDSS-579 娼婦 美咲かんな\n"
                "http://a.example.com/vod1.m3u8\n",
                encoding="utf-8")
            tpl = cli.load_template()
            sources, raw = cli.load_sources(
                [f"{p}|only:ADULTO|group:测试频道|cap:100"], template=tpl)
            self.assertEqual([rc.name for rc in raw["s1"]],
                             ["ADULT 7/24 | PORN HOUSE 1"])
            channels = core.merge_channels(sources, raw, {}, template=tpl)
            self.assertEqual([c["group"] for c in channels], ["测试频道"])

    def test_exclude_password_entries_and_groups(self):
        # zbdsj0515：|exclude:密码 剔除「频道密码」条目与
        # 「捐赠获取密码」分组整批，正常台保留
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "live.txt")
            p.write_text(
                "港澳台,#genre#\n"
                "频道密码,https://a.example.com/pw.m3u8\n"
                "凤凰中文,https://a.example.com/fh.m3u8\n"
                "付费频道(捐赠5元获取密码),#genre#\n"
                "翡翠台,https://a.example.com/tvb.m3u8\n",
                encoding="utf-8")
            sources, raw = cli.load_sources([f"{p}|exclude:密码"])
            self.assertEqual([rc.name for rc in raw["s1"]], ["凤凰中文"])

    def test_domestic_source_keywords(self):
        for src in ("https://raw.githubusercontent.com/Supprise0901/TVBox_live/main/live.txt",
                    "https://raw.githubusercontent.com/zilong7728/Collect-IPTV/main/best_sorted.m3u8",
                    "https://raw.githubusercontent.com/iTCoffe/Collect-iTV/main/KuTV.m3u",
                    "https://raw.githubusercontent.com/ljlfct01/ljlfct01.github.io/main/zb",
                    "https://raw.githubusercontent.com/isw866/iptv/main/dazuiv4.m3u"):
            self.assertTrue(core.is_domestic_line(
                {"url": "http://a.example.com/x.m3u8", "source_name": src}), src)
        for src in ("https://raw.githubusercontent.com/judy-gotv/iptv/main/smart.m3u",
                    "https://raw.githubusercontent.com/BuddyChewChew/My-Streams/main/tv.m3u"):
            self.assertFalse(core.is_domestic_line(
                {"url": "http://a.example.com/x.m3u8", "source_name": src}), src)

class SourceCapTest(unittest.TestCase):
    def test_oversize_source_truncated(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d, "big.txt")
            p.write_text("卫视,#genre#\n" + "\n".join(
                f"湖南卫视{i},http://a.example.com/{i}.m3u8" for i in range(10)),
                encoding="utf-8")
            orig = cli.MAX_SOURCE_CHANNELS
            cli.MAX_SOURCE_CHANNELS = 3
            try:
                _sources, raw = cli.load_sources([str(p)])
            finally:
                cli.MAX_SOURCE_CHANNELS = orig
            self.assertEqual(len(raw["s1"]), 3)

class FullCategoryMergeTest(unittest.TestCase):
    """全分类：国外非中文台按国家地区收录，整源强制分类不覆盖地区组。"""
    def test_foreign_included_and_force_rules(self):
        sources = [{"id": "s1", "name": "a", "enabled": True, "force_group": "体育频道"},
                   {"id": "s2", "name": "b", "enabled": True, "force_group": "平台直播"}]
        raw = {"s1": core.parse_subscription(
                   "体育,#genre#\nBein Sports,http://a.example.com/bein.m3u8\n"
                   "五星体育,http://a.example.com/wx.m3u8\n"),
               "s2": core.parse_subscription(
                   "直播,#genre#\nSomeStreamer,http://b.example.com/s.m3u8\n")}
        channels = core.merge_channels(sources, raw, {})
        by_name = {c["name"]: c["group"] for c in channels}
        self.assertEqual(by_name["Bein Sports"], "卡塔尔频道")
        self.assertEqual(by_name["五星体育"], "体育频道")
        self.assertNotIn("SomeStreamer", by_name)  # 平台直播排除
        target = core.target_channels(channels)
        self.assertIn("Bein Sports", [c["name"] for c in target])
        for c in target:
            for line in c["lines"]:
                line.update(status="ok", width=1920, height=1080)
        self.assertIn("Bein", core.render_m3u(target))
        self.assertIn("Bein", core.render_txt(target))

class Mp4FilterTest(unittest.TestCase):
    """mp4 直链直接过滤：不建台、不检测、不输出（电影/轮播点播文件）。"""
    def test_mp4_filtered(self):
        for url in ("http://a.example.com/movie.mp4",
                    "http://a.example.com/movie.MP4?token=x",
                    "https://a.example.com/v/1.mp4#frag"):
            self.assertTrue(core.is_mp4_url(url), url)
        for url in ("http://a.example.com/live.m3u8",
                    "http://a.example.com/mp4/live.m3u8",
                    "http://a.example.com/live.flv"):
            self.assertFalse(core.is_mp4_url(url), url)
        sources = [{"id": "s1", "name": "a", "enabled": True}]
        raw = {"s1": core.parse_subscription(
            "轮播,#genre#\n电影甲,http://a.example.com/a.mp4\n"
            "湖南卫视,http://a.example.com/hn.mp4\n"
            "湖南卫视,http://a.example.com/hn.m3u8\n")}
        channels = core.merge_channels(sources, raw, {})
        self.assertEqual([c["name"] for c in channels], ["湖南卫视"])
        self.assertEqual([l["url"] for l in channels[0]["lines"]],
                         ["http://a.example.com/hn.m3u8"])
        # 手工构造的 mp4 线也不输出
        c = ch("电影乙", "轮播频道", 2)
        c["lines"][0]["url"] = "http://a.example.com/b.mp4"
        self.assertEqual(len(core.output_lines(c)), 1)
        c["lines"][1]["url"] = "http://a.example.com/c.mp4?x=1"
        self.assertEqual(core.output_lines(c), [])

class NonTvFilterTest(unittest.TestCase):
    """只取电视直播：平台/轮播/歌手MV/点播标题排除，成人直播频道保留。"""
    def test_non_tv_filtered(self):
        cases = [
            ("都市OL的情事-希崎杰西嘉", "测试频道", "https://t33.cdn2020.com/video/m3u8/2024/03/31/x/index.m3u8"),
            ("1本道_2", "测试频道", "https://vip4.ddyunbo.com/20210209/x/index.m3u8"),
            ("歌手2026 加更版第1期：齐豫连线", "歌手2026", "http://mgtv.ottiptv.cc/vod/1"),
            ("三国演义", "影视频道", "https://live.metshop.top/huya/11602081"),
            ("一片住着熊的森林1", "纪实频道", "http://newcntv.qcloudcdn.com/asp/hls/1200/x/default/y"),
            ("主播甲", "平台直播", "http://a.example.com/1.m3u8"),
            ("某歌手 - 某歌曲 MV", "MV", "http://a.example.com/2.m3u8"),
            # 体育集锦点播（kyp126 My Sport Highlights）：mp4 与
            # kind=highlights 观看接口都不是电视直播
            ("NEW-MCI", "1227",
             "https://dasfootball.com/api/members/watch/bsd-1/?kind=highlights"),
            ("IPS-BRE", "1227", "https://cdn.example.com/video/mp4/x.mp4"),
            ("足球集锦", "体育频道", "http://a.example.com/h.m3u8"),
            # 番号型点播标题（atsushi444 adult2），标题短段空格切分不漏检
            ("DLDSS-579 娼婦 今夜抱かれます 美咲かんな", "DAHLIA",
             "http://a.example.com/d.m3u8"),
            ("XJX-0911.约炮公司的同事", "ASIATICO", "http://a.example.com/x.m3u8"),
        ]
        for name, group, url in cases:
            self.assertTrue(core.is_non_tv_entry(name, group, url), name)
        for name, group, url in [
            ("湖南卫视", "轮播", "http://a.example.com/hn.m3u8"),
            ("松视1台", "测试频道", "http://a.example.com/88"),
            ("Fashion TV", "时尚频道", "http://a.example.com/f.m3u8"),
            ("华语电影", "影视频道", "http://a.example.com/m.m3u8"),
            ("beIN Sports 1", "SPORT", "http://a.example.com/bein.m3u8"),
        ]:
            self.assertFalse(core.is_non_tv_entry(name, group, url), name)

    def test_roku_comma_separated_extinf_attrs(self):
        # BuddyChewChew fast-channels roku：属性间逗号分隔的非标准
        # EXTINF，台名/分组不得被属性串污染
        text = ("#EXTM3U\n"
                "#EXTINF:-1 tvg-id=\"abc\", tvg-name=\"Scripps News\", "
                "tvg-logo=\"https://img.example.com/a.jpg\", "
                "group-title=\"News\",Scripps News\n"
                "https://a.example.com/scripps.m3u8\n")
        ch = core.parse_subscription(text)
        self.assertEqual(len(ch), 1)
        self.assertEqual(ch[0].name, "Scripps News")
        self.assertEqual(ch[0].group, "News")

class ClassifyNormTest(unittest.TestCase):
    def test_display_name_and_order(self):
        self.assertEqual(core.display_name("CCTV6"), "CCTV-6")
        self.assertEqual(core.display_name("CCTV17"), "CCTV-17 农业农村")
        self.assertEqual(core.display_name("上海卫视"), "东方卫视")
        self.assertEqual(core.display_name("新聞頻道"), "新闻频道")
        self.assertEqual(core.classify("CHC动作电影", "中央"), "影视频道")
        self.assertEqual(core.classify("SkyNews", ""), "英国频道")
        order = core.GROUP_ORDER
        self.assertLess(order.index("时尚频道"), order.index("生活频道"))
        self.assertLess(order.index("音乐频道"), order.index("新加坡频道"))
        self.assertEqual(order[-2], "测试频道")

class BlockedHostTest(unittest.TestCase):
    """失效地址 194.147.100.152：提取排除、不测活、不输出。"""
    def test_blocked_filtered(self):
        self.assertTrue(core.is_blocked_url("http://194.147.100.152/jsy/p3.php/?id=x"))
        self.assertTrue(core.is_blocked_url("https://194.147.100.152:8443/a.m3u8"))
        self.assertFalse(core.is_blocked_url("http://194.147.100.153/a.m3u8"))
        sources = [{"id": "s1", "name": "a", "enabled": True}]
        raw = {"s1": core.parse_subscription(
            "中央,#genre#\nCCTV-1,http://194.147.100.152/a.m3u8\n"
            "CCTV-1,http://a.example.com/c1.m3u8\n")}
        channels = core.merge_channels(sources, raw, {})
        self.assertEqual([l["url"] for l in channels[0]["lines"]],
                         ["http://a.example.com/c1.m3u8"])
        c = ch("CCTV-1", "中央", 2)
        c["lines"][0]["url"] = "http://194.147.100.152/b.m3u8"
        self.assertEqual(len(core.output_lines(c)), 1)

class AdultLeakRegressionTest(unittest.TestCase):
    def test_tv_asahi_not_japanese_adult(self):
        self.assertNotEqual(core.classify("TV Asahi (NSFW) (Primehome)", "Japan"),
                            "日本成人台")
        self.assertEqual(core.classify("ADULT 7/24 | JAPAN 1", "Adult"), "日本成人台")

    def test_variant_names_merge(self):
        self.assertEqual(core.normalize_name("セクシーエンタメチャンネル (その他（年齢制限）) [R15+]"),
                         core.normalize_name("セクシーエンタメチャンネル"))
        self.assertEqual(core.normalize_name("潘朵啦高畫質玩美台"),
                         core.normalize_name("潘朵啦玩美台"))

class ChannelTemplateTest(unittest.TestCase):
    """只按列表提取；别名/正则重叠的路线并入列表频道；列表外不进。"""
    LIST = "【中央】\nCCTV1\nCCTV5+\n【香港频道】\n翡翠台\n【测试频道】\nADULT 1\n"
    ALIAS = ("CCTV-1,re:(?i)^\\s*CCTV[-\\s_]*0?1(?![0-9Kk+])"
             "(?:[-_\\s].*)?$,央视综合,CCTV-01咪咕\n"
             "翡翠台,无线翡翠,Jade\n"
             "不在列表台,某别名台\n")

    def test_resolve(self):
        t = core.ChannelTemplate(self.LIST, self.ALIAS)
        self.assertEqual(t.resolve("CCTV1"), ("CCTV1", "中央"))
        self.assertEqual(t.resolve("央视综合"), ("CCTV1", "中央"))
        self.assertEqual(t.resolve("CCTV-01咪咕"), ("CCTV1", "中央"))
        self.assertEqual(t.resolve("无线翡翠"), ("翡翠台", "香港频道"))
        self.assertIsNone(t.resolve("某别名台"))
        self.assertIsNone(t.resolve("平台主播甲"))

    def test_merge_only_listed_alias_routes_added(self):
        t = core.ChannelTemplate(self.LIST, self.ALIAS)
        sources = [{"id": "s1", "name": "a", "enabled": True,
                    "force_group": "平台直播"}]
        raw = {"s1": core.parse_subscription(
            "央视,#genre#\nCCTV1,http://a.example.com/1.m3u8\n"
            "央视综合,http://a.example.com/2.m3u8\n"
            "无线翡翠,http://a.example.com/3.m3u8\n"
            "平台主播甲,http://a.example.com/4.m3u8\n"
            "ADULT 1,http://a.example.com/5.m3u8\n")}
        channels = core.merge_channels(sources, raw, {}, template=t)
        by_name = {c["name"]: c for c in channels}
        self.assertEqual(set(by_name), {"CCTV-1 综合", "翡翠台", "ADULT 1"})
        self.assertEqual(len(by_name["CCTV-1 综合"]["lines"]), 2)
        self.assertEqual(by_name["翡翠台"]["group"], "香港频道")
        self.assertEqual(by_name["ADULT 1"]["group"], "测试频道")

    def test_adult_live_bypasses_template_gate(self):
        # 测试频道放宽清单门控：清单外成人直播台收录归测试频道，
        # 点播标题仍过滤，其它清单外台仍不进
        t = core.ChannelTemplate(self.LIST, self.ALIAS)
        sources = [{"id": "s1", "name": "adult", "enabled": True,
                    "force_group": "测试频道"},
                   {"id": "s2", "name": "b", "enabled": True, "force_group": ""}]
        raw = {"s1": core.parse_subscription(
                   "清单外成人台,http://a.example.com/1.m3u8\n"
                   "都市OL的情事-希崎杰西嘉,https://t33.cdn2020.com/video/m3u8/2024/03/31/x/index.m3u8\n"),
               "s2": core.parse_subscription(
                   "成人频道,http://a.example.com/2.m3u8\n"
                   "平台主播甲,http://a.example.com/3.m3u8\n")}
        channels = core.merge_channels(sources, raw, {}, template=t)
        by_name = {c["name"]: c for c in channels}
        self.assertEqual(set(by_name), {"清单外成人台", "成人频道"})
        self.assertTrue(all(c["group"] == "测试频道" for c in channels))

    def test_music_fashion_bypass_template_gate(self):
        # 音乐/时尚/纪实同放宽：清单外相关直播台收录归对应组，MV点播仍过滤
        t = core.ChannelTemplate(self.LIST, self.ALIAS)
        sources = [{"id": "s1", "name": "b", "enabled": True, "force_group": ""}]
        raw = {"s1": core.parse_subscription(
            "音乐,#genre#\n清单外音乐台,http://a.example.com/1.m3u8\n"
            "时尚,#genre#\n清单外时尚台,http://a.example.com/2.m3u8\n"
            "纪实,#genre#\n清单外纪实台,http://a.example.com/4.m3u8\n"
            "娱乐,#genre#\n清单外娱乐台,http://a.example.com/5.m3u8\n"
            "MV点播,#genre#\n某歌手MV精选,http://a.example.com/3.m3u8\n")}
        channels = core.merge_channels(sources, raw, {}, template=t)
        by_name = {c["name"]: c["group"] for c in channels}
        self.assertEqual(by_name, {"清单外音乐台": "音乐频道",
                                   "清单外时尚台": "时尚频道",
                                   "清单外纪实台": "纪实频道",
                                   "清单外娱乐台": "娱乐频道"})


class CanonicalCentralSatelliteTest(unittest.TestCase):
    def test_canonical(self):
        cases = {"CCTV1综合":"CCTV-1 综合","CCTV-17":"CCTV-17 农业农村",
                 "CCTV-4 K":"CCTV-4K","CCTV-8K超高清":"CCTV-8K",
                 "CGTN":"CGTN英语","CGTN西语":"CGTN西班牙语",
                 "CGTN Documentary":"CGTN纪录","CGTN俄语":"CGTN俄语",
                 "CETV2":"CETV-2","中国教育1台":"CETV-1",
                 "央视风云剧场":"CCTV-风云剧场","风云剧场":"CCTV-风云剧场",
                 "福建海峡卫视":"海峡卫视","农林卫视":"中国农林卫视"}
        for raw, want in cases.items():
            self.assertEqual(core.display_name(raw), want, raw)
            self.assertEqual(core.normalize_name(raw), want.replace(" ",""), raw)
    def test_central_not_by_group(self):
        self.assertNotEqual(core.classify("湖南经视", "央视卫视"), "中央")
        self.assertEqual(core.classify("山东卫视", ""), "卫视")
        self.assertEqual(core.classify("CGTN俄语", ""), "中央")


class HybridListTest(unittest.TestCase):
    def test_gated_groups(self):
        tpl = core.ChannelTemplate("【中央】\nCCTV-1\n【卫视】\n山东卫视\n【江苏地方频道】\n南京新闻综合\n【地方频道】\n山东综艺\n", "")
        tpl.hybrid = True
        src=[{"id":"s1","name":"x","enabled":True}]
        raw={"s1":[core.RawChannel("CCTV1综合","http://a/1.m3u8","央视"),
                   core.RawChannel("湖南卫视","http://a/2.m3u8","卫视"),
                   core.RawChannel("TVB翡翠台","http://a/3.m3u8","香港"),
                   core.RawChannel("南京新闻综合","http://a/4.m3u8","地方"),
                   core.RawChannel("苏州新闻综合","http://a/5.m3u8","地方"),
                   core.RawChannel("山东综艺","http://a/6.m3u8","地方")]}
        chs=core.merge_channels(src,raw,{},template=tpl)
        names={c["name"] for c in chs}
        self.assertIn("CCTV-1 综合",names); self.assertIn("TVB翡翠台",names)
        self.assertIn("南京新闻综合",names)
        self.assertNotIn("湖南卫视",names); self.assertNotIn("苏州新闻综合",names)
        self.assertNotIn("山东综艺",names)  # 去掉地方组：其它地方台不收录


class RobustLinesTest(unittest.TestCase):
    def test_dedupe_and_host_diversity(self):
        c = ch("翡翠台", "香港频道", 6)
        for i, l in enumerate(c["lines"]):
            l["url"] = f"http://{'a' if i < 5 else 'b'}.example.com/{i}.m3u8"
            l["latency_ms"] = 100 + i
        c["lines"].append(dict(c["lines"][0]))  # 重复 URL 去重
        got = core.output_lines(c, 5)
        self.assertEqual(len(got), 5)
        self.assertIn("b.example.com", got[1]["url"])  # host 多样化优先

    def test_untestable_fallback_and_tvbus(self):
        c = ch("翡翠台", "香港频道", 1)
        c["lines"][0].update(status="untestable", url="tvbus://abc")
        self.assertEqual(len(core.output_lines(c)), 1)
        res = core.check_line({"url": "tvbus://abc", "headers": {}})
        self.assertEqual(res["status"], "untestable")

    def test_mybox_source_extinf_comma_attrs(self):
        # passwd.bond myiptv：-1,属性 非标准 EXTINF + mybox:// 线
        text = ("#EXTM3U\n"
                "#EXTINF:-1,tvg-id=\"CCTV1\" tvg-name=\"CCTV1\" "
                "group-title=\"央视\",CCTV1\n"
                "mybox://token/cctv1\n"
                "#EXTINF:-1,CCTV2\nhttp://a.example.com/c2.m3u8\n")
        raw = core.parse_subscription(text)
        self.assertEqual([(r.name, r.group, r.tvg_id) for r in raw],
                         [("CCTV1", "央视", "CCTV1"), ("CCTV2", "", "")])
        res = core.check_line({"url": raw[0].url, "headers": {}})
        self.assertEqual(res["status"], "untestable")

    def test_decode_gbk(self):
        self.assertEqual(core.decode_text("湖南卫视".encode("gbk")), "湖南卫视")

    def test_exclude_test_and_tvg_fallback(self):
        channels = [ch("成人台", "测试频道", 1), ch("湖南卫视", "卫视", 1)]
        m3u = core.render_m3u(channels, exclude_test=True)
        self.assertNotIn("成人台", m3u)
        self.assertIn('tvg-id="', m3u)
        self.assertNotIn('tvg-id=""', m3u)

    def test_report_missing_and_redact(self):
        with tempfile.TemporaryDirectory() as d:
            c = ch("无名台", "香港频道", 1)
            c["lines"][0]["status"] = "suspect"
            c["lines"][0]["error"] = "HTTP 403"
            report = cli.write_subscription(
                [c], d, top=5, sources=["https://x.example.com/a.m3u?token=secret"])
            self.assertEqual(report["missing_count"], 1)
            self.assertNotIn("secret", json.dumps(report))
            self.assertIn("generated_at", report)

class GuardByChannelsTest(unittest.TestCase):
    def _guard(self):
        import importlib.util, pathlib
        spec = importlib.util.spec_from_file_location(
            "update_tv", pathlib.Path(__file__).parent.parent / "scripts" / "update_tv.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        return mod.check_guard
    def test_line_cap_change_not_rejected(self):
        # 旧版不限线 1606台/5265线，新版每台5线线路大降但台数相当 -> 放行
        old = {"total_channels": 1606, "total_lines": 5265,
               "groups": {"中央": {"with_lines": 49, "lines": 1501}}}
        new = {"total_channels": 1500, "total_lines": 2400,
               "groups": {"中央": {"with_lines": 48, "lines": 400}}}
        self.assertIsNone(self._guard()(new, old))
    def test_channel_collapse_rejected(self):
        old = {"total_channels": 1606, "groups": {"中央": {"with_lines": 49}}}
        self.assertIsNotNone(self._guard()(
            {"total_channels": 500, "total_lines": 2000, "groups": {}}, old))
        self.assertIsNotNone(self._guard()(
            {"total_channels": 1500, "total_lines": 2000,
             "groups": {"中央": {"with_lines": 5}}}, old))
    def test_20261227_hijack_run_rejected(self):
        # 2026-12-27 首轮加源实数：总台数 1326->970、中央 44->23、卫视 46->16，
        # 旧护栏（总跌破一半、组跌破三成）放行发布，新护栏必须拒绝
        old = {"total_channels": 1326, "total_lines": 2322, "groups": {
            "中央": {"with_lines": 44}, "卫视": {"with_lines": 46}}}
        new = {"total_channels": 970, "total_lines": 2033, "groups": {
            "中央": {"with_lines": 23}, "卫视": {"with_lines": 16}}}
        self.assertIsNotNone(self._guard()(new, old))
        # 总台数达标但中央单独腰斩也要拒绝
        new2 = {"total_channels": 1400, "total_lines": 2400, "groups": {
            "中央": {"with_lines": 23}, "卫视": {"with_lines": 46}}}
        self.assertIsNotNone(self._guard()(new2, old))
    def test_normal_fluctuation_not_rejected(self):
        # 近几轮正常波动实数：1362->1326 台、中央 51->44；1593->1355 台、中央 50->50
        old = {"total_channels": 1362, "total_lines": 2415, "groups": {
            "中央": {"with_lines": 51}, "卫视": {"with_lines": 46}}}
        new = {"total_channels": 1326, "total_lines": 2322, "groups": {
            "中央": {"with_lines": 44}, "卫视": {"with_lines": 46}}}
        self.assertIsNone(self._guard()(new, old))
        old2 = {"total_channels": 1593, "total_lines": 2835, "groups": {
            "中央": {"with_lines": 50}, "卫视": {"with_lines": 45}}}
        new2 = {"total_channels": 1355, "total_lines": 2397, "groups": {
            "中央": {"with_lines": 50}, "卫视": {"with_lines": 46}}}
        self.assertIsNone(self._guard()(new2, old2))
