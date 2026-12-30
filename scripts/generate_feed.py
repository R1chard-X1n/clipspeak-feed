#!/usr/bin/env python3
"""Build the public ClipSpeak daily feed from recent English YouTube videos.

The script stores links, titles, and caption/transcript text only. It never
downloads or writes video or audio files.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any, Iterable

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "feed.json"
CLIPS_PER_TOPIC = 3
MIN_CLIPS_PER_TOPIC = 2
WINDOW_SECONDS = 70
MIN_WINDOW_SECONDS = 35
FEED_VERSION = 1

TOPIC_ID_BY_LABEL = {
    "AI 与前沿科技": "ai",
    "数码与效率工具": "gadgets",
    "音乐 / 影视 / 流行文化": "culture",
    "游戏与二次元": "games",
    "日常口语与趣味科普": "daily",
    "足球篮球运动": "sports",
}
TOPIC_LABEL_BY_ID = {topic_id: label for label, topic_id in TOPIC_ID_BY_LABEL.items()}
ACCEPTED_TOPICS = set(TOPIC_ID_BY_LABEL) | set(TOPIC_LABEL_BY_ID)

TOPICS = [
    {
        "id": "ai_tech",
        "label": "AI 与前沿科技",
        "queries": [
            "artificial intelligence explained simply",
            "how AI works TED",
            "future of technology explained English",
        ],
        "ted_topics": [
            "https://www.ted.com/topics/ai",
            "https://www.ted.com/topics/technology",
        ],
        "keywords": ["ai", "artificial intelligence", "robot", "machine learning", "tech"],
    },
    {
        "id": "digital_tools",
        "label": "数码与效率工具",
        "queries": [
            "best productivity tools explained",
            "how smartphones work TED",
            "digital tools for everyday work English",
        ],
        "ted_topics": [
            "https://www.ted.com/topics/computers",
            "https://www.ted.com/topics/internet",
            "https://www.ted.com/topics/technology",
            "https://www.ted.com/topics/design",
        ],
        "keywords": [
            "computer",
            "phone",
            "app",
            "digital",
            "software",
            "internet",
            "device",
            "tool",
            "productivity",
            "note",
        ],
    },
    {
        "id": "pop_culture",
        "label": "音乐 / 影视 / 流行文化",
        "queries": [
            "music culture explained English",
            "film and pop culture TED",
            "why this song is popular explained",
        ],
        "ted_topics": [
            "https://www.ted.com/topics/film",
            "https://www.ted.com/topics/music",
            "https://www.ted.com/topics/entertainment",
        ],
        "keywords": ["music", "film", "movie", "song", "culture", "dance", "streaming", "costume"],
    },
    {
        "id": "games_anime",
        "label": "游戏与二次元",
        "queries": [
            "video games culture explained English",
            "why games matter TED",
            "animation and games explained",
        ],
        "ted_topics": [
            "https://www.ted.com/topics/gaming",
            "https://www.ted.com/topics/play",
        ],
        "keywords": ["game", "gaming", "play", "animation", "anime", "video game"],
    },
    {
        "id": "daily_science",
        "label": "日常口语与趣味科普",
        "queries": [
            "TED-Ed everyday science English",
            "interesting science explained simply",
            "BBC Learning English 6 Minute English",
        ],
        "ted_topics": [
            "https://www.ted.com/topics/science",
            "https://www.ted.com/talks",
            "https://www.ted.com/topics/health",
        ],
        "keywords": ["science", "sleep", "brain", "health", "phone", "why", "how"],
    },
    {
        "id": "sports",
        "label": "足球篮球运动",
        "queries": [
            "basketball explained English interview",
            "football soccer tactics explained English",
            "NBA basketball culture TED",
        ],
        "ted_topics": [
            "https://www.ted.com/topics/basketball",
            "https://www.ted.com/topics/soccer",
            "https://www.ted.com/topics/football",
            "https://www.ted.com/topics/sports",
        ],
        "keywords": [
            "football",
            "soccer",
            "basketball",
            "nba",
            "fifa",
            "jordan",
            "free kick",
        ],
    },
]

STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "but",
    "to",
    "of",
    "in",
    "on",
    "for",
    "with",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "it",
    "this",
    "that",
    "i",
    "you",
    "we",
    "they",
    "he",
    "she",
    "as",
    "at",
    "by",
    "from",
    "so",
    "if",
    "not",
    "do",
    "does",
    "did",
    "have",
    "has",
    "had",
    "my",
    "your",
    "our",
    "their",
}


class FeedError(RuntimeError):
    """Raised when a usable feed cannot be produced."""


class YouTubeBlocked(FeedError):
    """Raised when YouTube refuses caption or player requests."""


@dataclass
class Cue:
    start: float
    end: float
    text: str


@dataclass
class Candidate:
    video_id: str
    title: str
    source: str
    published_at: str | None = None
    duration: float | None = None


def log(message: str) -> None:
    print(message, flush=True)


def http_get(url: str, timeout: int = 25) -> bytes:
    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def http_post_json(url: str, payload: dict[str, Any], timeout: int = 25) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "User-Agent": USER_AGENT,
            "Content-Type": "application/json",
            "Accept-Language": "en-US,en;q=0.9",
        },
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def clean_text(text: str) -> str:
    text = unescape(text or "")
    text = text.replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\[(music|applause|laughter|音乐|掌声)\]", "", text, flags=re.I)
    text = re.sub(
        r"^(?:[A-Z]{1,3}|Producer|Host|Interviewer|Narrator)\s*:\s*",
        "",
        text,
    )
    return text.strip(" -")


def looks_english(text: str) -> bool:
    letters = re.findall(r"[A-Za-z]", text)
    if len(letters) < 8:
        return False
    non_latin = re.findall(r"[\u0400-\u04FF\u0600-\u06FF\u4E00-\u9FFF]", text)
    return len(non_latin) <= max(2, len(letters) // 12)


def youtube_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def utc_now_iso() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def normalize_topic(topic: str | None) -> str | None:
    if not topic:
        return None
    if topic in TOPIC_LABEL_BY_ID:
        return topic
    return TOPIC_ID_BY_LABEL.get(topic)


def clip_youtube_id(clip: dict[str, Any]) -> str:
    return str(clip.get("youtubeId") or clip.get("youtubeVideoId") or "")


def clip_bounds(start_seconds: float, end_seconds: float) -> tuple[int, int, int]:
    """Floor the clip start and ceil the clip end so integer playback covers the window."""
    start_sec = max(0, int(math.floor(float(start_seconds))))
    end_sec = int(math.ceil(float(end_seconds)))
    if end_sec <= start_sec:
        end_sec = start_sec + 1
    return start_sec, end_sec, end_sec - start_sec


def relative_clip_ms(absolute_seconds: float, start_sec: int) -> int:
    return max(0, int(round((float(absolute_seconds) - start_sec) * 1000)))


def transcript_line_times(line: dict[str, Any]) -> tuple[float, float]:
    start = line.get("start", line.get("startSeconds", 0.0))
    end = line.get("end", line.get("endSeconds", start))
    return float(start), float(end)


def convert_transcript_lines(
    lines: list[dict[str, Any]],
    start_sec: int,
    *,
    already_relative_ms: bool = False,
) -> list[dict[str, Any]]:
    converted: list[dict[str, Any]] = []
    for line in lines:
        if already_relative_ms:
            start_ms = max(0, int(round(float(line.get("startMs", 0)))))
            end_ms = max(start_ms, int(round(float(line.get("endMs", start_ms)))))
        else:
            abs_start, abs_end = transcript_line_times(line)
            start_ms = relative_clip_ms(abs_start, start_sec)
            end_ms = max(start_ms, relative_clip_ms(abs_end, start_sec))
        converted.append(
            {
                "startMs": start_ms,
                "endMs": end_ms,
                "en": clean_text(str(line.get("en") or "")),
                "zh": clean_text(str(line.get("zh") or "")),
            }
        )
    return converted


def normalize_phrase_text(text: str) -> str:
    return re.sub(r"[^a-z0-9']+", " ", (text or "").lower()).strip()


def example_for_phrase(
    phrase: str,
    transcript: list[dict[str, Any]],
    fallback_en: str,
    fallback_zh: str,
) -> tuple[str, str]:
    needle = normalize_phrase_text(phrase)
    needle_words = [word for word in needle.split() if word]
    singles: list[tuple[str, str]] = []
    pairs: list[tuple[str, str]] = []
    for index, line in enumerate(transcript):
        english = str(line.get("en") or "")
        chinese = str(line.get("zh") or fallback_zh)
        singles.append((english, chinese))
        if index + 1 < len(transcript):
            next_line = transcript[index + 1]
            pairs.append(
                (
                    f"{english} {next_line.get('en') or ''}".strip(),
                    f"{chinese} {next_line.get('zh') or ''}".strip(),
                )
            )
    best: tuple[int, str, str] | None = None
    for english, chinese in singles + pairs:
        haystack = normalize_phrase_text(english)
        if needle and needle in haystack:
            return english, chinese or fallback_zh
        overlap = sum(1 for word in needle_words if word in haystack.split())
        if overlap and (best is None or overlap > best[0]):
            best = (overlap, english, chinese)
    if best and best[0] >= max(1, len(needle_words) - 1):
        return best[1], best[2] or fallback_zh
    if transcript:
        return str(transcript[0].get("en") or fallback_en), str(
            transcript[0].get("zh") or fallback_zh
        )
    return fallback_en, fallback_zh


def expression_tip(phrase: str) -> str:
    return f"把 “{phrase}” 放回原句里跟读，注意连读和重音。"


def build_expression(
    clip_id: str,
    index: int,
    phrase: str,
    meaning_zh: str,
    transcript: list[dict[str, Any]],
    fallback_en: str,
    fallback_zh: str,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    existing = existing or {}
    example_en, example_zh = example_for_phrase(
        phrase, transcript, fallback_en, fallback_zh
    )
    return {
        "id": str(existing.get("id") or f"{clip_id}-expr-{index}"),
        "phrase": phrase,
        "meaningZh": meaning_zh,
        "exampleEn": str(existing.get("exampleEn") or example_en),
        "exampleZh": str(existing.get("exampleZh") or example_zh),
        "tip": str(existing.get("tip") or expression_tip(phrase)),
    }


def shadowing_target_text(clip: dict[str, Any]) -> str:
    target = clip.get("shadowingTarget")
    if isinstance(target, str) and target.strip():
        return clean_text(target)
    shadowing = clip.get("shadowing")
    if isinstance(shadowing, dict):
        return clean_text(str(shadowing.get("en") or ""))
    if isinstance(shadowing, str):
        return clean_text(shadowing)
    transcript = clip.get("transcript") or []
    if transcript:
        return clean_text(str(transcript[0].get("en") or ""))
    return ""


def is_legacy_clip(clip: dict[str, Any]) -> bool:
    if clip.get("youtubeVideoId") or "startSeconds" in clip or "endSeconds" in clip:
        return True
    if isinstance(clip.get("shadowing"), (dict, str)):
        return True
    transcript = clip.get("transcript") or []
    if transcript and ("start" in transcript[0] or "end" in transcript[0]):
        return True
    expressions = clip.get("expressions") or []
    if expressions and "phrase" not in expressions[0]:
        return True
    return False


def is_legacy_feed(feed: dict[str, Any] | None) -> bool:
    if not feed:
        return False
    if feed.get("version") != FEED_VERSION or not feed.get("generatedAt"):
        return True
    return any(is_legacy_clip(clip) for clip in feed.get("clips") or [])


def normalize_title(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def strip_youtube_title(title: str) -> str:
    title = re.split(r"\s+\|\s+", title or "", maxsplit=1)[0]
    title = re.sub(r"\s+-\s+[^-]+$", "", title)
    return title.strip()


def titles_match(left: str, right: str) -> bool:
    a = normalize_title(strip_youtube_title(left))
    b = normalize_title(strip_youtube_title(right))
    if not a or not b:
        return False
    if a == b:
        return True
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if len(shorter) >= 18 and shorter in longer:
        return True
    a_words = {word for word in a.split() if word not in STOPWORDS and len(word) > 2}
    b_words = {word for word in b.split() if word not in STOPWORDS and len(word) > 2}
    if len(a_words) < 2 or len(b_words) < 2:
        return False
    overlap = len(a_words & b_words) / max(len(a_words), len(b_words))
    return overlap >= 0.55


def youtube_oembed(video_id: str) -> dict[str, Any] | None:
    url = (
        "https://www.youtube.com/oembed?format=json&url="
        + urllib.parse.quote(youtube_url(video_id), safe="")
    )
    try:
        data = json.loads(http_get(url, timeout=15).decode("utf-8"))
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def youtube_oembed_title(video_id: str) -> str | None:
    data = youtube_oembed(video_id) or {}
    title = clean_text(data.get("title") or "")
    return title or None


def youtube_oembed_source(video_id: str) -> str | None:
    data = youtube_oembed(video_id) or {}
    source = clean_text(data.get("author_name") or "")
    return source or None


def clip_source_name(video_id: str, fallback: str | None = None) -> str:
    return youtube_oembed_source(video_id) or fallback or "YouTube"


def resolve_youtube_video(title: str, hinted_id: str | None = None) -> Candidate | None:
    if hinted_id:
        oembed_title = youtube_oembed_title(hinted_id)
        if oembed_title and titles_match(title, oembed_title):
            return Candidate(video_id=hinted_id, title=title, source="youtube-oembed")
    try:
        results = search_youtube(f"{title} TED", limit=6)
    except FeedError as exc:
        log(f"  Could not confirm YouTube video for {title!r}: {exc}")
        results = []
    for candidate in results:
        if titles_match(title, candidate.title):
            oembed_title = youtube_oembed_title(candidate.video_id)
            if oembed_title and not titles_match(title, oembed_title):
                continue
            return Candidate(
                video_id=candidate.video_id,
                title=title,
                source="youtube-search",
                duration=candidate.duration,
            )
    return None


def search_youtube(query: str, limit: int = 8) -> list[Candidate]:
    try:
        from yt_dlp import YoutubeDL
    except ImportError as exc:
        raise FeedError("yt-dlp is required. Install requirements.txt first.") from exc

    options = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": True,
        "noplaylist": True,
        "socket_timeout": 20,
    }
    try:
        with YoutubeDL(options) as ydl:
            info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
    except Exception as exc:  # noqa: BLE001 - surface the YouTube error clearly
        message = str(exc)
        if "not a bot" in message.lower() or "blocked" in message.lower():
            raise YouTubeBlocked(f"YouTube search blocked: {message}") from exc
        raise FeedError(f"YouTube search failed for {query!r}: {message}") from exc

    candidates: list[Candidate] = []
    for entry in info.get("entries") or []:
        video_id = entry.get("id")
        title = clean_text(entry.get("title") or "")
        if not video_id or not title or not looks_english(title):
            continue
        duration = entry.get("duration")
        if duration is not None and (duration < 50 or duration > 1500):
            continue
        candidates.append(
            Candidate(
                video_id=video_id,
                title=title,
                source="youtube-search",
                duration=float(duration) if duration else None,
            )
        )
    return candidates


def fetch_youtube_captions(video_id: str) -> list[Cue]:
    blocked_markers = (
        "not a bot",
        "requestblocked",
        "ipblocked",
        "login_required",
        "sign in to confirm",
    )
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
        from youtube_transcript_api._errors import (  # type: ignore
            IpBlocked,
            RequestBlocked,
            TranscriptsDisabled,
            VideoUnavailable,
        )
    except ImportError as exc:
        raise FeedError(
            "youtube-transcript-api is required. Install requirements.txt first."
        ) from exc

    try:
        api = YouTubeTranscriptApi()
        fetched = api.fetch(video_id, languages=["en", "en-US", "en-GB"])
        cues = []
        for item in fetched:
            text = clean_text(getattr(item, "text", ""))
            if not text:
                continue
            start = float(getattr(item, "start", 0.0))
            duration = float(getattr(item, "duration", 0.0) or 0.0)
            cues.append(Cue(start=start, end=start + max(duration, 0.8), text=text))
        if cues:
            return cues
    except (RequestBlocked, IpBlocked) as exc:
        raise YouTubeBlocked(
            f"YouTube blocked caption download for {video_id}: {exc}"
        ) from exc
    except (TranscriptsDisabled, VideoUnavailable):
        pass
    except Exception as exc:  # noqa: BLE001
        message = str(exc).lower()
        if any(marker in message for marker in blocked_markers):
            raise YouTubeBlocked(
                f"YouTube blocked caption download for {video_id}: {exc}"
            ) from exc

    return fetch_youtube_captions_innertube(video_id)


def fetch_youtube_captions_innertube(video_id: str) -> list[Cue]:
    payload = {
        "context": {
            "client": {
                "clientName": "WEB",
                "clientVersion": "2.20261222.00.00",
                "hl": "en",
                "gl": "US",
            }
        },
        "videoId": video_id,
    }
    try:
        data = http_post_json(
            "https://www.youtube.com/youtubei/v1/player?prettyPrint=false",
            payload,
        )
    except urllib.error.HTTPError as exc:
        if exc.code in {403, 429}:
            raise YouTubeBlocked(
                f"YouTube player API blocked for {video_id}: HTTP {exc.code}"
            ) from exc
        raise FeedError(f"YouTube player API failed for {video_id}: {exc}") from exc

    status = ((data.get("playabilityStatus") or {}).get("status") or "").upper()
    reason = (data.get("playabilityStatus") or {}).get("reason") or ""
    if status == "LOGIN_REQUIRED" or "not a bot" in reason.lower():
        raise YouTubeBlocked(
            f"YouTube blocked player/caption access for {video_id}: {reason or status}"
        )

    tracks = (
        ((data.get("captions") or {}).get("playerCaptionsTracklistRenderer") or {}).get(
            "captionTracks"
        )
        or []
    )
    english = [
        track
        for track in tracks
        if str(track.get("languageCode") or "").startswith("en")
    ]
    english.sort(key=lambda track: 0 if track.get("kind") != "asr" else 1)
    if not english:
        return []

    caption_url = english[0].get("baseUrl")
    if not caption_url:
        return []
    if "fmt=" not in caption_url:
        caption_url += "&fmt=json3"
    raw = http_get(caption_url)
    if not raw:
        return []
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError:
        return parse_caption_xml(raw.decode("utf-8", "replace"))

    cues: list[Cue] = []
    for event in parsed.get("events") or []:
        segs = event.get("segs") or []
        text = clean_text("".join(seg.get("utf8") or "" for seg in segs))
        if not text:
            continue
        start = float(event.get("tStartMs") or 0) / 1000.0
        duration = float(event.get("dDurationMs") or 0) / 1000.0
        cues.append(Cue(start=start, end=start + max(duration, 0.8), text=text))
    return cues


def parse_caption_xml(raw: str) -> list[Cue]:
    cues: list[Cue] = []
    for match in re.finditer(
        r'<text start="([^"]+)"(?: dur="([^"]+)")?[^>]*>(.*?)</text>',
        raw,
        flags=re.S,
    ):
        text = clean_text(re.sub(r"<[^>]+>", "", match.group(3)))
        if not text:
            continue
        start = float(match.group(1))
        duration = float(match.group(2) or 1.2)
        cues.append(Cue(start=start, end=start + duration, text=text))
    return cues


def ted_talk_slugs(topic_url: str) -> list[str]:
    try:
        html = http_get(topic_url).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        log(f"  TED listing failed: {topic_url} ({exc})")
        return []
    slugs = []
    for slug in re.findall(r'href="(/talks/[a-z0-9_]+)"', html):
        if slug not in slugs and slug != "/talks/":
            slugs.append(slug)
    return slugs


def fetch_ted_talk(slug: str) -> tuple[Candidate, list[Cue]] | None:
    url = urllib.parse.urljoin("https://www.ted.com", slug)
    try:
        html = http_get(url).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        log(f"  TED talk failed: {url} ({exc})")
        return None
    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        html,
    )
    if not match:
        return None
    data = json.loads(match.group(1))
    page = ((data.get("props") or {}).get("pageProps") or {})
    video = page.get("videoData") or {}
    title = clean_text(video.get("title") or "")
    player = video.get("playerData")
    if isinstance(player, str):
        try:
            player = json.loads(player)
        except json.JSONDecodeError:
            player = {}
    external = (player or {}).get("external") or {}
    video_id = external.get("code") if external.get("service") == "YouTube" else None
    if not video_id:
        dumped = json.dumps(video)
        found = re.search(
            r'"service":\s*"YouTube".{0,80}"code":\s*"([A-Za-z0-9_-]{11})"',
            dumped,
        )
        video_id = found.group(1) if found else None
    if not title:
        return None
    resolved = resolve_youtube_video(title, video_id)
    if not resolved:
        log(f"  Skipping TED talk without a matching public YouTube video: {title}")
        return None
    video_id = resolved.video_id

    paragraphs = (
        (((page.get("transcriptData") or {}).get("translation") or {}).get("paragraphs"))
        or []
    )
    raw_cues: list[tuple[float, str]] = []
    for paragraph in paragraphs:
        for cue in paragraph.get("cues") or []:
            text = clean_text(cue.get("text") or "")
            if text:
                raw_cues.append((float(cue.get("time") or 0) / 1000.0, text))
    cues: list[Cue] = []
    for index, (start, text) in enumerate(raw_cues):
        end = raw_cues[index + 1][0] if index + 1 < len(raw_cues) else start + 3.0
        cues.append(Cue(start=start, end=max(end, start + 0.8), text=text))
    if len(cues) < 4:
        return None
    candidate = Candidate(
        video_id=video_id,
        title=title,
        source="ted-transcript",
        published_at=video.get("publishedAt"),
        duration=float(video.get("duration") or 0) or None,
    )
    return candidate, cues


def merge_cues(cues: list[Cue]) -> list[Cue]:
    merged: list[Cue] = []
    current: Cue | None = None
    for cue in cues:
        text = clean_text(cue.text)
        if not text:
            continue
        if current is None:
            current = Cue(start=cue.start, end=cue.end, text=text)
            continue
        combined = f"{current.text} {text}".strip()
        ends_sentence = bool(re.search(r'[.!?]"?$', current.text))
        if (not ends_sentence) and len(combined.split()) <= 28:
            current = Cue(start=current.start, end=cue.end, text=combined)
        else:
            merged.append(current)
            current = Cue(start=cue.start, end=cue.end, text=text)
    if current:
        merged.append(current)
    return merged


def select_window(cues: list[Cue]) -> list[Cue]:
    usable = [
        cue
        for cue in merge_cues(cues)
        if looks_english(cue.text) and len(cue.text) > 12
    ]
    if len(usable) < 3:
        return []
    start_index = 0
    for index, cue in enumerate(usable):
        if cue.start >= 8:
            start_index = index
            break
    window: list[Cue] = []
    window_start = usable[start_index].start
    for cue in usable[start_index:]:
        window.append(cue)
        if cue.end - window_start >= WINDOW_SECONDS:
            break
    if not window or window[-1].end - window[0].start < MIN_WINDOW_SECONDS:
        return []
    return window


def split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+", text)
    return [part.strip() for part in parts if len(part.strip()) > 12]


def pick_shadowing(window: list[Cue]) -> str:
    sentences: list[str] = []
    for cue in window:
        sentences.extend(split_sentences(cue.text) or [cue.text])
    ranked = sorted(
        sentences,
        key=lambda sentence: (
            0 if 8 <= len(sentence.split()) <= 18 else 1,
            abs(len(sentence.split()) - 12),
        ),
    )
    return ranked[0] if ranked else window[0].text


def pick_expressions(window: list[Cue], shadowing: str) -> list[str]:
    text = " ".join(cue.text for cue in window)
    words = re.findall(r"[A-Za-z']+", text)
    scored: list[tuple[int, str]] = []
    for size in (4, 3, 2):
        for index in range(0, max(0, len(words) - size + 1)):
            chunk = words[index : index + size]
            lowered = [word.lower() for word in chunk]
            if lowered[0] in STOPWORDS or lowered[-1] in STOPWORDS:
                continue
            if any(len(word) < 4 for word in chunk):
                continue
            phrase = " ".join(chunk)
            score = size * 3 + sum(len(word) for word in chunk)
            if phrase.lower() in shadowing.lower():
                score += 4
            scored.append((score, phrase))
    unique: list[str] = []
    for _, phrase in sorted(scored, key=lambda item: item[0], reverse=True):
        if phrase.lower() not in {item.lower() for item in unique}:
            unique.append(phrase)
        if len(unique) == 2:
            break
    if not unique:
        unique = [shadowing]
    return unique[:2]


def topic_score(topic: dict[str, Any], title: str) -> int:
    lowered = title.lower()
    return sum(2 if " " in keyword else 1 for keyword in topic["keywords"] if keyword in lowered)


def translate_lines(lines: list[str]) -> list[str]:
    translated: list[str] = []
    batch: list[str] = []
    batch_chars = 0
    for line in lines:
        if batch and batch_chars + len(line) > 800:
            translated.extend(translate_batch(batch))
            batch = []
            batch_chars = 0
            time.sleep(0.35)
        batch.append(line)
        batch_chars += len(line)
    if batch:
        translated.extend(translate_batch(batch))
    if len(translated) != len(lines):
        raise FeedError("Chinese translation returned an unexpected number of lines.")
    return translated


def translate_batch(lines: list[str]) -> list[str]:
    query = "\n".join(lines)
    url = (
        "https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=zh-CN&dt=t&q="
        + urllib.parse.quote(query)
    )
    last_error: Exception | None = None
    for attempt in range(4):
        try:
            raw = http_get(url, timeout=20)
            data = json.loads(raw.decode("utf-8"))
            joined = "".join(part[0] for part in data[0] if part and part[0])
            pieces = [piece.strip() for piece in joined.split("\n")]
            if len(pieces) == len(lines) and all(pieces):
                return pieces
            # Fall back to one request per line if the batch split drifted.
            return [translate_one(line) for line in lines]
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            time.sleep(1.2 * (attempt + 1))
    raise FeedError(f"Chinese translation failed: {last_error}")


def translate_one(text: str) -> str:
    url = (
        "https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=zh-CN&dt=t&q="
        + urllib.parse.quote(text)
    )
    raw = http_get(url, timeout=20)
    data = json.loads(raw.decode("utf-8"))
    translated = "".join(part[0] for part in data[0] if part and part[0]).strip()
    if not translated:
        raise FeedError(f"Empty translation for: {text}")
    return translated


def build_clip(topic_label: str, candidate: Candidate, cues: list[Cue]) -> dict[str, Any] | None:
    window = select_window(cues)
    if not window:
        return None
    english_lines = [cue.text for cue in window]
    shadowing_en = pick_shadowing(window)
    expressions_en = pick_expressions(window, shadowing_en)
    translations = translate_lines(
        english_lines + expressions_en + [shadowing_en, candidate.title]
    )
    line_zh = translations[: len(english_lines)]
    expression_zh = translations[len(english_lines) : len(english_lines) + len(expressions_en)]
    title_zh = translations[-1]
    start_sec, end_sec, duration_sec = clip_bounds(window[0].start, window[-1].end)
    clip_id = f"{candidate.video_id}-{start_sec}"
    transcript = convert_transcript_lines(
        [
            {
                "start": cue.start,
                "end": cue.end,
                "en": cue.text,
                "zh": zh,
            }
            for cue, zh in zip(window, line_zh)
        ],
        start_sec,
    )
    fallback_zh = next((line["zh"] for line in transcript if line["zh"]), title_zh)
    topic_id = normalize_topic(topic_label) or topic_label
    source_fallback = "TED" if candidate.source == "ted-transcript" else "YouTube"
    return {
        "id": clip_id,
        "topic": topic_id,
        "title": candidate.title,
        "titleZh": title_zh,
        "youtubeId": candidate.video_id,
        "youtubeUrl": youtube_url(candidate.video_id),
        "startSec": start_sec,
        "endSec": end_sec,
        "durationSec": duration_sec,
        "source": clip_source_name(candidate.video_id, source_fallback),
        "transcript": transcript,
        "expressions": [
            build_expression(
                clip_id,
                index,
                phrase,
                meaning,
                transcript,
                shadowing_en,
                fallback_zh,
            )
            for index, (phrase, meaning) in enumerate(
                zip(expressions_en, expression_zh), start=1
            )
        ],
        "shadowingTarget": shadowing_en,
    }


def convert_legacy_clip(
    clip: dict[str, Any],
    *,
    title_zh: str | None = None,
    source: str | None = None,
) -> dict[str, Any]:
    video_id = clip_youtube_id(clip)
    transcript_in = list(clip.get("transcript") or [])
    already_relative_ms = bool(
        transcript_in
        and "startMs" in transcript_in[0]
        and "start" not in transcript_in[0]
        and "startSec" in clip
    )
    if "startSec" in clip and "endSec" in clip:
        start_sec = int(clip["startSec"])
        end_sec = int(clip["endSec"])
        duration_sec = int(clip.get("durationSec") or (end_sec - start_sec))
    else:
        raw_start = clip.get("startSeconds", clip.get("startSec", 0.0))
        raw_end = clip.get("endSeconds", clip.get("endSec", raw_start))
        if transcript_in and "start" in transcript_in[0]:
            raw_start = min(float(raw_start), float(transcript_in[0]["start"]))
            raw_end = max(float(raw_end), float(transcript_in[-1]["end"]))
        start_sec, end_sec, duration_sec = clip_bounds(float(raw_start), float(raw_end))

    transcript = convert_transcript_lines(
        transcript_in,
        start_sec,
        already_relative_ms=already_relative_ms,
    )
    clip_id = str(clip.get("id") or f"{video_id}-{start_sec}")
    shadowing_target = shadowing_target_text(clip)
    fallback_en = shadowing_target or (transcript[0]["en"] if transcript else clip.get("title") or "")
    fallback_zh = (
        (transcript[0]["zh"] if transcript else "")
        or str(clip.get("titleZh") or title_zh or "")
    )
    expressions: list[dict[str, Any]] = []
    for index, item in enumerate(clip.get("expressions") or [], start=1):
        if not isinstance(item, dict):
            continue
        phrase = clean_text(str(item.get("phrase") or item.get("en") or ""))
        meaning = clean_text(str(item.get("meaningZh") or item.get("zh") or ""))
        if not phrase:
            continue
        rebuilt = build_expression(
            clip_id,
            index,
            phrase,
            meaning or phrase,
            transcript,
            fallback_en,
            fallback_zh or meaning or phrase,
        )
        if item.get("id"):
            rebuilt["id"] = str(item["id"])
        if item.get("tip"):
            rebuilt["tip"] = str(item["tip"])
        expressions.append(rebuilt)
    topic_id = normalize_topic(str(clip.get("topic") or "")) or str(clip.get("topic") or "")
    resolved_title_zh = clean_text(
        str(clip.get("titleZh") or title_zh or "")
    ) or clean_text(str(clip.get("title") or ""))
    resolved_source = clean_text(
        str(clip.get("source") or source or "")
    ) or clip_source_name(video_id)
    return {
        "id": clip_id,
        "topic": topic_id,
        "title": clean_text(str(clip.get("title") or "")),
        "titleZh": resolved_title_zh,
        "youtubeId": video_id,
        "youtubeUrl": str(clip.get("youtubeUrl") or youtube_url(video_id)),
        "startSec": start_sec,
        "endSec": end_sec,
        "durationSec": duration_sec,
        "source": resolved_source,
        "transcript": transcript,
        "expressions": expressions,
        "shadowingTarget": shadowing_target,
    }


def convert_feed(feed: dict[str, Any], *, translate_missing: bool = True) -> dict[str, Any]:
    clips_in = list(feed.get("clips") or [])
    missing_titles = [
        str(clip.get("title") or "")
        for clip in clips_in
        if not clean_text(str(clip.get("titleZh") or ""))
    ]
    translated_titles: dict[str, str] = {}
    if translate_missing and missing_titles:
        unique_titles = list(dict.fromkeys(title for title in missing_titles if title))
        try:
            translated = translate_lines(unique_titles)
            translated_titles = dict(zip(unique_titles, translated))
        except Exception as exc:  # noqa: BLE001
            log(f"Could not translate clip titles: {exc}")
    converted_clips = []
    for clip in clips_in:
        title = str(clip.get("title") or "")
        converted_clips.append(
            convert_legacy_clip(
                clip,
                title_zh=clip.get("titleZh") or translated_titles.get(title),
                source=clip.get("source"),
            )
        )
    generated_at = (
        feed.get("generatedAt")
        or feed.get("updatedAt")
        or utc_now_iso()
    )
    return {
        "version": FEED_VERSION,
        "generatedAt": generated_at,
        "updatedAt": feed.get("updatedAt") or generated_at,
        "clips": converted_clips,
    }


def title_matches(topic: dict[str, Any], title: str) -> bool:
    lowered = title.lower()
    return any(keyword in lowered for keyword in topic["keywords"])


def collect_topic_clips(
    topic: dict[str, Any],
    used_ids: set[str],
    youtube_blocked: bool,
) -> tuple[list[dict[str, Any]], bool]:
    clips: list[dict[str, Any]] = []
    log(f"Topic: {topic['label']}")

    if not youtube_blocked:
        for query in topic["queries"]:
            if len(clips) >= CLIPS_PER_TOPIC:
                break
            log(f"  Searching YouTube: {query}")
            try:
                candidates = search_youtube(query)
            except YouTubeBlocked as exc:
                log(f"  YouTube search blocked: {exc}")
                youtube_blocked = True
                break
            except FeedError as exc:
                log(f"  Search warning: {exc}")
                continue
            for candidate in candidates:
                if candidate.video_id in used_ids:
                    continue
                try:
                    cues = fetch_youtube_captions(candidate.video_id)
                except YouTubeBlocked as exc:
                    log(f"  {exc}")
                    youtube_blocked = True
                    break
                except Exception as exc:  # noqa: BLE001
                    log(f"  Captions unavailable for {candidate.video_id}: {exc}")
                    continue
                clip = build_clip(topic["label"], candidate, cues)
                if not clip:
                    continue
                clips.append(clip)
                used_ids.add(candidate.video_id)
                log(f"  Added YouTube captions: {candidate.title}")
                if len(clips) >= CLIPS_PER_TOPIC:
                    break
            if youtube_blocked:
                break

    if len(clips) < CLIPS_PER_TOPIC:
        log("  Falling back to public TED transcripts linked to YouTube videos.")
        slugs: list[str] = []
        for topic_url in topic["ted_topics"]:
            for slug in ted_talk_slugs(topic_url):
                if slug not in slugs:
                    slugs.append(slug)
        fetched_talks: list[tuple[int, Candidate, list[Cue]]] = []
        for slug in slugs:
            fetched = fetch_ted_talk(slug)
            if not fetched:
                continue
            candidate, cues = fetched
            if candidate.video_id in used_ids:
                continue
            fetched_talks.append((topic_score(topic, candidate.title), candidate, cues))
        fetched_talks.sort(key=lambda item: item[0], reverse=True)
        for score, candidate, cues in fetched_talks:
            if len(clips) >= CLIPS_PER_TOPIC:
                break
            if candidate.video_id in used_ids:
                continue
            if topic["id"] in {"sports", "games_anime", "pop_culture", "digital_tools"} and score <= 0:
                continue
            clip = build_clip(topic["label"], candidate, cues)
            if not clip:
                continue
            clips.append(clip)
            used_ids.add(candidate.video_id)
            log(f"  Added TED transcript: {candidate.title} ({candidate.video_id})")

        if len(clips) < MIN_CLIPS_PER_TOPIC:
            for score, candidate, cues in fetched_talks:
                if len(clips) >= CLIPS_PER_TOPIC:
                    break
                if candidate.video_id in used_ids:
                    continue
                clip = build_clip(topic["label"], candidate, cues)
                if not clip:
                    continue
                clips.append(clip)
                used_ids.add(candidate.video_id)
                log(f"  Added broader topic transcript: {candidate.title}")

    return clips, youtube_blocked


def validate_clip_contract(clip: dict[str, Any]) -> None:
    clip_id = clip.get("id")
    required = [
        "id",
        "topic",
        "title",
        "titleZh",
        "youtubeId",
        "youtubeUrl",
        "startSec",
        "endSec",
        "durationSec",
        "source",
        "transcript",
        "expressions",
        "shadowingTarget",
    ]
    missing = [field for field in required if clip.get(field) in (None, "", [])]
    if missing:
        raise FeedError(f"Clip {clip_id} is missing fields: {', '.join(missing)}")
    if clip.get("topic") not in ACCEPTED_TOPICS:
        raise FeedError(f"Unexpected topic identifier: {clip.get('topic')}")
    if clip.get("youtubeId") not in str(clip.get("youtubeUrl") or ""):
        raise FeedError(f"Clip {clip_id} has a mismatched YouTube URL.")
    for field in ("startSec", "endSec", "durationSec"):
        value = clip.get(field)
        if not isinstance(value, int) or isinstance(value, bool):
            raise FeedError(f"Clip {clip_id} field {field} must be an integer.")
    if clip["endSec"] <= clip["startSec"]:
        raise FeedError(f"Clip {clip_id} has an invalid time window.")
    if clip["durationSec"] != clip["endSec"] - clip["startSec"]:
        raise FeedError(f"Clip {clip_id} durationSec does not match startSec/endSec.")
    if not isinstance(clip.get("shadowingTarget"), str):
        raise FeedError(f"Clip {clip_id} shadowingTarget must be a plain English string.")
    if clip.get("shadowing") is not None:
        raise FeedError(f"Clip {clip_id} still has a legacy shadowing object.")
    transcript = clip.get("transcript") or []
    if len(transcript) < 3:
        raise FeedError(f"Clip {clip_id} is missing transcript lines.")
    previous_end = 0
    max_ms = clip["durationSec"] * 1000
    for line in transcript:
        if "start" in line or "end" in line:
            raise FeedError(
                f"Clip {clip_id} still has legacy transcript start/end fields."
            )
        start_ms = line.get("startMs")
        end_ms = line.get("endMs")
        if not isinstance(start_ms, int) or not isinstance(end_ms, int):
            raise FeedError(f"Clip {clip_id} transcript times must be integer milliseconds.")
        if start_ms < 0 or end_ms < start_ms:
            raise FeedError(f"Clip {clip_id} has an invalid transcript interval.")
        if start_ms + 1500 < previous_end:
            raise FeedError(f"Clip {clip_id} transcript lines are out of order.")
        if end_ms > max_ms + 1500:
            raise FeedError(f"Clip {clip_id} transcript extends past the clip window.")
        if not line.get("en") or not line.get("zh"):
            raise FeedError(f"Clip {clip_id} transcript lines need en and zh.")
        previous_end = end_ms
    expressions = clip.get("expressions") or []
    if not expressions:
        raise FeedError(f"Clip {clip_id} is missing study notes.")
    for expression in expressions:
        for field in ("id", "phrase", "meaningZh", "exampleEn", "exampleZh", "tip"):
            if not expression.get(field):
                raise FeedError(f"Clip {clip_id} expression is missing {field}.")


def validate_feed(
    feed: dict[str, Any],
    *,
    check_youtube_titles: bool = True,
    require_topic_coverage: bool = True,
) -> None:
    if feed.get("version") != FEED_VERSION:
        raise FeedError("Feed is missing integer version 1.")
    if not isinstance(feed.get("generatedAt"), str) or not feed.get("clips"):
        raise FeedError("Feed is missing generatedAt or clips.")
    counts = {topic_id: 0 for topic_id in TOPIC_LABEL_BY_ID}
    for clip in feed["clips"]:
        validate_clip_contract(clip)
        topic_id = normalize_topic(clip.get("topic"))
        if topic_id not in counts:
            raise FeedError(f"Unexpected topic identifier: {clip.get('topic')}")
        counts[topic_id] += 1
        if check_youtube_titles:
            oembed_title = youtube_oembed_title(clip["youtubeId"])
            if oembed_title and not titles_match(clip["title"], oembed_title):
                raise FeedError(
                    f"Clip {clip.get('id')} YouTube title does not match: {oembed_title}"
                )
    if require_topic_coverage:
        missing = [
            TOPIC_LABEL_BY_ID[topic_id]
            for topic_id, count in counts.items()
            if count < MIN_CLIPS_PER_TOPIC
        ]
        if missing:
            raise FeedError(
                "Not enough clips for: " + ", ".join(f"{label}" for label in missing)
            )


def load_existing(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def write_feed(path: Path, feed: dict[str, Any]) -> None:
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(feed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def generate() -> dict[str, Any]:
    used_ids: set[str] = set()
    clips: list[dict[str, Any]] = []
    youtube_blocked = False

    for topic in TOPICS:
        topic_clips, youtube_blocked = collect_topic_clips(
            topic, used_ids, youtube_blocked
        )
        clips.extend(topic_clips)
        log(f"  Collected {len(topic_clips)} clip(s) for {topic['label']}")

    generated_at = utc_now_iso()
    feed = {
        "version": FEED_VERSION,
        "generatedAt": generated_at,
        "updatedAt": generated_at,
        "clips": clips,
    }
    validate_feed(feed)
    if youtube_blocked:
        log(
            "WARNING: YouTube blocked caption/player requests from this runner. "
            "The feed was built from public transcripts for the linked YouTube videos."
        )
    return feed


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--keep-existing-on-failure",
        action="store_true",
        default=True,
        help="Leave the previous feed.json in place if generation fails.",
    )
    parser.add_argument(
        "--convert-existing",
        action="store_true",
        help="Convert an existing feed.json to the current app contract without fetching new videos.",
    )
    parser.add_argument(
        "--skip-title-check",
        action="store_true",
        help="Skip YouTube oEmbed title checks during validation.",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def compatible_existing_feed(existing: dict[str, Any] | None) -> dict[str, Any] | None:
    if not existing:
        return None
    if is_legacy_feed(existing):
        log("Converting the previous feed to the current app contract.")
        converted = convert_feed(existing)
        validate_feed(converted, check_youtube_titles=False)
        return converted
    validate_feed(existing, check_youtube_titles=False)
    return existing


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    output: Path = args.output
    existing = load_existing(output)
    if args.convert_existing:
        if not existing:
            log(f"ERROR: No existing feed found at {output}")
            return 1
        try:
            feed = convert_feed(existing)
            validate_feed(feed, check_youtube_titles=not args.skip_title_check)
            write_feed(output, feed)
            log(f"Converted {len(feed['clips'])} clips in {output}")
            return 0
        except Exception as exc:  # noqa: BLE001
            log(f"ERROR: {exc}")
            return 1
    try:
        feed = generate()
        write_feed(output, feed)
        log(f"Wrote {len(feed['clips'])} clips to {output}")
        return 0
    except Exception as exc:  # noqa: BLE001
        log(f"ERROR: {exc}")
        if existing and args.keep_existing_on_failure:
            try:
                compatible = compatible_existing_feed(existing)
                if compatible and compatible != existing:
                    write_feed(output, compatible)
                    log(f"Kept a converted compatible feed at {output}")
                else:
                    log(f"Kept the last good feed at {output}")
            except Exception as convert_exc:  # noqa: BLE001
                log(f"Could not convert the previous feed: {convert_exc}")
                log(f"Kept the last good feed at {output}")
        elif output.exists():
            log(f"Did not replace existing {output}")
        else:
            log("No previous feed.json was available to keep.")
        return 2 if isinstance(exc, YouTubeBlocked) else 1


if __name__ == "__main__":
    sys.exit(main())
