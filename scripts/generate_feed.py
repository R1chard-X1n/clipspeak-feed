#!/usr/bin/env python3
"""Build the public ClipSpeak daily feed from recent English YouTube videos.

The script stores links, titles, and caption/transcript text only. It never
downloads or writes video or audio files.
"""

from __future__ import annotations

import argparse
import json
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


def youtube_oembed_title(video_id: str) -> str | None:
    url = (
        "https://www.youtube.com/oembed?format=json&url="
        + urllib.parse.quote(youtube_url(video_id), safe="")
    )
    try:
        data = json.loads(http_get(url, timeout=15).decode("utf-8"))
    except Exception:
        return None
    title = clean_text(data.get("title") or "")
    return title or None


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
    translations = translate_lines(english_lines + expressions_en + [shadowing_en])
    line_zh = translations[: len(english_lines)]
    expression_zh = translations[len(english_lines) : len(english_lines) + len(expressions_en)]
    shadowing_zh = translations[-1]
    return {
        "id": f"{candidate.video_id}-{int(window[0].start)}",
        "topic": topic_label,
        "title": candidate.title,
        "youtubeVideoId": candidate.video_id,
        "youtubeUrl": youtube_url(candidate.video_id),
        "startSeconds": round(window[0].start, 2),
        "endSeconds": round(window[-1].end, 2),
        "transcript": [
            {
                "start": round(cue.start, 2),
                "end": round(cue.end, 2),
                "en": cue.text,
                "zh": zh,
            }
            for cue, zh in zip(window, line_zh)
        ],
        "expressions": [
            {"en": en, "zh": zh} for en, zh in zip(expressions_en, expression_zh)
        ],
        "shadowing": {"en": shadowing_en, "zh": shadowing_zh},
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


def validate_feed(feed: dict[str, Any]) -> None:
    if not isinstance(feed.get("updatedAt"), str) or not feed.get("clips"):
        raise FeedError("Feed is missing updatedAt or clips.")
    counts = {topic["label"]: 0 for topic in TOPICS}
    for clip in feed["clips"]:
        topic = clip.get("topic")
        if topic not in counts:
            raise FeedError(f"Unexpected topic identifier: {topic}")
        counts[topic] += 1
        if clip.get("youtubeVideoId") not in clip.get("youtubeUrl", ""):
            raise FeedError(f"Clip {clip.get('id')} has a mismatched YouTube URL.")
        oembed_title = youtube_oembed_title(clip["youtubeVideoId"])
        if oembed_title and not titles_match(clip["title"], oembed_title):
            raise FeedError(
                f"Clip {clip.get('id')} YouTube title does not match: {oembed_title}"
            )
        if len(clip.get("transcript") or []) < 3:
            raise FeedError(f"Clip {clip.get('id')} is missing transcript lines.")
        if not clip.get("expressions") or not clip.get("shadowing"):
            raise FeedError(f"Clip {clip.get('id')} is missing study notes.")
    missing = [label for label, count in counts.items() if count < MIN_CLIPS_PER_TOPIC]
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

    feed = {
        "updatedAt": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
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
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)
    output: Path = args.output
    existing = load_existing(output)
    try:
        feed = generate()
        write_feed(output, feed)
        log(f"Wrote {len(feed['clips'])} clips to {output}")
        return 0
    except Exception as exc:  # noqa: BLE001
        log(f"ERROR: {exc}")
        if existing:
            log(f"Kept the last good feed at {output}")
        elif output.exists():
            log(f"Did not replace existing {output}")
        else:
            log("No previous feed.json was available to keep.")
        return 2 if isinstance(exc, YouTubeBlocked) else 1


if __name__ == "__main__":
    sys.exit(main())
