"""DeeVibe YouTube catalogue collector.

Collects real Hindi/Punjabi music candidates from targeted YouTube searches
and the configured priority artists' upload playlists. Candidate language and
mood labels are discovery estimates and remain marked provisional.
"""

import csv
import json
import math
import os
import re
import ssl
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import certifi
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

API_KEY = os.getenv("YOUTUBE_API_KEY", "").strip()
BASE_URL = "https://www.googleapis.com/youtube/v3"
DATA_DIR = ROOT / "data"
CACHE_FILE = DATA_DIR / "youtube_music_cache.json"
CANDIDATE_FILE = DATA_DIR / "indian_music_candidates.csv"
REVIEW_FILE = DATA_DIR / "music_review.csv"
MOOD_FILE = DATA_DIR / "mood_labels.csv"

CACHE_HOURS = 12
TARGET_TRACKS = 100
MAX_RESULTS_PER_QUERY = 50
MIN_DURATION_SECONDS = 75
MAX_DURATION_SECONDS = 720
LOOKBACK_DAYS = 730

# These channel IDs were used in the earlier DeeVibe channel-upload check.
# Their uploads are still checked by title and duration before inclusion.
PRIORITY_CHANNELS = {
    "Karan Aujla": {
        "channel_id": "UC3XBkDeCVXCoCofFgfUZXGw",
        "language": "Punjabi",
        "genre": "Punjabi Pop/Rap",
        "mood_tags": "confidence,energetic,punjabi",
        "valence": 6.8,
        "arousal": 7.8,
    },
    "DIVINE": {
        "channel_id": "UCFX8go5jeQ_9_Pk9WFl5tmA",
        "language": "Hindi/Hinglish",
        "genre": "Indian Hip-hop/Rap",
        "mood_tags": "rap,confidence,energetic",
        "valence": 6.5,
        "arousal": 8.2,
    },
    "Badshah": {
        "channel_id": "UCUQg_UBQfVjptn7Wqcgzz-w",
        "language": "Hindi",
        "genre": "Hindi Pop/Rap",
        "mood_tags": "pop,party,energetic",
        "valence": 7.3,
        "arousal": 7.8,
    },
    "Anuv Jain": {
        "channel_id": "UCafUh796DToiY2U3s7X_WTw",
        "language": "Hindi",
        "genre": "Hindi Indie Pop",
        "mood_tags": "romantic,melodic,peaceful",
        "valence": 7.8,
        "arousal": 4.2,
    },
}

# Each query has a discovery language/style and an explicitly provisional
# editorial mood estimate. YouTube relevanceLanguage is not a strict filter.
DISCOVERY_QUERIES = [
    ("Hindi", "Hindi Pop", "latest Hindi song official music video 2026", "pop,melodic", 7.0, 6.0, "hi"),
    ("Hindi", "Hindi Romantic", "latest Hindi romantic song official music video 2026", "romantic,melodic", 8.0, 4.0, "hi"),
    ("Hindi", "Hindi Indie Pop", "Hindi indie pop official music video 2026", "indie,melodic,peaceful", 7.0, 4.5, "hi"),
    ("Hindi", "Hindi Rap", "Hindi rap desi hip hop official music video 2026", "rap,confidence,energetic", 6.8, 8.3, "hi"),
    ("Hindi", "Hindi Hip-hop", "Indian hip hop Hindi official music video 2026", "hiphop,rap,energetic", 6.8, 8.2, "hi"),
    ("Punjabi", "Punjabi Pop", "latest Punjabi song official music video 2026", "punjabi,pop,energetic", 7.0, 7.0, "pa"),
    ("Punjabi", "Punjabi Romantic", "Punjabi romantic song official music video 2026", "punjabi,romantic,melodic", 8.0, 4.5, "pa"),
    ("Punjabi", "Punjabi Rap", "Punjabi rap official music video 2026", "punjabi,rap,confidence", 6.8, 8.2, "pa"),
    ("Punjabi", "Punjabi Hip-hop", "Punjabi hip hop official music video 2026", "punjabi,hiphop,energetic", 6.8, 8.0, "pa"),
    ("Punjabi", "Punjabi Indie Pop", "Punjabi indie pop song official music video 2026", "punjabi,indie,melodic", 7.0, 5.5, "pa"),
]

