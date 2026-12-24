import unittest
from tvsearch import core

class ClassifyTest(unittest.TestCase):
    def test_six_groups(self):
        cases = [
            ("TVB翡翠台", "", "港澳台"), ("凤凰卫视中文台", "", "港澳台"),
            ("东森新闻", "", "港澳台"), ("澳视澳门", "", "港澳台"),
            ("CCTV1综合", "", "中央"), ("CCTV-5+体育赛事", "", "中央"), ("CGTN", "", "中央"),
            ("湖南卫视", "", "卫视"), ("浙江卫视", "", "卫视"),
            ("CCTV-4K超高清", "", "4K频道"), ("广东4K", "", "广东地方频道"),
            ("CNN", "", "国外新闻"), ("BBC World News", "", "国外新闻"),
            ("广东卫视", "", "广东地方频道"), ("珠江频道", "", "广东地方频道"),
            ("深圳卫视", "", "广东地方频道"), ("广州新闻", "", "广东地方频道"),
            ("电影频道", "", "其他"), ("成人频道", "", "测试频道"),
            ("无名台", "港澳台", "港澳台"), ("无名台", "国外新闻", "国外新闻"),
        ]
        for name, group, want in cases:
            self.assertEqual(core.classify(name, group), want, name)

    def test_cctv5_not_plus(self):
        self.assertNotEqual(core.normalize_name("CCTV-5"), core.normalize_name("CCTV5+"))

def ch(name, group, n=8):
    return {"key": name, "name": name, "group": group, "tvg_id": "", "logo": "",
            "lines": [{"url": f"http://example.com/{name}/{i}.m3u8", "status": "ok",
                       "latency_ms": 100 + i * 10, "headers": {}, "checks": 1, "oks": 1}
                      for i in range(n)]}

class Top5Test(unittest.TestCase):
    def test_best_five_sorted(self):
        c = ch("湖南卫视", "卫视", 8)
        c["lines"].reverse()
        best = core.best_lines(c)
        self.assertEqual(len(best), 5)
        self.assertEqual([l["latency_ms"] for l in best], [100, 110, 120, 130, 140])

    def test_dead_unknown_excluded(self):
        c = ch("CCTV1", "中央", 3)
        c["lines"][0]["status"] = "dead"; c["lines"][1]["status"] = "unknown"
        self.assertEqual(len(core.output_lines(c)), 1)

    def test_render_only_six_and_top5(self):
        channels = [ch("TVB翡翠台", "港澳台"), ch("电影频道", "其他"), ch("成人", "测试频道")]
        m3u = core.render_m3u(channels)
        self.assertIn("港澳台", m3u); self.assertNotIn("电影频道", m3u); self.assertNotIn("成人", m3u)
        self.assertEqual(m3u.count("#EXTINF"), 5)
        txt = core.render_txt(channels)
        self.assertIn("港澳台,#genre#", txt)
        self.assertEqual(txt.count("http://"), 5)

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
