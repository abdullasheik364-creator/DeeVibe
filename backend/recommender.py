
"""DeeVibe: mood-aware Hindi/Punjabi recommendation engine."""

from datetime import datetime, timezone
from pathlib import Path
import re

import numpy as np
import pandas as pd
from sklearn.neighbors import NearestNeighbors


MOOD_PROFILES = {
    "low": (2.5, 3.0),
    "peaceful": (6.0, 2.5),
    "energetic": (7.5, 8.5),
    "motivated": (7.8, 7.5),
    "relaxed": (6.5, 3.5),
    "romantic": (7.5, 4.5),
    "happy": (8.0, 7.5),
    "focused": (5.5, 4.5),
    "sad": (2.5, 3.5),
    "hopeful": (7.0, 6.5),
}

ALLOWED_LANGUAGES = {
    "hindi", "punjabi", "hindi/hinglish"
}

PRIORITY_ARTISTS = {
    "karan aujla", "divine", "badshah", "anuv jain"
}

MOOD_SYNONYMS = {
    "low": {
        "sad", "heartbreak", "emotional", "mellow",
        "soulful", "reflective", "pain", "slow"
    },
    "peaceful": {
        "calm", "chill", "mellow", "acoustic",
        "soft", "soothing", "ambient", "serene"
    },
    "energetic": {
        "energy", "upbeat", "party", "dance",
        "hype", "intense", "banger"
    },
    "motivated": {
        "motivation", "confidence", "hustle",
        "inspirational", "uplifting", "rap", "hiphop"
    },
    "relaxed": {
        "chill", "calm", "laidback", "mellow",
        "soft", "peaceful", "acoustic"
    },
    "romantic": {
        "love", "melody", "melodic", "soulful",
        "indie", "tender"
    },
    "happy": {
        "upbeat", "party", "feelgood", "joyful",
        "positive", "dance", "celebration"
    },
    "focused": {
        "focus", "instrumental", "ambient",
        "steady", "calm", "minimal"
    },
    "sad": {
        "heartbreak", "emotional", "pain",
        "melancholic", "soulful", "lonely"
    },
    "hopeful": {
        "uplifting", "positive", "inspirational",
        "motivational", "hope", "dreamy"
    },
}

GENRE_HINTS = {
    "low": {"acoustic", "indie", "soul", "slow"},
    "peaceful": {"acoustic", "indie", "ambient", "soft"},
    "energetic": {"rap", "hiphop", "dance", "pop"},
    "motivated": {"rap", "hiphop", "pop"},
    "relaxed": {"acoustic", "indie", "soft", "pop"},
    "romantic": {"romantic", "indie", "pop", "bollywood"},
    "happy": {"pop", "dance", "bollywood", "party"},
    "focused": {"ambient", "acoustic", "indie"},
    "sad": {"soul", "indie", "acoustic"},
    "hopeful": {"pop", "indie", "bollywood"},
}


def normalise_language(value):
    value = re.sub(
        r"\s+",
        "",
        str(value or "").casefold()
    )
    return value if value in ALLOWED_LANGUAGES else ""


def get_tokens(value):
    return {
        token
        for token in re.split(
            r"[^a-z0-9]+",
            str(value or "").casefold()
        )
        if token
    }