OUT_OF_SCOPE_TERMS = {
    "bhojpuri", "haryanvi", "magahi", "telugu", "tamil", "malayalam",
    "kannada", "marathi", "bengali", "gujarati", "odia", "assamese",
    "rajasthani", "nepali", "sindhi",
}

NON_SONG_TERMS = {
    "shorts", "short video", "teaser", "trailer", "announcement",
    "behind the scenes", "behind-the-scenes", "interview", "reaction",
    "review", "podcast", "compilation", "best of", "top 10 songs",
    "full album", "playlist", "fan made", "fanmade", "cover version",
    "dance cover", "status video", "whatsapp status", "reel edit",
    "slowed reverb", "sped up", "8d audio", "karaoke",
}

PRIORITY_NAMES = tuple(PRIORITY_CHANNELS.keys())


def youtube_request(endpoint, params):
    """Call YouTube Data API using the local key and verified TLS certificates."""
    if not API_KEY:
        raise RuntimeError("YOUTUBE_API_KEY is missing from the project .env file.")

    query = urlencode({**params, "key": API_KEY})
    request = Request(
        f"{BASE_URL}/{endpoint}?{query}",
        headers={"Accept": "application/json", "User-Agent": "DeeVibe/1.0"},
    )
    context = ssl.create_default_context(cafile=certifi.where())

    try:
        with urlopen(request, timeout=25, context=context) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        try:
            payload = json.loads(error.read().decode("utf-8"))
            message = payload.get("error", {}).get("message", "Unknown YouTube API error")
        except Exception:
            message = "Could not read YouTube API error response."
        raise RuntimeError(f"YouTube API error ({error.code}): {message}") from error
    except URLError as error:
        raise RuntimeError(f"Could not connect to YouTube: {error.reason}") from error


def parse_duration(value):
    """Convert an ISO-8601 YouTube duration such as PT3M12S into seconds."""
    match = re.fullmatch(
        r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or ""
    )
    if not match:
        return 0
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def has_script(text, start, end):
    return any(start <= ord(char) <= end for char in (text or ""))


def detect_language(title, description, fallback):
    text = f"{title or ''} {description or ''}"
    if has_script(text, 0x0A00, 0x0A7F):
        return "Punjabi", "Gurmukhi-script"
    if has_script(text, 0x0900, 0x097F):
        return "Hindi", "Devanagari-script"

    lower = text.casefold()
    if re.search(r"\b(punjabi|panjabi)\b", lower):
        return "Punjabi", "explicit-metadata"
    if re.search(r"\b(hindi|bollywood)\b", lower):
        return "Hindi", "explicit-metadata"
    return fallback, "search-query-candidate"


def is_out_of_scope(title, channel_title):
    text = f"{title or ''} {channel_title or ''}".casefold()
    return any(re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text) for term in OUT_OF_SCOPE_TERMS)


def is_non_song(title, duration_seconds):
    text = (title or "").casefold()
    if duration_seconds < MIN_DURATION_SECONDS or duration_seconds > MAX_DURATION_SECONDS:
        return True
    return any(term in text for term in NON_SONG_TERMS)


