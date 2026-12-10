import json
import tempfile
import unittest
from unittest.mock import patch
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

    def test_xiaohongshu_opencli_payload(self):
        payload = [
            {
                "id": "note-1",
                "title": "周末城市散步路线",
                "author": "测试作者",
                "likes": "1.2万",
                "type": "normal",
                "url": "https://www.xiaohongshu.com/explore/note-1?xsec_token=test",
            }
        ]
        items = collector.parse_xiaohongshu(payload, {"name": "小红书推荐"})
        self.assertEqual(items[0]["id"], "xiaohongshu")
        self.assertEqual(items[0]["rank"], 1)
        self.assertIn("测试作者", items[0]["excerpt"])
        self.assertEqual(items[0]["hotness"], "1.2万 赞")

    def test_xiaohongshu_explanation_is_not_called_a_ranking(self):
        item = collector.source_item(
            "xiaohongshu",
            "小红书推荐",
            "周末城市散步",
            "https://www.xiaohongshu.com/explore/test",
            1,
            "小红书图文笔记；作者：测试作者；公开点赞：100",
            "100 赞",
        )
        explanation, why = collector.fallback_explanation(
            {"term": item["title"], "sources": [item]}
        )
        self.assertIn("推荐流", explanation)
        self.assertIn("不等同于全站热榜", why)

    def test_xiaohongshu_cache_is_used_when_live_read_fails(self):
        cached_item = collector.source_item(
            "xiaohongshu",
            "小红书推荐",
            "缓存笔记",
            "https://www.xiaohongshu.com/explore/cache",
            1,
            "公开摘要",
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_path = Path(temp_dir) / "xiaohongshu-cache.json"
            collector.atomic_write_json(
                cache_path,
                {"fetchedAt": "2026-12-10T08:00:00+08:00", "items": [cached_item]},
            )
            with (
                patch.object(collector, "XHS_CACHE_PATH", cache_path),
                patch.object(
                    collector,
                    "fetch_xiaohongshu",
                    side_effect=RuntimeError("session unavailable"),
                ),
            ):
                items, metadata = collector.collect_xiaohongshu(
                    {"limit": 6},
                    "2026-12-11T08:00:00+08:00",
                )
        self.assertEqual(items[0]["title"], "缓存笔记")
        self.assertEqual(metadata["status"], "cached")
        self.assertIn("session unavailable", metadata["error"])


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

    def test_source_quota_reserves_low_scoring_source(self):
        config = {
            "maxTopics": 3,
            "sources": {
                "baidu": {"enabled": True, "minTopics": 1},
                "xiaohongshu": {"enabled": True, "minTopics": 1},
            },
        }
        topics = [
            {
                "id": "a",
                "score": 100,
                "sources": [{"id": "baidu"}],
            },
            {
                "id": "b",
                "score": 99,
                "sources": [{"id": "baidu"}],
            },
            {
                "id": "c",
                "score": 98,
                "sources": [{"id": "baidu"}],
            },
            {
                "id": "d",
                "score": 60,
                "sources": [{"id": "xiaohongshu"}],
            },
        ]
        selected = collector.apply_source_quotas(topics, config)
        self.assertEqual([topic["id"] for topic in selected], ["a", "b", "d"])

    def test_extract_json_from_fence(self):
        value = '```json\n[{"id":"abc","explanation":"解释"}]\n```'
        entries = collector.extract_json_array(value)
        self.assertEqual(entries[0]["id"], "abc")


if __name__ == "__main__":
    unittest.main()
