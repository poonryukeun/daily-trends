#!/usr/bin/env python3
"""Collect daily public trend lists and write the static GitHub Pages dataset."""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import logging
import os
import re
import tempfile
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo


BASE_DIR = Path(__file__).resolve().parent
PUBLIC_DIR = BASE_DIR / "site"
HISTORY_DIR = PUBLIC_DIR / "history"
CONFIG_PATH = BASE_DIR / "config.json"
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)
ALLOWED_CATEGORIES = (
    "社会民生",
    "国际时事",
    "文娱体育",
    "科技数码",
    "财经商业",
    "生活健康",
    "其他",
)

LOGGER = logging.getLogger("trend-collector")


def load_config(path: Path = CONFIG_PATH) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as config_file:
        return json.load(config_file)


def clean_text(value: Any, limit: int | None = None) -> str:
    """Turn source HTML/whitespace into one readable line."""
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def normalize_title(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(char for char in value if char.isalnum())


def stable_id(term: str) -> str:
    return hashlib.sha256(normalize_title(term).encode("utf-8")).hexdigest()[:12]


def format_count(value: Any) -> str:
    try:
        number = int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return ""
    if number >= 100_000_000:
        return f"{number / 100_000_000:.1f} 亿"
    if number >= 10_000:
        return f"{number / 10_000:.1f} 万"
    return f"{number:,}"


def classify_topic(term: str, context: str) -> str:
    text = f"{term} {context}".casefold()
    category_terms = (
        ("科技数码", ("ai", "人工智能", "芯片", "手机", "机器人", "模型", "游戏", "互联网", "平台", "算法")),
        ("文娱体育", ("电影", "电视剧", "综艺", "演员", "歌手", "演唱会", "比赛", "球队", "球员", "票房", "视频")),
        ("财经商业", ("股市", "基金", "房价", "楼市", "经济", "消费", "公司", "营收", "市场", "就业", "银行")),
        ("生活健康", ("健康", "医院", "医生", "天气", "寒潮", "高温", "旅游", "饮食", "睡眠", "教育", "学校")),
        ("国际时事", ("美国", "日本", "俄罗斯", "乌克兰", "欧洲", "联合国", "外交", "总统", "国际")),
        ("社会民生", ("警方", "通报", "事故", "法院", "政策", "政府", "社区", "网友", "社会", "救援")),
    )
    for category, keywords in category_terms:
        if any(keyword in text for keyword in keywords):
            return category
    return "其他"


def request_json(
    url: str,
    headers: dict[str, str],
    timeout: int = 20,
    attempts: int = 3,
) -> dict[str, Any]:
    merged_headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
        **headers,
    }
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(url, headers=merged_headers)
            with urllib.request.urlopen(request, timeout=timeout) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return json.loads(response.read().decode(charset))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt < attempts:
                time.sleep(attempt * 1.5)
    raise RuntimeError(f"请求失败：{last_error}") from last_error


def source_item(
    source_id: str,
    source_name: str,
    title: str,
    url: str,
    rank: int,
    excerpt: str = "",
    hotness: str = "",
) -> dict[str, Any]:
    return {
        "id": source_id,
        "name": source_name,
        "title": clean_text(title, 160),
        "url": url,
        "rank": rank,
        "excerpt": clean_text(excerpt, 280),
        "hotness": clean_text(hotness, 40),
    }