class DeeVibeRecommender:

    def __init__(self):
        root = Path(__file__).resolve().parent.parent

        self.dataset_path = (
            root / "data" / "mood_labels.csv"
        )

        self.reload_catalogue()

    def reload_catalogue(self):

        if not self.dataset_path.exists():
            raise FileNotFoundError(
                f"Dataset not found: {self.dataset_path}"
            )

        df = pd.read_csv(
            self.dataset_path,
            encoding="utf-8-sig"
        )

        df.columns = df.columns.astype(str).str.strip()

        required = [
            "video_id",
            "title",
            "priority_artist",
            "channel_title",
            "language",
            "style",
            "mood_tags",
            "valence",
            "arousal",
            "youtube_url",
            "thumbnail",
        ]

        missing = [
            column for column in required
            if column not in df.columns
        ]

        if missing:
            raise ValueError(
                f"Missing dataset columns: {missing}"
            )

        text_columns = [
            "video_id",
            "title",
            "priority_artist",
            "channel_title",
            "language",
            "style",
            "mood_tags",
            "youtube_url",
            "thumbnail",
            "review_status",
            "published_at",
        ]

        for column in text_columns:
            if column not in df.columns:
                df[column] = ""

            df[column] = (
                df[column]
                .fillna("")
                .astype(str)
                .str.strip()
            )

        df["_language"] = df["language"].map(
            normalise_language
        )

        df = df[
            df["_language"].isin(ALLOWED_LANGUAGES)
        ].copy()

        # Explicit exclusions remain excluded.
        status = df["review_status"].str.casefold()

        df = df[
            ~status.isin(["exclude", "rejected"])
        ].copy()

        df["valence"] = pd.to_numeric(
            df["valence"],
            errors="coerce"
        )

        df["arousal"] = pd.to_numeric(
            df["arousal"],
            errors="coerce"
        )

        df = df.dropna(
            subset=[
                "video_id",
                "valence",
                "arousal"
            ]
        )

        df = df[
            df["valence"].between(1, 9)
            & df["arousal"].between(1, 9)
        ].copy()

        df = df[
            df["video_id"].ne("")
        ].drop_duplicates(
            "video_id",
            keep="last"
        )

        for column in [
            "view_count",
            "views_per_day"
        ]:
            if column not in df.columns:
                df[column] = 0

            df[column] = pd.to_numeric(
                df[column],
                errors="coerce"
            ).fillna(0).clip(lower=0)

        if df.empty:
            raise ValueError(
                "No eligible Hindi/Punjabi songs found."
            )

        df = df.reset_index(drop=True)

        self.songs = df

        # Normalise the mood coordinates to a common scale.
        self.features = (
            df[["valence", "arousal"]]
            .to_numpy(dtype=float) - 5.0
        ) / 4.0

        self.model = NearestNeighbors(
            metric="cosine",
            algorithm="brute"
        )

        self.model.fit(self.features)

        self.catalogue_size = len(df)

        return self.catalogue_size

    def fuse_moods(self, selected_moods):

        if not isinstance(selected_moods, dict) or not selected_moods:
            raise ValueError("Select at least one mood.")

        coordinates = []
        weights = []

        for name, intensity in selected_moods.items():

            mood = str(name).strip().casefold()

            if mood not in MOOD_PROFILES:
                raise ValueError(
                    f"Unknown mood: {mood}"
                )

            intensity = float(intensity)

            if (
                not np.isfinite(intensity)
                or not 1 <= intensity <= 100
            ):
                raise ValueError(
                    "Mood intensity must be between 1 and 100."
                )

            coordinates.append(
                MOOD_PROFILES[mood]
            )

            weights.append(intensity)

        fused = np.average(
            np.asarray(coordinates, dtype=float),
            axis=0,
            weights=np.asarray(weights, dtype=float)
        )

        return {
            "valence": float(fused[0]),
            "arousal": float(fused[1])
        }

    @staticmethod
    def age_days(value):

        try:
            published = datetime.fromisoformat(
                str(value).replace("Z", "+00:00")
            )

            if published.tzinfo is None:
                published = published.replace(
                    tzinfo=timezone.utc
                )

            return max(
                (datetime.now(timezone.utc) - published).days,
                0
            )

        except (ValueError, TypeError):
            return 730

    @staticmethod
    def mood_tag_score(song_tags, selected_moods):

        tags = get_tokens(song_tags)

        if not tags:
            return 15.0

        total = 0.0
        weight_total = 0.0

        for mood, intensity in selected_moods.items():

            synonyms = MOOD_SYNONYMS[mood]

            if mood in tags:
                affinity = 100.0
            else:
                overlap = len(
                    tags.intersection(synonyms)
                )

                affinity = min(
                    100.0,
                    overlap * 35.0
                )

            total += affinity * float(intensity)
            weight_total += float(intensity)

        return total / max(weight_total, 1.0)

    @staticmethod
    def genre_score(style, selected_moods):

        genre_tokens = get_tokens(style)

        if not genre_tokens:
            return 25.0

        values = []
        weights = []

        for mood, intensity in selected_moods.items():

            hints = GENRE_HINTS[mood]

            overlap = len(
                genre_tokens.intersection(hints)
            )

            values.append(
                min(100.0, overlap * 35.0)
            )

            weights.append(float(intensity))

        return float(
            np.average(values, weights=weights)
        )

    def recommend(self, selected_moods, top_n=10):

        if (
            isinstance(top_n, bool)
            or not isinstance(top_n, int)
            or not 1 <= top_n <= 20
        ):
            raise ValueError(
                "top_n must be between 1 and 20."
            )

        mood = self.fuse_moods(selected_moods)

        query = np.array([[
            (mood["valence"] - 5.0) / 4.0,
            (mood["arousal"] - 5.0) / 4.0
        ]])

        # KNN evaluates the complete eligible catalogue.
        distances, indices = self.model.kneighbors(
            query,
            n_neighbors=self.catalogue_size
        )

        views = np.log1p(
            self.songs["views_per_day"].to_numpy(dtype=float)
        )

        max_views = max(
            float(views.max()),
            1.0
        )

        ranked = []

        for cosine_distance, index in zip(
            distances[0],
            indices[0]
        ):

            song = self.songs.iloc[int(index)]
            vector = self.features[int(index)]

            euclidean = float(
                np.linalg.norm(vector - query[0])
            )

            mood_fit = max(
                0.0,
                100.0 * (
                    1.0 - euclidean / np.sqrt(8.0)
                )
            )

            cosine = max(
                -1.0,
                min(1.0, 1.0 - float(cosine_distance))
            )

            cosine_score = (
                cosine + 1.0
            ) * 50.0

            tag_fit = self.mood_tag_score(
                song["mood_tags"],
                selected_moods
            )

            genre_fit = self.genre_score(
                song["style"],
                selected_moods
            )

            trend_fit = min(
                100.0,
                100.0 * float(views[int(index)]) / max_views
            )

            freshness_fit = (
                100.0 * np.exp(
                    -self.age_days(song["published_at"]) / 540.0
                )
            )

            priority_artist = str(
                song["priority_artist"]
            ).strip()

            is_priority = (
                priority_artist.casefold()
                in PRIORITY_ARTISTS
            )

            # Mood fit and mood tags drive the ranking.
            # Popularity and priority artists have smaller weights.
            score = (
                0.42 * mood_fit
                + 0.32 * tag_fit
                + 0.10 * genre_fit
                + 0.07 * freshness_fit
                + 0.06 * trend_fit
                + 0.03 * (100.0 if is_priority else 0.0)
            )

            channel = str(
                song["channel_title"]
            ).strip()

            artist = (
                priority_artist
                or channel
                or "Unknown artist"
            )

            item = {
                "song_id": str(song["video_id"]),
                "video_id": str(song["video_id"]),
                "title": str(song["title"]),
                "artist": artist,
                "channel": channel,
                "language": str(song["language"]),
                "genre": str(song["style"]),
                "mood_tags": str(song["mood_tags"]),
                "valence": round(
                    float(song["valence"]), 2
                ),
                "arousal": round(
                    float(song["arousal"]), 2
                ),
                "match_score": round(
                    float(score), 2
                ),
                "mood_similarity": round(
                    float(mood_fit), 2
                ),
                "tag_similarity": round(
                    float(tag_fit), 2
                ),
                "cosine_similarity": round(
                    float(cosine_score), 2
                ),
                "similarity_type":
                    "mood_knn_tag_and_editorial_ranking",
                "thumbnail": str(song["thumbnail"]),
                "youtube_url": str(song["youtube_url"]),
                "view_count": int(song["view_count"]),
                "views_per_day": int(song["views_per_day"]),
                "priority_artist": priority_artist,
                "ranking_reason": (
                    "mood tags and mood fit"
                    if tag_fit >= 50
                    else "mood, freshness and popularity"
                )
            }

            ranked.append((score, item))

        ranked.sort(
            key=lambda pair: pair[0],
            reverse=True
        )

        # Maximum two songs per artist/channel when possible.
        chosen = []
        artist_counts = {}
        used_ids = set()

        for _, item in ranked:

            artist_key = (
                item["artist"] or "unknown"
            ).casefold()

            if artist_counts.get(artist_key, 0) >= 2:
                continue

            if item["video_id"] in used_ids:
                continue

            chosen.append(item)
            used_ids.add(item["video_id"])

            artist_counts[artist_key] = (
                artist_counts.get(artist_key, 0) + 1
            )

            if len(chosen) >= min(
                top_n,
                self.catalogue_size
            ):
                break

        # Fill remaining positions if there are few distinct artists.
        if len(chosen) < min(
            top_n,
            self.catalogue_size
        ):

            for _, item in ranked:

                if item["video_id"] in used_ids:
                    continue

                chosen.append(item)
                used_ids.add(item["video_id"])

                if len(chosen) >= min(
                    top_n,
                    self.catalogue_size
                ):
                    break

        return {
            "mood_profile": mood,
            "catalogue_size": self.catalogue_size,
            "ranking_note": (
                "Ranking blends mood-coordinate fit, mood-tag overlap, "
                "genre fit, freshness and popularity. It is not a "
                "probability; mood labels are provisional editorial metadata."
            ),
            "recommendations": chosen,
        }


if __name__ == "__main__":

    engine = DeeVibeRecommender()

    print(
        f"Eligible songs loaded: {engine.catalogue_size}"
    )

    test_moods = {
        "Low + Peaceful": {
            "low": 80, "peaceful": 90
        },
        "Energetic + Motivated": {
            "energetic": 80, "motivated": 90
        },
        "Relaxed + Romantic": {
            "relaxed": 80, "romantic": 90
        },
        "Happy + Focused": {
            "happy": 80, "focused": 90
        }
    }

    for label, moods in test_moods.items():

        result = engine.recommend(
            moods,
            top_n=10
        )

        print(f"\n{label}")
        print("Mood:", result["mood_profile"])

        for number, song in enumerate(
            result["recommendations"],
            1
        ):
            print(
                f"{number:02}. "
                f"{song['title']} — {song['artist']} "
                f"| {song['match_score']}"
            )