def read_cache():
    if not CACHE_FILE.exists():
        return None
    try:
        payload = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        cached_at = datetime.fromisoformat(payload["cached_at"])
        if datetime.now(timezone.utc) - cached_at < timedelta(hours=CACHE_HOURS):
            payload["cache_hit"] = True
            return payload
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def search_query(query, language):
    published_after = (
        datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    return youtube_request(
        "search",
        {
            "part": "snippet",
            "q": query,
            "type": "video",
            "regionCode": "IN",
            "relevanceLanguage": language,
            "order": "viewCount",
            "publishedAfter": published_after,
            "maxResults": MAX_RESULTS_PER_QUERY,
            "safeSearch": "moderate",
        },
    )


def get_priority_upload_ids():
    """Read latest uploads from the four known artist channels."""
    found = {}
    for artist, profile in PRIORITY_CHANNELS.items():
        channel_id = profile["channel_id"]
        uploads_playlist = "UU" + channel_id[2:]
        try:
            response = youtube_request(
                "playlistItems",
                {
                    "part": "snippet,contentDetails",
                    "playlistId": uploads_playlist,
                    "maxResults": 50,
                },
            )
        except RuntimeError as error:
            print(f"Warning: couldn't read {artist} uploads: {error}")
            continue

        for item in response.get("items", []):
            video_id = item.get("contentDetails", {}).get("videoId")
            if video_id:
                found.setdefault(video_id, {})
                found[video_id].update({
                    "priority_artist": artist,
                    "language_candidate": profile["language"],
                    "genre_candidate": profile["genre"],
                    "mood_tags": profile["mood_tags"],
                    "valence": profile["valence"],
                    "arousal": profile["arousal"],
                    "mood_source": "priority-artist editorial estimate",
                    "discovery_query": f"Official channel uploads: {artist}",
                    "source": "priority_artist_channel",
                })
    return found


def get_video_details(video_ids):
    videos = {}
    for start in range(0, len(video_ids), 50):
        batch = video_ids[start:start + 50]
        response = youtube_request(
            "videos",
            {
                "part": "snippet,statistics,contentDetails",
                "id": ",".join(batch),
            },
        )
        for item in response.get("items", []):
            videos[item["id"]] = item
    return videos


def make_candidate(video, source_meta):
    video_id = video["id"]
    snippet = video.get("snippet", {})
    stats = video.get("statistics", {})
    details = video.get("contentDetails", {})

    title = snippet.get("title", "").strip()
    channel_title = snippet.get("channelTitle", "").strip()
    description = snippet.get("description", "")
    duration_seconds = parse_duration(details.get("duration", ""))

    if not title or is_out_of_scope(title, channel_title):
        return None
    if is_non_song(title, duration_seconds):
        return None

    meta = source_meta or {}
    fallback_language = meta.get("language_candidate", "Hindi")
    language, language_confidence = detect_language(
        title, description, fallback_language
    )

    # Avoid turning an explicitly non-target language into Hindi/Punjabi.
    full_text = f"{title} {channel_title}".casefold()
    if any(term in full_text for term in OUT_OF_SCOPE_TERMS):
        return None

    priority_artist = meta.get("priority_artist", "")
    if not priority_artist:
        searchable = f"{title} {channel_title}".casefold()
        for artist in PRIORITY_NAMES:
            if artist.casefold() in searchable:
                priority_artist = artist
                break

    published = snippet.get("publishedAt", "")
    views = int(stats.get("viewCount", 0) or 0)
    likes = int(stats.get("likeCount", 0) or 0)
    views_per_day = 0
    age_days = LOOKBACK_DAYS

    if published:
        try:
            upload_date = datetime.fromisoformat(published.replace("Z", "+00:00"))
            age_days = max((datetime.now(timezone.utc) - upload_date).days, 1)
            views_per_day = round(views / age_days)
        except ValueError:
            pass

    thumbs = snippet.get("thumbnails", {})
    thumb = thumbs.get("maxres") or thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}

    genre = meta.get("genre_candidate", "Hindi/Punjabi Pop - Review")
    mood_tags = meta.get("mood_tags", "pop,melodic")
    valence = float(meta.get("valence", 7.0))
    arousal = float(meta.get("arousal", 6.0))

    return {
        "video_id": video_id,
        "title": title,
        "channel_title": channel_title,
        "priority_artist": priority_artist,
        "language": language,
        "language_confidence": language_confidence,
        "style": genre,
        "mood_tags": mood_tags,
        "valence": valence,
        "arousal": arousal,
        "mood_source": meta.get("mood_source", "search-category editorial estimate"),
        "review_status": "provisional",
        "published_at": published,
        "age_days": age_days,
        "view_count": views,
        "like_count": likes,
        "views_per_day": views_per_day,
        "duration_seconds": duration_seconds,
        "thumbnail": thumb.get("url", ""),
        "youtube_url": f"https://www.youtube.com/watch?v={video_id}",
        "discovery_query": meta.get("discovery_query", ""),
        "source": meta.get("source", "targeted_youtube_search"),
    }