def parse_baidu(payload: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    cards = payload.get("data", {}).get("cards", [])
    content: list[dict[str, Any]] = []
    for card in cards:
        if card.get("component") == "rankList" and isinstance(card.get("content"), list):
            content = card["content"]
            break
    items = []
    for index, entry in enumerate(content, start=1):
        term = clean_text(entry.get("word") or entry.get("query"))
        if not term:
            continue
        items.append(
            source_item(
                "baidu",
                source["name"],
                term,
                entry.get("rawUrl") or entry.get("url") or entry.get("appUrl") or "",
                int(entry.get("index", index - 1)) + 1,
                entry.get("desc", ""),
                format_count(entry.get("hotScore")),
            )
        )
    return items


def parse_weibo(payload: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for index, entry in enumerate(payload.get("data", {}).get("realtime", []), start=1):
        if entry.get("is_ad"):
            continue
        term = clean_text(entry.get("note") or entry.get("word"))
        if not term:
            continue
        query = entry.get("word_scheme") if entry.get("topic_flag") else term
        url = "https://s.weibo.com/weibo?q=" + urllib.parse.quote(query or term)
        items.append(
            source_item(
                "weibo",
                source["name"],
                term,
                url,
                int(entry.get("realpos") or entry.get("rank", index - 1) + 1),
                f"热搜标记：{clean_text(entry.get('label_name'))}",
                format_count(entry.get("num") or entry.get("raw_hot")),
            )
        )
    return items


def parse_toutiao(payload: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for index, entry in enumerate(payload.get("data", []), start=1):
        term = clean_text(entry.get("Title") or entry.get("QueryWord"))
        if not term:
            continue
        cluster_id = clean_text(entry.get("ClusterIdStr") or entry.get("ClusterId"))
        url = f"https://www.toutiao.com/trending/{cluster_id}/" if cluster_id else clean_text(entry.get("Url"))
        items.append(
            source_item(
                "toutiao",
                source["name"],
                term,
                url,
                index,
                f"热榜标签：{clean_text(entry.get('Label'))}" if entry.get("Label") else "",
                format_count(entry.get("HotValue")),
            )
        )
    return items


def parse_bilibili(payload: dict[str, Any], source: dict[str, Any]) -> list[dict[str, Any]]:
    if payload.get("code") != 0:
        raise RuntimeError(payload.get("message") or "B 站接口返回错误")
    items = []
    for index, entry in enumerate(payload.get("data", {}).get("list", []), start=1):
        term = clean_text(entry.get("title"))
        if not term:
            continue
        url = entry.get("short_link_v2") or f"https://www.bilibili.com/video/{entry.get('bvid', '')}"
        stat = entry.get("stat", {})
        owner = entry.get("owner", {}).get("name", "")
        excerpt = clean_text(entry.get("desc"), 180)
        context = f"UP 主：{owner}。{excerpt}" if owner else excerpt
        items.append(
            source_item(
                "bilibili",
                source["name"],
                term,
                url,
                index,
                context,
                f"{format_count(stat.get('view'))} 播放" if stat.get("view") else "",
            )
        )
    return items


SOURCE_DEFINITIONS: dict[str, tuple[str, dict[str, str], Callable[[dict[str, Any], dict[str, Any]], list[dict[str, Any]]]]] = {
    "baidu": (
        "https://top.baidu.com/api/board?platform=pc&tab=realtime",
        {"Referer": "https://top.baidu.com/board?tab=realtime"},
        parse_baidu,
    ),
    "weibo": (
        "https://weibo.com/ajax/side/hotSearch",
        {"Referer": "https://weibo.com/"},
        parse_weibo,
    ),
    "toutiao": (
        "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc",
        {"Referer": "https://www.toutiao.com/"},
        parse_toutiao,
    ),
    "bilibili": (
        "https://api.bilibili.com/x/web-interface/ranking/v2?rid=0&type=all",
        {"Referer": "https://www.bilibili.com/"},
        parse_bilibili,
    ),
}


def collect_sources(config: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    all_items: list[dict[str, Any]] = []
    statuses: list[dict[str, Any]] = []
    enabled_override = {
        source_id.strip()
        for source_id in os.getenv("ENABLED_SOURCES", "").split(",")
        if source_id.strip()
    }

    for source_id, source in config["sources"].items():
        should_run = source.get("enabled", False) and (
            not enabled_override or source_id in enabled_override
        )
        checked_at = datetime.now(ZoneInfo(config["timeZone"])).isoformat(timespec="seconds")
        if not should_run:
            statuses.append(
                {
                    "id": source_id,
                    "name": source["name"],
                    "description": source.get("description", ""),
                    "status": "disabled",
                    "itemCount": 0,
                    "checkedAt": checked_at,
                    "error": "",
                }
            )
            continue

        if source_id not in SOURCE_DEFINITIONS:
            raise ValueError(f"未知来源：{source_id}")
        url, headers, parser = SOURCE_DEFINITIONS[source_id]
        try:
            LOGGER.info("Fetching %s", source["name"])
            payload = request_json(url, headers)
            items = parser(payload, source)[: int(source.get("limit", 12))]
            all_items.extend(items)
            statuses.append(
                {
                    "id": source_id,
                    "name": source["name"],
                    "description": source.get("description", ""),
                    "status": "ok" if items else "empty",
                    "itemCount": len(items),
                    "checkedAt": checked_at,
                    "error": "" if items else "接口可访问，但未返回可用条目",
                }
            )
            LOGGER.info("Fetched %s items from %s", len(items), source["name"])
        except Exception as exc:  # A failing source must not block the whole edition.
            LOGGER.warning("%s failed: %s", source["name"], exc)
            statuses.append(
                {
                    "id": source_id,
                    "name": source["name"],
                    "description": source.get("description", ""),
                    "status": "error",
                    "itemCount": 0,
                    "checkedAt": checked_at,
                    "error": clean_text(exc, 180),
                }
            )
    return all_items, statuses


def cluster_source_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    clusters: dict[str, dict[str, Any]] = {}
    for item in items:
        normalized = normalize_title(item["title"])
        if len(normalized) < 2:
            continue
        cluster = clusters.setdefault(
            normalized,
            {"term": item["title"], "sources": [], "normalized": normalized},
        )
        cluster["sources"].append(item)
        if len(item["title"]) > len(cluster["term"]):
            cluster["term"] = item["title"]
    return sorted(
        clusters.values(),
        key=lambda cluster: (
            -len({item["id"] for item in cluster["sources"]}),
            min(item["rank"] for item in cluster["sources"]),
        ),
    )


def load_history(history_dir: Path = HISTORY_DIR) -> dict[str, list[dict[str, Any]]]:
    occurrences: dict[str, list[dict[str, Any]]] = {}
    if not history_dir.exists():
        return occurrences
    for path in sorted(history_dir.glob("????-??-??.json")):
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            edition = snapshot["edition"]
            for topic in snapshot.get("topics", []):
                occurrences.setdefault(topic["id"], []).append(
                    {
                        "date": edition,
                        "rank": topic.get("rank"),
                        "term": topic.get("term", ""),
                    }
                )
        except (OSError, KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
            LOGGER.warning("Skipping unreadable history file %s: %s", path, exc)
    for entries in occurrences.values():
        entries.sort(key=lambda entry: entry["date"])
    return occurrences


def score_cluster(
    cluster: dict[str, Any], source_config: dict[str, Any]
) -> tuple[float, str]:
    source_ids = {item["id"] for item in cluster["sources"]}
    weighted_scores = []
    for item in cluster["sources"]:
        weight = float(source_config[item["id"]].get("weight", 0.8))
        rank_score = max(0.0, 100.0 - (int(item["rank"]) - 1) * 1.8)
        weighted_scores.append(rank_score * weight)
    score = max(weighted_scores, default=0) + max(0, len(source_ids) - 1) * 14
    best = max(
        cluster["sources"],
        key=lambda item: float(source_config[item["id"]].get("weight", 0.8)),
    )
    heat = best.get("hotness") or f"{best['name']} 第 {best['rank']} 名"
    return round(min(score, 100.0), 1), heat


def fallback_explanation(cluster: dict[str, Any]) -> tuple[str, str]:
    sources = cluster["sources"]
    excerpts = [
        item["excerpt"]
        for item in sources
        if item.get("excerpt")
        and not re.fullmatch(r"[-—\s]*", item["excerpt"])
    ]
    best_excerpt = max(excerpts, key=len, default="")
    best = max(
        sources,
        key=lambda item: (
            len(item.get("excerpt", "")),
            -int(item.get("rank", 99)),
        ),
    )

    if len(best_excerpt) >= 45:
        explanation = clean_text(best_excerpt, 220)
        if not explanation.endswith(("。", "！", "？", ".", "!", "?")):
            explanation += "。"
    else:
        explanation = (
            f"该话题进入{best['name']}第 {best['rank']} 名，公开榜单暂未提供更完整的背景摘要。"
            "可展开原文，结合事件语境理解其含义。"
        )

    source_ids = {item["id"] for item in sources}
    if len(source_ids) > 1:
        names = "、".join(dict.fromkeys(item["name"] for item in sources))
        why = f"同一话题同时出现在{names}，跨平台关注度较高。"
    elif int(best["rank"]) <= 3:
        why = f"位列{best['name']}第 {best['rank']} 名，处于当前榜单最前列。"
    else:
        why = f"当前位列{best['name']}第 {best['rank']} 名。"
    if best.get("hotness"):
        why += f" 公开热度为 {best['hotness']}。"
    return explanation, why


def explanation_payload(topics: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": topic["id"],
            "term": topic["term"],
            "sourceTitles": [source["title"] for source in topic["sources"]],
            "sourceExcerpts": [
                source["excerpt"] for source in topic["sources"] if source["excerpt"]
            ][:3],
        }
        for topic in topics
    ]


def extract_json_array(value: str) -> list[dict[str, Any]]:
    fenced = re.sub(r"^```(?:json)?\s*|\s*```$", "", value.strip(), flags=re.IGNORECASE)
    candidates = [fenced]
    start = fenced.find("[")
    end = fenced.rfind("]")
    if start >= 0 and end > start:
        candidates.append(fenced[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                parsed = parsed.get("items") or parsed.get("topics") or []
            if isinstance(parsed, list):
                return [entry for entry in parsed if isinstance(entry, dict)]
        except json.JSONDecodeError:
            continue
    raise ValueError("模型没有返回可解析的 JSON 数组")


def enrich_with_llm(
    topics: list[dict[str, Any]], report_date: str
) -> tuple[int, str]:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("GITHUB_TOKEN")
    if not api_key or os.getenv("DISABLE_LLM", "").lower() in {"1", "true", "yes"}:
        return 0, "解释来自公开榜单摘要、标题与跨来源交叉验证。"

    if os.getenv("LLM_API_KEY"):
        base_url = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        model = os.getenv("LLM_MODEL", "gpt-4.1-mini")
    else:
        base_url = os.getenv(
            "LLM_BASE_URL", "https://models.github.ai/inference"
        ).rstrip("/")
        model = os.getenv("LLM_MODEL", "openai/gpt-4.1-mini")

    endpoint = f"{base_url}/chat/completions"
    updated = 0
    for offset in range(0, len(topics), 12):
        batch = topics[offset : offset + 12]
        prompt = {
            "date": report_date,
            "instructions": (
                "解释下列中文网络热词。只能依据给出的标题和摘要，不得补写缺少的事实。"
                "每项输出 id、explanation、whyTrending、category。"
                "explanation 用 1 至 2 句简明解释词语所指事件，whyTrending 用 1 句说明为何上榜。"
                f"category 只能使用：{'、'.join(ALLOWED_CATEGORIES)}。"
                "信息不足时明确写“公开摘要尚未说明更多背景”，不要猜测。"
                "只返回 JSON 数组，不要 Markdown。"
            ),
            "topics": explanation_payload(batch),
        }
        body = {
            "model": model,
            "messages": [
                {
                    "role": "system",
                    "content": "你是谨慎的中文新闻编辑，擅长解释热词，但不会把推断写成事实。",
                },
                {
                    "role": "user",
                    "content": json.dumps(prompt, ensure_ascii=False),
                },
            ],
            "temperature": 0.2,
            "max_tokens": 2600,
        }
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(body).encode("utf-8"),
            method="POST",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                payload = json.loads(response.read().decode("utf-8"))
            content = payload["choices"][0]["message"]["content"]
            entries = extract_json_array(content)
            by_id = {entry.get("id"): entry for entry in entries if entry.get("id")}
            for topic in batch:
                entry = by_id.get(topic["id"])
                if not entry:
                    continue
                explanation = clean_text(entry.get("explanation"), 320)
                why = clean_text(entry.get("whyTrending"), 220)
                category = clean_text(entry.get("category"))
                if explanation:
                    topic["explanation"] = explanation
                    topic["explanationBasis"] = "ai"
                if why:
                    topic["whyTrending"] = why
                if category in ALLOWED_CATEGORIES:
                    topic["category"] = category
                updated += 1
        except Exception as exc:
            LOGGER.warning("LLM explanation batch failed: %s", exc)
            return updated, (
                "部分或全部解释已自动回退到公开摘要；"
                f"AI 整理错误：{clean_text(exc, 120)}"
            )
    if updated:
        return updated, f"{updated} 个热词由 {model} 根据公开榜单标题与摘要辅助整理。"
    return 0, "AI 整理没有返回有效结果，已使用公开摘要整理。"


def build_topics(
    source_items: list[dict[str, Any]],
    statuses: list[dict[str, Any]],
    config: dict[str, Any],
    history: dict[str, list[dict[str, Any]]],
    report_date: str,
) -> list[dict[str, Any]]:
    clusters = cluster_source_items(source_items)
    previous_date = (date.fromisoformat(report_date) - timedelta(days=1)).isoformat()
    topics = []
    for cluster in clusters:
        score, heat_label = score_cluster(cluster, config["sources"])
        topic_id = stable_id(cluster["term"])
        prior = history.get(topic_id, [])
        prior_dates = [entry["date"] for entry in prior if entry["date"] < report_date]
        first_seen = min(prior_dates) if prior_dates else report_date
        last_seen = max(prior_dates) if prior_dates else report_date
        if not prior_dates:
            status = "new"
        elif last_seen < previous_date:
            status = "returning"
        else:
            status = "ongoing"

        previous = next((entry for entry in prior if entry["date"] == previous_date), None)
        rank_delta = None
        if previous and isinstance(previous.get("rank"), int):
            rank_delta = int(previous["rank"]) - len(topics) - 1

        sources = sorted(
            cluster["sources"],
            key=lambda item: (
                -float(config["sources"][item["id"]].get("weight", 0.8)),
                int(item["rank"]),
            ),
        )
        explanation, why = fallback_explanation({**cluster, "sources": sources})
        context = " ".join([cluster["term"], *[source["excerpt"] for source in sources]])
        recent_dates = sorted(
            {entry["date"] for entry in prior if entry["date"] <= report_date}
            | {report_date}
        )[-7:]
        topics.append(
            {
                "id": topic_id,
                "term": cluster["term"],
                "normalized": cluster["normalized"],
                "score": score,
                "heatLabel": heat_label,
                "category": classify_topic(cluster["term"], context),
                "explanation": explanation,
                "explanationBasis": "source",
                "whyTrending": why,
                "status": status,
                "rankDelta": rank_delta,
                "firstSeen": first_seen,
                "lastSeen": report_date,
                "appearanceCount": len(set(prior_dates) | {report_date}),
                "history": recent_dates,
                "sources": sources,
            }
        )

    topics.sort(key=lambda topic: (-topic["score"], topic["term"]))
    topics = topics[: int(config.get("maxTopics", 32))]
    for rank, topic in enumerate(topics, start=1):
        topic["rank"] = rank
        if topic["rankDelta"] is None:
            topic["rankDelta"] = None
        elif topic["status"] != "new":
            # Recompute against final rank after truncation.
            pass
        topic["sources"] = topic["sources"]

    # Final rank deltas need stable IDs, so correct them after sorting.
    previous_snapshot = history_for_previous_rank(history, previous_date)
    for topic in topics:
        previous = previous_snapshot.get(topic["id"])
        topic["rankDelta"] = (
            int(previous) - int(topic["rank"]) if isinstance(previous, int) else None
        )
    return topics


def history_for_previous_rank(
    history: dict[str, list[dict[str, Any]]], previous_date: str
) -> dict[str, int]:
    ranks: dict[str, int] = {}
    for topic_id, entries in history.items():
        entry = next((item for item in entries if item["date"] == previous_date), None)
        if entry and isinstance(entry.get("rank"), int):
            ranks[topic_id] = entry["rank"]
    return ranks


def next_update(now: datetime, hour: int) -> datetime:
    candidate = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate


def atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, encoding="utf-8", delete=False
    ) as temp_file:
        json.dump(payload, temp_file, ensure_ascii=False, indent=2)
        temp_file.write("\n")
        temp_path = Path(temp_file.name)
    temp_path.replace(path)


def write_history_index(config: dict[str, Any]) -> None:
    editions = []
    for path in sorted(HISTORY_DIR.glob("????-??-??.json"), reverse=True):
        try:
            snapshot = json.loads(path.read_text(encoding="utf-8"))
            editions.append(
                {
                    "date": snapshot["edition"],
                    "url": f"history/{path.name}",
                    "topicCount": snapshot.get("summary", {}).get("topicCount", 0),
                    "generatedAt": snapshot.get("generatedAt", ""),
                }
            )
        except (OSError, KeyError, TypeError, json.JSONDecodeError):
            continue
    editions = editions[: int(config.get("historyDays", 90))]
    atomic_write_json(
        HISTORY_DIR / "index.json",
        {
            "latest": editions[0] if editions else None,
            "editions": editions,
        },
    )


def build_snapshot(
    config: dict[str, Any],
    source_items: list[dict[str, Any]] | None = None,
    statuses: list[dict[str, Any]] | None = None,
    no_llm: bool = False,
) -> dict[str, Any]:
    timezone = ZoneInfo(config["timeZone"])
    now = datetime.now(timezone)
    edition = now.date().isoformat()
    if source_items is None or statuses is None:
        source_items, statuses = collect_sources(config)
    if not source_items:
        raise RuntimeError("所有来源均未返回数据；保留上一版数据，不覆盖现有页面。")

    history = load_history()
    topics = build_topics(source_items, statuses, config, history, edition)
    ai_updated = 0
    explanation_note = "解释来自公开榜单摘要、标题与跨来源交叉验证。"
    if not no_llm:
        ai_updated, explanation_note = enrich_with_llm(topics, edition)

    working_sources = [status for status in statuses if status["itemCount"] > 0]
    new_count = sum(topic["status"] == "new" for topic in topics)
    ongoing_count = sum(topic["status"] == "ongoing" for topic in topics)
    return {
        "version": 1,
        "edition": edition,
        "generatedAt": now.isoformat(timespec="seconds"),
        "nextUpdateAt": next_update(now, int(config["updateHour"])).isoformat(
            timespec="seconds"
        ),
        "timeZone": config["timeZone"],
        "isDemo": False,
        "summary": {
            "topicCount": len(topics),
            "sourceCount": len(working_sources),
            "newCount": new_count,
            "ongoingCount": ongoing_count,
            "newSourceCount": sum(status["status"] == "ok" for status in statuses),
        },
        "explanation": {
            "mode": "ai" if ai_updated else "source",
            "aiUpdated": ai_updated,
            "note": explanation_note,
        },
        "sources": statuses,
        "topics": topics,
    }


DEMO_SOURCE_ITEMS = [
    source_item(
        "baidu",
        "百度热搜",
        "AI 助手开始进入日常生活",
        "https://www.baidu.com/",
        1,
        "越来越多用户开始在日常工作与学习中尝试 AI 助手，相关讨论集中在效率与可靠性。",
        "128.4 万",
    ),
    source_item(
        "weibo",
        "微博热搜",
        "AI 助手开始进入日常生活",
        "https://s.weibo.com/",
        2,
        "新",
        "86.2 万",
    ),
    source_item(
        "toutiao",
        "头条热榜",
        "城市夜游成为假期新选择",
        "https://www.toutiao.com/",
        3,
        "多个城市推出夜间文旅活动，带动夜游相关讨论。",
        "52.1 万",
    ),
    source_item(
        "bilibili",
        "B 站热门",
        "用 AI 修复老照片",
        "https://www.bilibili.com/",
        1,
        "UP 主演示老照片修复流程，评论区讨论工具选择。",
        "91.2 万 播放",
    ),
]


def demo_snapshot(config: dict[str, Any]) -> dict[str, Any]:
    timezone = ZoneInfo(config["timeZone"])
    now = datetime.now(timezone)
    statuses = [
        {
            "id": source_id,
            "name": source["name"],
            "description": source.get("description", ""),
            "status": "ok",
            "itemCount": sum(item["id"] == source_id for item in DEMO_SOURCE_ITEMS),
            "checkedAt": now.isoformat(timespec="seconds"),
            "error": "",
        }
        for source_id, source in config["sources"].items()
    ]
    topics = build_topics(
        DEMO_SOURCE_ITEMS, statuses, config, {}, now.date().isoformat()
    )
    return {
        "version": 1,
        "edition": now.date().isoformat(),
        "generatedAt": now.isoformat(timespec="seconds"),
        "nextUpdateAt": next_update(now, int(config["updateHour"])).isoformat(
            timespec="seconds"
        ),
        "timeZone": config["timeZone"],
        "isDemo": True,
        "summary": {
            "topicCount": len(topics),
            "sourceCount": 4,
            "newCount": len(topics),
            "ongoingCount": 0,
            "newSourceCount": 4,
        },
        "explanation": {
            "mode": "source",
            "aiUpdated": 0,
            "note": "这是离线演示数据，用于预览页面结构。",
        },
        "sources": statuses,
        "topics": topics,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Collect daily internet trend words")
    parser.add_argument("--no-llm", action="store_true", help="Skip model explanations")
    parser.add_argument("--demo", action="store_true", help="Write an offline demo snapshot")
    parser.add_argument(
        "--output",
        type=Path,
        default=PUBLIC_DIR / "data.json",
        help="Snapshot output path",
    )
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(message)s",
    )

    config = load_config()
    snapshot = demo_snapshot(config) if args.demo else build_snapshot(config, no_llm=args.no_llm)
    atomic_write_json(args.output, snapshot)
    if args.output == PUBLIC_DIR / "data.json" and not snapshot["isDemo"]:
        atomic_write_json(HISTORY_DIR / f"{snapshot['edition']}.json", snapshot)
        write_history_index(config)
    print(
        f"Wrote {snapshot['summary']['topicCount']} topics from "
        f"{snapshot['summary']['sourceCount']} sources to {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
