#!/usr/bin/env python3
"""Fail CI when a generated snapshot cannot safely render on the site."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse


REQUIRED_TOPIC_FIELDS = {
    "id",
    "rank",
    "term",
    "category",
    "explanation",
    "whyTrending",
    "sources",
    "history",
}


def fail(message: str) -> None:
    print(f"Snapshot validation failed: {message}", file=sys.stderr)
    raise SystemExit(1)


def validate(path: Path) -> None:
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        fail(f"cannot read {path}: {exc}")

    for field in ("version", "edition", "generatedAt", "timeZone", "topics", "sources"):
        if field not in snapshot:
            fail(f"missing top-level field {field}")
    if snapshot["version"] != 1:
        fail(f"unsupported version {snapshot['version']}")
    try:
        date.fromisoformat(snapshot["edition"])
        datetime.fromisoformat(snapshot["generatedAt"])
    except ValueError as exc:
        fail(f"invalid edition timestamp: {exc}")
    if snapshot["timeZone"] != "Asia/Singapore":
        fail("timeZone must be Asia/Singapore")

    topics = snapshot["topics"]
    if not topics:
        fail("topics must not be empty")
    ids = set()
    ranks = []
    for index, topic in enumerate(topics, start=1):
        missing = REQUIRED_TOPIC_FIELDS - topic.keys()
        if missing:
            fail(f"topic {index} missing {sorted(missing)}")
        if topic["id"] in ids:
            fail(f"duplicate topic id {topic['id']}")
        ids.add(topic["id"])
        ranks.append(topic["rank"])
        if not str(topic["term"]).strip():
            fail(f"topic {index} has empty term")
        if not str(topic["explanation"]).strip():
            fail(f"topic {index} has empty explanation")
        if not str(topic["whyTrending"]).strip():
            fail(f"topic {index} has empty whyTrending")
        if not topic["sources"]:
            fail(f"topic {index} has no sources")
        for source in topic["sources"]:
            for field in ("id", "name", "title", "url", "rank"):
                if field not in source:
                    fail(f"topic {index} source missing {field}")
            parsed = urlparse(source["url"])
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                fail(f"topic {index} has invalid source URL {source['url']!r}")
        history = topic["history"]
        if not isinstance(history, list) or any(
            not isinstance(entry, str) for entry in history
        ):
            fail(f"topic {index} history must be a list of date strings")

    if ranks != list(range(1, len(ranks) + 1)):
        fail("topic ranks must be unique and sequential")

    summary = snapshot.get("summary", {})
    if summary.get("topicCount") != len(topics):
        fail("summary.topicCount does not match topics")
    source_count = len(
        [source for source in snapshot["sources"] if source.get("itemCount", 0) > 0]
    )
    if summary.get("sourceCount") != source_count:
        fail("summary.sourceCount does not match working sources")

    print(
        f"Validated {len(topics)} topics from {source_count} working sources "
        f"for {snapshot['edition']}."
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", nargs="?", default="site/data.json", type=Path)
    args = parser.parse_args()
    validate(args.path)


if __name__ == "__main__":
    main()