def write_csv(path, rows, fields):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def merge_review_file(tracks):
    fields = [
        "video_id", "title", "channel_title", "priority_artist",
        "discovery_category", "published_at", "view_count", "views_per_day",
        "language", "style", "valence", "arousal", "approved",
        "youtube_url", "thumbnail", "language_confidence", "mood_source",
        "discovery_query", "duration_seconds",
    ]
    existing = {}
    if REVIEW_FILE.exists():
        with REVIEW_FILE.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row.get("video_id"):
                    existing[row["video_id"]] = row

    for track in tracks:
        old = existing.get(track["video_id"], {})
        row = dict(old)
        row.update({
            "video_id": track["video_id"],
            "title": track["title"],
            "channel_title": track["channel_title"],
            "priority_artist": track["priority_artist"],
            "discovery_category": track["source"],
            "published_at": track["published_at"],
            "view_count": track["view_count"],
            "views_per_day": track["views_per_day"],
            "youtube_url": track["youtube_url"],
            "thumbnail": track["thumbnail"],
            "duration_seconds": track["duration_seconds"],
            "language_confidence": track["language_confidence"],
            "mood_source": track["mood_source"],
            "discovery_query": track["discovery_query"],
        })
        # Do not overwrite a user's prior manual approval or labels.
        row.setdefault("language", track["language"])
        row.setdefault("style", track["style"])
        row.setdefault("valence", track["valence"])
        row.setdefault("arousal", track["arousal"])
        row.setdefault("approved", "pending")
        existing[track["video_id"]] = row

    write_csv(REVIEW_FILE, list(existing.values()), fields)


