import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import collector


class AdapterTests(unittest.TestCase):
    def test_baidu_pc_rank_list(self):
        payload = {
            "data": {
                "cards": [
                    {
                        "component": "rankList",
                        "content": [
                            {
                                "word": "测试热词",
                                "desc": "这是测试摘要。",
                                "rawUrl": "https://example.com/baidu",
                                "index": 0,
                                "hotScore": "123456",
                            }
                        ],
                    }
                ]
            }
        }
        items = collector.parse_baidu(payload, {"name": "百度热搜"})
        self.assertEqual(items[0]["title"], "测试热词")
        self.assertEqual(items[0]["rank"], 1)
        self.assertEqual(items[0]["hotness"], "12.3 万")

    def test_weibo_uses_search_url(self):
        payload = {
            "data": {
                "realtime": [
                    {
                        "note": "测试话题",
                        "word_scheme": "#测试话题#",
                        "topic_flag": 1,
                        "realpos": 2,
                        "num": 80000,
                    }
                ]
            }
        }
        items = collector.parse_weibo(payload, {"name": "微博热搜"})
        self.assertIn("%23", items[0]["url"])
        self.assertEqual(items[0]["hotness"], "8.0 万")

    def test_toutiao_canonical_url(self):
        payload = {
            "data": [
                {
                    "Title": "测试头条",
                    "ClusterIdStr": 123,
                    "Url": "https://example.com/long",
                    "HotValue": "10000",
                }
            ]
        }
        items = collector.parse_toutiao(payload, {"name": "头条热榜"})
        self.assertEqual(items[0]["url"], "https://www.toutiao.com/trending/123/")

    def test_bilibili_rank_and_excerpt(self):
        payload = {
            "code": 0,
            "data": {
                "list": [
                    {
                        "title": "视频标题",
                        "desc": "视频简介",
                        "short_link_v2": "https://b23.tv/example",
                        "owner": {"name": "测试UP"},
                        "stat": {"view": 25000},
                    }
                ]
            }
        }
        items = collector.parse_bilibili(payload, {"name": "B 站热门"})
        self.assertEqual(items[0]["rank"], 1)
        self.assertIn("测试UP", items[0]["excerpt"])

    def test_bilibili_error_is_rejected(self):
        with self.assertRaises(RuntimeError):
            collector.parse_bilibili({"code": -1, "message": "bad"}, {"name": "B 站热门"})


class DataLogicTests(unittest.TestCase):
    def setUp(self):
        self.config = collector.load_config()

    def test_cross_source_cluster(self):
        items = [
            collector.source_item("baidu", "百度", "同一个 热词", "https://a", 1, "摘要"),
            collector.source_item("weibo", "微博", "同一个热词", "https://b", 2, "新"),
        ]
        clusters = collector.cluster_source_items(items)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(len(clusters[0]["sources"]), 2)

    def test_non_ascii_normalization_is_stable(self):
        self.assertEqual(
            collector.normalize_title("ＡＩ 热词！"),
            collector.normalize_title("ai热词"),
        )

    def test_history_history_status_and_rank_delta(self):
        previous = {
            "id": collector.stable_id("持续话题"),
            "term": "持续话题",
            "rank": 8,
        }
        history = {
            previous["id"]: [
                {"date": "2026-12-09", "rank": 8, "term": previous["term"]}
            ]
        }
        items = [
            collector.source_item(
                "baidu", "百度热搜", "持续话题", "https://example.com", 1, "有足够长度的公开摘要。"
            )
        ]
        statuses = [{"id": "baidu", "status": "ok", "itemCount": 1}]
        topics = collector.build_topics(
            items, statuses, self.config, history, "2026-12-10"
        )
        self.assertEqual(topics[0]["status"], "ongoing")
        self.assertEqual(topics[0]["rankDelta"], 7)

    def test_writes_valid_history_index(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            history_dir = Path(temp_dir)
            snapshot = collector.demo_snapshot(self.config)
            collector.HISTORY_DIR = history_dir
            collector.atomic_write_json(
                history_dir / f"{snapshot['edition']}.json", snapshot
            )
            collector.write_history_index(self.config)
            index = json.loads((history_dir / "index.json").read_text(encoding="utf-8"))
            self.assertEqual(index["latest"]["date"], snapshot["edition"])

    def test_next_update_in_singapore(self):
        zone = ZoneInfo("Asia/Singapore")
        before = datetime(2026, 12, 10, 7, 30, tzinfo=zone)
        after = datetime(2026, 12, 10, 8, 30, tzinfo=zone)
        self.assertEqual(collector.next_update(before, 8).day, 10)
        self.assertEqual(collector.next_update(after, 8).day, 11)

    def test_extract_json_from_fence(self):
        value = '```json\n[{"id":"abc","explanation":"解释"}]\n```'
        entries = collector.extract_json_array(value)
        self.assertEqual(entries[0]["id"], "abc")


if __name__ == "__main__":
    unittest.main()
