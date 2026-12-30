#!/usr/bin/env python3
"""Regression check for the ClipSpeak Android feed contract."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from generate_feed import (  # noqa: E402
    FEED_VERSION,
    convert_feed,
    convert_legacy_clip,
    validate_feed,
)

LEGACY_SAMPLE = {
    "updatedAt": "2026-12-29T18:13:54Z",
    "clips": [
        {
            "id": "U4C3aJNQ1wI-9",
            "topic": "AI 与前沿科技",
            "title": "How AI agents could change online shopping",
            "youtubeVideoId": "U4C3aJNQ1wI",
            "youtubeUrl": "https://www.youtube.com/watch?v=U4C3aJNQ1wI",
            "startSeconds": 9.28,
            "endSeconds": 81.96,
            "transcript": [
                {
                    "start": 9.28,
                    "end": 12.88,
                    "en": "Siri worked only for you.",
                    "zh": "Siri 只为你工作。",
                },
                {
                    "start": 12.88,
                    "end": 21.96,
                    "en": "It never tried to sell you anything.",
                    "zh": "它从未试图向您出售任何东西。",
                },
                {
                    "start": 21.96,
                    "end": 23.64,
                    "en": "And it still does.",
                    "zh": "现在仍然如此。",
                },
            ],
            "expressions": [
                {"en": "Siri worked only", "zh": "Siri 只为你工作"}
            ],
            "shadowing": {
                "en": "but to be aligned to your needs and to work only for you?",
                "zh": "但要满足您的需求并只为您工作？",
            },
        }
    ],
}


def fail(message: str) -> None:
    raise SystemExit(message)


def check_legacy_conversion() -> None:
    converted = convert_legacy_clip(
        LEGACY_SAMPLE["clips"][0],
        title_zh="人工智能代理如何改变在线购物",
        source="TED",
    )
    if converted["startSec"] != 9:
        fail(f"Expected floored startSec 9, got {converted['startSec']}")
    if converted["endSec"] != 82:
        fail(f"Expected ceiled endSec 82, got {converted['endSec']}")
    if converted["durationSec"] != 73:
        fail(f"Expected durationSec 73, got {converted['durationSec']}")
    first = converted["transcript"][0]
    if first["startMs"] != 280:
        fail(
            "Transcript startMs must be relative to the floored clip start: "
            f"expected 280, got {first['startMs']}"
        )
    if first["endMs"] != 3880:
        fail(f"Expected first endMs 3880, got {first['endMs']}")
    if "start" in first or "end" in first:
        fail("Converted transcript still has legacy start/end fields.")
    if converted["shadowingTarget"] != (
        "but to be aligned to your needs and to work only for you?"
    ):
        fail("shadowingTarget must be the plain English practice sentence.")
    if converted["topic"] != "ai":
        fail(f"Expected topic id ai, got {converted['topic']}")
    if converted["youtubeId"] != "U4C3aJNQ1wI":
        fail("youtubeId was not preserved.")
    expression = converted["expressions"][0]
    for field in ("id", "phrase", "meaningZh", "exampleEn", "exampleZh", "tip"):
        if not expression.get(field):
            fail(f"Converted expression is missing {field}.")
    if "Siri worked only" not in expression["exampleEn"]:
        fail("Converted expression example should come from the matching transcript line.")

    feed = convert_feed(LEGACY_SAMPLE, translate_missing=False)
    if feed["version"] != FEED_VERSION:
        fail("Converted feed is missing version 1.")
    if feed["generatedAt"] != LEGACY_SAMPLE["updatedAt"]:
        fail("Converted feed should keep the original timestamp as generatedAt.")
    validate_feed(feed, check_youtube_titles=False, require_topic_coverage=False)


def check_published_feed(path: Path) -> None:
    feed = json.loads(path.read_text(encoding="utf-8"))
    validate_feed(feed, check_youtube_titles=False)
    for clip in feed["clips"]:
        if clip["transcript"][0]["startMs"] > 2000:
            fail(
                f"Clip {clip['id']} first subtitle starts too late for clip-relative timing."
            )


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    feed_path = Path(args[0]) if args else ROOT / "feed.json"
    check_legacy_conversion()
    check_published_feed(feed_path)
    print(f"Feed contract check passed for {feed_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