def merge_mood_file(tracks):
    fields = [
        "video_id", "song_id", "title", "channel_title", "priority_artist",
        "language", "style", "mood_tags", "valence", "arousal",
        "review_status", "mood_source", "language_confidence",
        "youtube_url", "thumbnail", "published_at", "view_count",
        "views_per_day", "duration_seconds",
    ]
    existing = {}
    if MOOD_FILE.exists():
        with MOOD_FILE.open(encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                key = row.get("video_id") or row.get("song_id")
                if key:
                    existing[key] = row

    for track in tracks:
        video_id = track["video_id"]
        if video_id in existing:
            # Refresh metadata, but preserve existing mood decisions.
            row = existing[video_id]
            for key in [
                "title", "channel_title", "priority_artist", "language",
                "style", "youtube_url", "thumbnail", "published_at",
                "view_count", "views_per_day", "duration_seconds",
                "language_confidence",
            ]:
                if track.get(key) not in (None, ""):
                    row[key] = track[key]
            continue

        existing[video_id] = {
            "video_id": video_id,
            "song_id": video_id,
            "title": track["title"],
            "channel_title": track["channel_title"],
            "priority_artist": track["priority_artist"],
            "language": track["language"],
            "style": track["style"],
            "mood_tags": track["mood_tags"],
            "valence": track["valence"],
            "arousal": track["arousal"],
            "review_status": "provisional",
            "mood_source": track["mood_source"],
            "language_confidence": track["language_confidence"],
            "youtube_url": track["youtube_url"],
            "thumbnail": track["thumbnail"],
            "published_at": track["published_at"],
            "view_count": track["view_count"],
            "views_per_day": track["views_per_day"],
            "duration_seconds": track["duration_seconds"],
        }

    write_csv(MOOD_FILE, list(existing.values()), fields)


def fetch_music(force_refresh=False):
    if not force_refresh:
        cached = read_cache()
        if cached:
            return cached

    print("DeeVibe: collecting Hindi/Punjabi music candidates...")
    source_map = get_priority_upload_ids()
    search_calls = 0

    for language, genre, query, tags, valence, arousal, lang_code in DISCOVERY_QUERIES:
        print(f"Searching: {query}")
        response = search_query(query, lang_code)
        search_calls += 1
        for item in response.get("items", []):
            video_id = item.get("id", {}).get("videoId")
            if not video_id:
                continue
            # Keep the strongest/first discovery profile for each candidate.
            if video_id not in source_map:
                source_map[video_id] = {
                    "priority_artist": "",
                    "language_candidate": language,
                    "genre_candidate": genre,
                    "mood_tags": tags,
                    "valence": valence,
                    "arousal": arousal,
                    "mood_source": "search-category editorial estimate",
                    "discovery_query": query,
                    "source": "targeted_youtube_search",
                }

    ids = list(source_map.keys())
    print(f"Found {len(ids)} distinct video IDs; loading details...")
    details = get_video_details(ids)

    tracks = []
    for video_id, meta in source_map.items():
        video = details.get(video_id)
        if not video:
            continue
        candidate = make_candidate(video, meta)
        if candidate:
            tracks.append(candidate)

    # Keep priority artists represented, then rank remaining candidates by
    # recent views velocity and release freshness. No records are fabricated.
    def collection_score(track):
        trend = math.log1p(max(track["views_per_day"], 0))
        age = max(track.get("age_days", LOOKBACK_DAYS), 0)
        freshness = math.exp(-age / 365)
        priority = 1.0 if track.get("priority_artist") else 0.0
        return 0.65 * trend + 0.25 * freshness + 0.10 * priority

    tracks.sort(key=collection_score, reverse=True)
    tracks = tracks[:TARGET_TRACKS]

    if not tracks:
        raise RuntimeError(
            "No Hindi/Punjabi music candidates passed the filters. "
            "Check the API key, quota and targeted search results."
        )

    # Persist actual video metadata to the candidate catalogue.
    candidate_fields = [
        "video_id", "title", "channel_title", "priority_artist",
        "language", "language_confidence", "style", "mood_tags",
        "valence", "arousal", "mood_source", "review_status",
        "published_at", "age_days", "view_count", "like_count",
        "views_per_day", "duration_seconds", "thumbnail", "youtube_url",
        "discovery_query", "source",
    ]
    write_csv(CANDIDATE_FILE, tracks, candidate_fields)
    merge_review_file(tracks)
    merge_mood_file(tracks)

    priority_tracks = [track for track in tracks if track.get("priority_artist")]
    hindi_tracks = [track for track in tracks if track["language"] == "Hindi"]
    punjabi_tracks = [track for track in tracks if track["language"] == "Punjabi"]

    result = {
        "cached_at": datetime.now(timezone.utc).isoformat(),
        "cache_hit": False,
        "target_tracks": TARGET_TRACKS,
        "total_candidates": len(tracks),
        "search_calls_used": search_calls,
        "priority_artist_tracks": priority_tracks,
        "india_popular_hindi_punjabi": tracks,
        "india_music_chart": tracks,
        "recent_hindi_punjabi_tracks": tracks,
        "hindi_tracks": hindi_tracks,
        "punjabi_tracks": punjabi_tracks,
        "tracks": tracks,
        "note": (
            "Language and mood fields are provisional discovery estimates. "
            "Review them before treating them as verified labels."
        ),
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_FILE.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print("\nDeeVibe music collection complete.")
    print(f"Target: {TARGET_TRACKS} | Actual candidates: {len(tracks)}")
    print(f"Priority-artist tracks: {len(priority_tracks)}")
    print(f"Hindi candidates: {len(hindi_tracks)}")
    print(f"Punjabi candidates: {len(punjabi_tracks)}")
    print(f"YouTube search calls used: {search_calls}/100 daily search calls")
    print(f"Saved: {CANDIDATE_FILE.relative_to(ROOT)}")
    print(f"Updated: {REVIEW_FILE.relative_to(ROOT)}")
    print(f"Updated: {MOOD_FILE.relative_to(ROOT)}")

    if len(tracks) < TARGET_TRACKS:
        print(
            "NOTE: YouTube returned fewer than 100 candidates after "
            "duplicate, language and video-quality filtering. No fake songs added."
        )

    return result


if __name__ == "__main__":
    try:
        fetch_music(force_refresh=True)
    except (RuntimeError, OSError, ValueError) as error:
        print(f"\nERROR: {error}")
        raise SystemExit(1)
