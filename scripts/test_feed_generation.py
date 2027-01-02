#!/usr/bin/env python3
"""Regression tests for overlapping captions and multi-day feed freshness."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
from email.message import Message
from email.utils import format_datetime
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import generate_feed  # noqa: E402
from generate_feed import (  # noqa: E402
    Cue,
    FeedError,
    build_clip,
    convert_transcript_lines,
    empty_history,
    generate,
    normalize_cues,
    previously_published_ids,
    update_history,
    validate_clip_contract,
    validate_feed,
)

# Real overlapping timings observed for YouTube video UjKOVjOGc8c.
# Successive lines start in order, but several begin more than 1.5s before
# the previous line ends.
OVERLAPPING_CAPTIONS = [
    Cue(0.720, 5.280, "Artificial intelligence is the science of making machines that can think and learn."),
    Cue(3.599, 12.160, "These systems learn from examples instead of following only a fixed list of rules."),
    Cue(11.040, 18.400, "A model looks at many examples and slowly improves the way it makes predictions."),
    Cue(17.200, 24.880, "That is why the same program can recognize speech, pictures, or everyday language."),
    Cue(23.910, 31.500, "The important idea is that the computer finds patterns people may not write down."),
    Cue(30.440, 38.200, "Once those patterns are learned, the system can apply them to brand new situations."),
    Cue(37.150, 45.760, "This is useful for translation, recommendations, and other daily tools people already use."),
    Cue(44.880, 53.120, "It also means people still need to check the results and decide how the tools should be used."),
    Cue(52.040, 61.400, "Understanding the basic idea makes it easier to talk about both the benefits and the limits."),
]


def fake_translate(lines: list[str]) -> list[str]:
    return [f"译文：{line}" for line in lines]


def make_candidate(video_id: str, title: str) -> generate_feed.Candidate:
    return generate_feed.Candidate(video_id=video_id, title=title, source="youtube-search")


def sequential_cues(seed: str) -> list[Cue]:
    cues = []
    start = 9.0
    for index in range(8):
        text = (
            f"{seed} example sentence number {index + 1} explains the topic in clear spoken English."
        )
        cues.append(Cue(start=start, end=start + 6.5, text=text))
        start += 6.5
    return cues


class OverlappingCaptionTests(unittest.TestCase):
    def test_reported_overlap_is_detected_before_normalization(self) -> None:
        raw_lines = convert_transcript_lines(
            [
                {"start": cue.start, "end": cue.end, "en": cue.text, "zh": "字幕"}
                for cue in OVERLAPPING_CAPTIONS
            ],
            start_sec=0,
        )
        # convert_transcript_lines now normalizes, so reconstruct the old failure
        # from the original overlapping millisecond values.
        previous_end = 5280
        next_start = 3599
        self.assertGreater(previous_end - next_start, 1500)
        clip = {
            "id": "UjKOVjOGc8c-0",
            "topic": "ai",
            "title": "Artificial Intelligence Explained in 5 Minutes | How AI Actually Works",
            "titleZh": "五分钟了解人工智能",
            "youtubeId": "UjKOVjOGc8c",
            "youtubeUrl": "https://www.youtube.com/watch?v=UjKOVjOGc8c",
            "startSec": 0,
            "endSec": 62,
            "durationSec": 62,
            "source": "YouTube",
            "transcript": [
                {
                    "startMs": 720,
                    "endMs": 5280,
                    "en": OVERLAPPING_CAPTIONS[0].text,
                    "zh": "人工智能是让机器思考和学习的科学。",
                },
                {
                    "startMs": 3599,
                    "endMs": 12160,
                    "en": OVERLAPPING_CAPTIONS[1].text,
                    "zh": "这些系统从例子中学习，而不是只遵循固定规则。",
                },
                {
                    "startMs": 11040,
                    "endMs": 18400,
                    "en": OVERLAPPING_CAPTIONS[2].text,
                    "zh": "模型查看许多例子，并慢慢改进预测方式。",
                },
            ],
            "expressions": [
                {
                    "id": "UjKOVjOGc8c-0-expr-1",
                    "phrase": "learn from examples",
                    "meaningZh": "从例子中学习",
                    "exampleEn": OVERLAPPING_CAPTIONS[1].text,
                    "exampleZh": "这些系统从例子中学习，而不是只遵循固定规则。",
                    "tip": "把 “learn from examples” 放回原句里跟读，注意连读和重音。",
                }
            ],
            "shadowingTarget": OVERLAPPING_CAPTIONS[1].text,
        }
        with self.assertRaises(FeedError) as raised:
            validate_clip_contract(clip)
        self.assertIn("out of order", str(raised.exception))
        self.assertEqual(raw_lines[0]["startMs"], 720)
        self.assertEqual(raw_lines[1]["startMs"], 3599)

    def test_overlapping_youtube_captions_stay_synchronized(self) -> None:
        normalized = normalize_cues(OVERLAPPING_CAPTIONS)
        self.assertEqual(
            [round(cue.start, 3) for cue in normalized],
            [round(cue.start, 3) for cue in OVERLAPPING_CAPTIONS],
        )
        for current, nxt in zip(normalized, normalized[1:]):
            self.assertLessEqual(current.end, nxt.start + 1e-6)
            self.assertGreater(current.start, -0.001)

        with patch.object(generate_feed, "translate_lines", side_effect=fake_translate), patch.object(
            generate_feed, "clip_source_name", return_value="YouTube"
        ):
            clip = build_clip(
                "AI 与前沿科技",
                make_candidate(
                    "UjKOVjOGc8c",
                    "Artificial Intelligence Explained in 5 Minutes | How AI Actually Works",
                ),
                OVERLAPPING_CAPTIONS,
            )
        self.assertIsNotNone(clip)
        assert clip is not None
        validate_clip_contract(clip)
        self.assertEqual(clip["youtubeId"], "UjKOVjOGc8c")
        self.assertIsInstance(clip["startSec"], int)
        self.assertIsInstance(clip["shadowingTarget"], str)
        original_by_text = {cue.text: cue for cue in OVERLAPPING_CAPTIONS}
        previous_end = 0
        for line in clip["transcript"]:
            cue = original_by_text[line["en"]]
            expected_start = max(0, int(round((cue.start - clip["startSec"]) * 1000)))
            self.assertEqual(line["startMs"], expected_start)
            self.assertGreaterEqual(line["startMs"] + 1500, previous_end)
            self.assertGreaterEqual(line["endMs"], line["startMs"])
            previous_end = line["endMs"]
        for field in ("id", "phrase", "meaningZh", "exampleEn", "exampleZh", "tip"):
            self.assertTrue(clip["expressions"][0][field])


class FreshnessTests(unittest.TestCase):
    def setUp(self) -> None:
        # Published feed.json is regenerated daily. Use stable synthetic IDs
        # for the freshness tests rather than assuming yesterday had 18 clips.
        self.published = {
            "clips": [{"youtubeId": f"OLD{index:08d}"} for index in range(18)]
        }
        self.published_ids = previously_published_ids([self.published], empty_history())

    def test_previous_feed_ids_are_blocked(self) -> None:
        self.assertEqual(self.published_ids, {f"OLD{index:08d}" for index in range(18)})

    def _install_catalog(self, catalog: dict[str, list[generate_feed.Candidate]]) -> None:
        def search(query: str, day: date, limit: int = 15):
            topic_id = None
            for topic in generate_feed.TOPICS:
                if query in generate_feed.topic_search_queries(topic, day) or any(
                    query.startswith(base) for base in topic["queries"]
                ):
                    topic_id = generate_feed.normalize_topic(topic["label"])
                    break
            if topic_id is None:
                # Fall back to the first unused topic bucket.
                topic_id = "ai"
            return list(catalog[topic_id])

        def captions(video_id: str):
            return sequential_cues(video_id)

        self.search_patch = patch.object(generate_feed, "search_youtube_fresh", side_effect=search)
        self.caption_patch = patch.object(generate_feed, "fetch_youtube_captions", side_effect=captions)
        self.translate_patch = patch.object(generate_feed, "translate_lines", side_effect=fake_translate)
        self.source_patch = patch.object(generate_feed, "clip_source_name", return_value="YouTube")
        self.title_patch = patch.object(generate_feed, "youtube_oembed_title", return_value=None)
        self.ted_patch = patch.object(generate_feed, "ted_talk_slugs", return_value=[])
        for item in (
            self.search_patch,
            self.caption_patch,
            self.translate_patch,
            self.source_patch,
            self.title_patch,
            self.ted_patch,
        ):
            item.start()
            self.addCleanup(item.stop)

    def test_successive_days_prefer_fresh_videos(self) -> None:
        prefixes = {
            "ai": "AI",
            "gadgets": "GD",
            "culture": "CU",
            "games": "GM",
            "daily": "DY",
            "sports": "SP",
        }
        catalog: dict[str, list[generate_feed.Candidate]] = {}
        for topic in generate_feed.TOPICS:
            topic_id = generate_feed.normalize_topic(topic["label"])
            assert topic_id is not None
            prefix = prefixes[topic_id]
            catalog[topic_id] = [
                make_candidate(f"{prefix}{index:09d}", f"{topic['label']} fresh clip {index}")
                for index in range(1, 10)
            ]
        self._install_catalog(catalog)

        day_one = date(2026, 12, 31)
        feed_one = generate(
            previous_feeds=[self.published],
            history=empty_history(),
            day=day_one,
            skip_title_check=True,
        )
        validate_feed(feed_one, check_youtube_titles=False)
        ids_one = {clip["youtubeId"] for clip in feed_one["clips"]}
        self.assertTrue(ids_one)
        self.assertFalse(ids_one & self.published_ids)

        history = update_history(empty_history(), feed_one, today=day_one)
        feed_two = generate(
            previous_feeds=[feed_one, self.published],
            history=history,
            day=date(2027, 1, 1),
            skip_title_check=True,
        )
        validate_feed(feed_two, check_youtube_titles=False)
        ids_two = {clip["youtubeId"] for clip in feed_two["clips"]}
        self.assertTrue(ids_two)
        self.assertFalse(ids_two & ids_one)
        self.assertFalse(ids_two & self.published_ids)

    def test_ted_fallback_skips_previously_published_talks(self) -> None:
        published_ids = list(self.published_ids)
        unused = {
            "ai": ["AAAAAAAAAA1", "AAAAAAAAAA2", "AAAAAAAAAA3"],
            "gadgets": ["BBBBBBBBBB1", "BBBBBBBBBB2", "BBBBBBBBBB3"],
            "culture": ["CCCCCCCCCC1", "CCCCCCCCCC2", "CCCCCCCCCC3"],
            "games": ["DDDDDDDDDD1", "DDDDDDDDDD2", "DDDDDDDDDD3"],
            "daily": ["EEEEEEEEEE1", "EEEEEEEEEE2", "EEEEEEEEEE3"],
            "sports": ["FFFFFFFFFF1", "FFFFFFFFFF2", "FFFFFFFFFF3"],
        }
        ted_map: dict[str, tuple[generate_feed.Candidate, list[Cue]]] = {}
        slug_lists: dict[str, list[str]] = {topic_id: [] for topic_id in unused}

        for topic in generate_feed.TOPICS:
            topic_id = generate_feed.normalize_topic(topic["label"])
            assert topic_id is not None
            reused = published_ids.pop(0)
            reused_slug = f"/talks/reused_{topic_id}"
            slug_lists[topic_id].append(reused_slug)
            ted_map[reused_slug] = (
                generate_feed.Candidate(
                    video_id=reused,
                    title=f"{topic['keywords'][0]} reused talk",
                    source="ted-transcript",
                ),
                sequential_cues(reused),
            )
            for video_id in unused[topic_id]:
                slug = f"/talks/{topic_id}_{video_id}"
                slug_lists[topic_id].append(slug)
                ted_map[slug] = (
                    generate_feed.Candidate(
                        video_id=video_id,
                        title=f"{topic['keywords'][0]} {video_id} explained",
                        source="ted-transcript",
                    ),
                    sequential_cues(video_id),
                )

        def slugs_for(topic_url: str, limit: int = 36):
            for topic in generate_feed.TOPICS:
                if topic_url in topic["ted_topics"]:
                    topic_id = generate_feed.normalize_topic(topic["label"])
                    return list(slug_lists[topic_id or "ai"])
            return []

        def fetch(slug: str):
            return ted_map.get(slug)

        with patch.object(
            generate_feed, "search_youtube_fresh", side_effect=generate_feed.YouTubeBlocked("blocked")
        ), patch.object(
            generate_feed, "fetch_youtube_captions", side_effect=generate_feed.YouTubeBlocked("blocked")
        ), patch.object(
            generate_feed, "ted_talk_slugs", side_effect=slugs_for
        ), patch.object(
            generate_feed, "fetch_ted_talk", side_effect=fetch
        ), patch.object(
            generate_feed, "translate_lines", side_effect=fake_translate
        ), patch.object(
            generate_feed, "clip_source_name", return_value="TED"
        ), patch.object(
            generate_feed, "youtube_oembed_title", return_value=None
        ):
            feed = generate(
                previous_feeds=[self.published],
                history=empty_history(),
                day=date(2026, 12, 31),
                skip_title_check=True,
            )
        ids = {clip["youtubeId"] for clip in feed["clips"]}
        self.assertFalse(ids & self.published_ids)
        self.assertGreaterEqual(len(feed["clips"]), 12)

    def test_history_round_trip(self) -> None:
        history = update_history(empty_history(), self.published, today=date(2026, 12, 29))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "feed-history.json"
            path.write_text(json.dumps(history), encoding="utf-8")
            loaded = generate_feed.load_history(path)
        blocked = previously_published_ids([], loaded, today=date(2026, 12, 31))
        self.assertEqual(blocked, self.published_ids)


class TedRecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.topic = next(t for t in generate_feed.TOPICS if t["id"] == "daily_science")
        self.sources = self.topic["ted_topics"]

    def test_interleave_deduplicates_and_keeps_source_recency(self) -> None:
        pools = {
            self.sources[0]: ["a1", "shared", "a3"],
            self.sources[1]: ["shared", "b2"],
            self.sources[2]: ["c1", "c2", "c3", "c4"],
        }
        with patch.object(generate_feed, "ted_talk_slugs", side_effect=pools.__getitem__):
            self.assertEqual(
                generate_feed.interleaved_ted_slugs(self.sources),
                ["a1", "shared", "c1", "b2", "c2", "a3", "c3", "c4"],
            )

    def test_blocked_youtube_fair_scan_reaches_later_sources(self) -> None:
        # Reproduce starvation: the first list's initial 18 items are all
        # unusable, while the two later lists each contain a fresh talk.
        pools = {
            self.sources[0]: [f"science-{i}" for i in range(36)],
            self.sources[1]: ["shared-old", "general-new"],
            self.sources[2]: ["shared-old", "health-new"],
        }
        def fetch(slug):
            ids = {"shared-old": "OLD00000001", "general-new": "NEW00000001",
                   "health-new": "NEW00000002"}
            if slug not in ids:
                return None
            return make_candidate(ids[slug], "Everyday science and health"), sequential_cues(slug)

        used_ids = {"OLD00000001"}
        with patch.object(generate_feed, "search_youtube_fresh", side_effect=generate_feed.YouTubeBlocked("blocked")), patch.object(
            generate_feed, "ted_talk_slugs", side_effect=pools.__getitem__
        ), patch.object(generate_feed, "fetch_ted_talk", side_effect=fetch) as fetched, patch.object(
            generate_feed, "translate_lines", side_effect=fake_translate
        ), patch.object(generate_feed, "clip_source_name", return_value="TED"):
            clips, blocked = generate_feed.collect_topic_clips(self.topic, used_ids, False)
        self.assertTrue(blocked)
        self.assertEqual({c["youtubeId"] for c in clips}, {"NEW00000001", "NEW00000002"})
        for clip in clips:
            validate_clip_contract(clip)
        self.assertEqual(fetched.call_count, generate_feed.TED_NORMAL_ATTEMPTS)
        self.assertEqual(sum(c.args[0] == "shared-old" for c in fetched.call_args_list), 1)
        self.assertEqual(used_ids, {"OLD00000001", "NEW00000001", "NEW00000002"})

    def test_recovery_searches_beyond_normal_limit_only_when_needed(self) -> None:
        pools = {source: [f"{i}-{n}" for n in range(36)] for i, source in enumerate(self.sources)}
        def fetch(slug):
            # Only the 20th and 23rd interleaved candidates are usable.
            ids = {"1-6": "LATE0000001", "1-7": "LATE0000002"}
            if slug not in ids:
                return None
            return make_candidate(ids[slug], "Everyday science"), sequential_cues(slug)
        with patch.object(generate_feed, "ted_talk_slugs", side_effect=pools.__getitem__), patch.object(
            generate_feed, "fetch_ted_talk", side_effect=fetch
        ) as fetched, patch.object(generate_feed, "translate_lines", side_effect=fake_translate), patch.object(
            generate_feed, "clip_source_name", return_value="TED"
        ):
            clips, blocked = generate_feed.collect_topic_clips(self.topic, set(), True)
        self.assertTrue(blocked)
        self.assertEqual(len(clips), 2)
        self.assertEqual(fetched.call_count, 23)

    def test_recovery_limit_and_independent_source_errors(self) -> None:
        def pools(source):
            if source == self.sources[0]:
                raise ValueError("malformed listing")
            return [f"{source}-{i}" for i in range(36)]
        with patch.object(generate_feed, "ted_talk_slugs", side_effect=pools), patch.object(
            generate_feed, "fetch_ted_talk", side_effect=ValueError("malformed talk")
        ) as fetched:
            clips, blocked = generate_feed.collect_topic_clips(self.topic, set(), True)
        self.assertTrue(blocked)
        self.assertEqual(clips, [])
        self.assertEqual(fetched.call_count, generate_feed.TED_RECOVERY_ATTEMPTS)

    def test_failed_refresh_preserves_existing_feed_and_history(self) -> None:
        # The live published feed is validated separately by check_feed.py.
        # Simulate all sources failing, and exercise the real CLI failure path.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "feed.json"
            history = Path(tmp) / "feed-history.json"
            out.write_bytes((ROOT / "feed.json").read_bytes())
            history.write_bytes((ROOT / "feed-history.json").read_bytes())
            before = (out.read_bytes(), history.read_bytes())
            with patch.object(
                generate_feed, "search_youtube_fresh", side_effect=generate_feed.YouTubeBlocked("blocked")
            ), patch.object(generate_feed, "ted_talk_slugs", return_value=[]):
                code = generate_feed.main(["--output", str(out), "--history", str(history), "--skip-title-check"])
            self.assertNotEqual(code, 0)
            self.assertEqual((out.read_bytes(), history.read_bytes()), before)



class TranslationOutageTests(unittest.TestCase):
    @staticmethod
    def throttled(retry_after=None):
        headers = Message()
        if retry_after is not None:
            headers["Retry-After"] = retry_after
        return urllib.error.HTTPError("https://translate.googleapis.com", 429, "Too Many Requests", headers, None)

    @staticmethod
    def good_response(url, timeout=20):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["q"][0]
        return json.dumps([[[ "\n".join("译：" + line for line in query.split("\n")) ]]]).encode()

    def test_persistent_429_escapes_candidate_loop_and_preserves_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "feed.json"
            history = Path(tmp) / "feed-history.json"
            output.write_bytes((ROOT / "feed.json").read_bytes())
            history.write_bytes((ROOT / "feed-history.json").read_bytes())
            before = output.read_bytes(), history.read_bytes()
            candidates = [make_candidate("NEW00000001", "first fresh video"),
                          make_candidate("NEW00000002", "second fresh video")]
            with patch.object(generate_feed, "search_youtube_fresh", return_value=candidates) as search, patch.object(
                generate_feed, "fetch_youtube_captions", return_value=sequential_cues("fresh")
            ) as captions, patch.object(
                generate_feed, "http_get", side_effect=self.throttled("1")
            ) as fetch, patch.object(generate_feed.time, "sleep") as sleeper:
                code = generate_feed.main(["--output", str(output), "--history", str(history), "--skip-title-check"])
            self.assertEqual(code, 3)
            self.assertEqual(search.call_count, 1)
            self.assertEqual(captions.call_count, 1)
            self.assertEqual(fetch.call_count, 3)
            self.assertEqual(sleeper.call_count, 2)
            self.assertEqual(len({call.args[0] for call in fetch.call_args_list}), 1)
            self.assertEqual((output.read_bytes(), history.read_bytes()), before)

    def test_transient_recovery_deduplicates_and_preserves_slots(self):
        with patch.object(generate_feed, "http_get", side_effect=[self.throttled("4"), self.good_response("https://example.test?q=one%0Atwo")]) as fetch, patch.object(
            generate_feed.time, "sleep"
        ) as sleeper:
            self.assertEqual(generate_feed.translate_lines(["one", "two", "one"]), ["译：one", "译：two", "译：one"])
        self.assertEqual(fetch.call_count, 2)
        sleeper.assert_called_once_with(4.0)
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(fetch.call_args.args[0]).query)["q"][0]
        self.assertEqual(query, "one\ntwo")

    def test_retry_after_long_seconds_and_http_date_do_not_retry_early(self):
        now = datetime(2027, 1, 2, 0, 0, tzinfo=timezone.utc).timestamp()
        for header in ("120", format_datetime(datetime.fromtimestamp(now + 120, timezone.utc), usegmt=True)):
            with self.subTest(header=header), patch.object(
                generate_feed, "http_get", side_effect=self.throttled(header)
            ) as fetch, patch.object(generate_feed.time, "time", return_value=now), patch.object(generate_feed.time, "sleep") as sleeper:
                with self.assertRaisesRegex(generate_feed.TranslationUnavailable, "429"):
                    generate_feed.translate_lines(["one"])
                self.assertEqual(fetch.call_count, 1)
                sleeper.assert_not_called()

    def test_misaligned_batch_single_line_fallback_uses_same_retry_budget(self):
        bad = json.dumps([[["merged"]]]).encode()
        def response(url, timeout=20):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["q"][0]
            if "\n" in q:
                return bad
            return self.good_response(url, timeout)
        with patch.object(generate_feed, "http_get", side_effect=response) as fetch:
            self.assertEqual(generate_feed.translate_lines(["one", "two", "one"]), ["译：one", "译：two", "译：one"])
            self.assertEqual(fetch.call_count, 3)
        with patch.object(generate_feed, "TRANSLATION_MAX_REQUESTS", 2), patch.object(
            generate_feed, "http_get", side_effect=response
        ) as fetch:
            with self.assertRaisesRegex(generate_feed.TranslationUnavailable, "budget"):
                generate_feed.translate_lines(["one", "two"])
            self.assertEqual(fetch.call_count, 2)

    def test_cache_is_run_scoped_and_never_caches_failure(self):
        @generate_feed.translation_scope
        def repeated():
            self.assertEqual(generate_feed.translate_lines(["one"]), ["译：one"])
            self.assertEqual(generate_feed.translate_lines(["one", "two"]), ["译：one", "译：two"])
        with patch.object(generate_feed, "http_get", side_effect=self.good_response) as fetch:
            repeated()
            self.assertEqual(fetch.call_count, 2)
            generate_feed.translate_lines(["one"])
            self.assertEqual(fetch.call_count, 3)
        with patch.object(generate_feed, "http_get", side_effect=self.throttled("120")):
            with self.assertRaises(generate_feed.TranslationUnavailable):
                generate_feed.translate_lines(["one"])
        with patch.object(generate_feed, "http_get", side_effect=self.good_response) as fetch:
            self.assertEqual(generate_feed.translate_lines(["one"]), ["译：one"])
            fetch.assert_called_once()


if __name__ == "__main__":
    unittest.main()
