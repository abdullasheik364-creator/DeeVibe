
"""
DeeVibe FastAPI Backend
Recommendations, search and uptime monitoring.
"""

import re
from typing import Any

import pandas as pd
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.recommender import DeeVibeRecommender
from backend.youtube_service import fetch_music


app = FastAPI(
    title="DeeVibe API",
    description="Mood-based Hindi and Punjabi music discovery.",
    version="1.1.0",
)


# CORS CONFIGURATION
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5500",
        "http://127.0.0.1:5500",
        "https://deevibe-uuzq.onrender.com",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "HEAD"],
    allow_headers=["*"],
)


# INITIALIZE RECOMMENDER
recommender = DeeVibeRecommender()


# REQUEST MODEL
class RecommendationRequest(BaseModel):
    moods: dict[str, float] = Field(
        ...,
        description="Mood names mapped to intensity values from 1 to 100."
    )
    top_n: int = Field(default=10, ge=1, le=20)


# HELPER FUNCTIONS
def safe_int(value: Any) -> int:
    try:
        if pd.isna(value):
            return 0
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0


def row_to_track(row: pd.Series) -> dict:
    priority_artist = str(
        row.get("priority_artist", "") or ""
    ).strip()

    channel = str(
        row.get("channel_title", "") or ""
    ).strip()

    video_id = str(
        row.get("video_id", "") or ""
    ).strip()

    return {
        "song_id": video_id,
        "video_id": video_id,
        "title": str(row.get("title", "") or ""),
        "artist": priority_artist or channel or "Unknown artist",
        "channel": channel,
        "language": str(row.get("language", "") or ""),
        "genre": str(row.get("style", "") or ""),
        "mood_tags": str(row.get("mood_tags", "") or ""),
        "match_score": None,
        "thumbnail": str(row.get("thumbnail", "") or ""),
        "youtube_url": str(
            row.get("youtube_url", "")
            or (
                f"https://www.youtube.com/watch?v={video_id}"
                if video_id else ""
            )
        ),
        "view_count": safe_int(row.get("view_count", 0)),
        "views_per_day": safe_int(row.get("views_per_day", 0)),
        "priority_artist": priority_artist,
    }


# HOME
@app.get("/")
def home():
    return {
        "message": "Welcome to DeeVibe API",
        "version": "1.1.0",
        "docs": "/docs",
    }


# HEALTH CHECK - GET
@app.get("/health")
def health():
    return {
        "status": "running",
        "catalogue_size": recommender.catalogue_size,
        "search": "available",
    }


# HEALTH CHECK - HEAD
# Used by UptimeRobot for monitoring.
@app.head("/health")
def health_head():
    return Response(status_code=200)


# MOOD RECOMMENDATIONS
@app.post("/recommend")
def get_recommendations(request: RecommendationRequest):
    try:
        return recommender.recommend(
            selected_moods=request.moods,
            top_n=request.top_n,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        ) from error


# MUSIC SEARCH
@app.get("/search")
def search_catalogue(
    q: str = Query(..., min_length=2, max_length=80),
    limit: int = Query(default=30, ge=1, le=50),
):
    """Search the eligible local music catalogue."""

    query = q.strip().casefold()

    songs = recommender.songs.copy()

    columns = [
        "title",
        "priority_artist",
        "channel_title",
        "language",
        "style",
        "mood_tags",
    ]

    for column in columns:
        songs[column] = songs[column].fillna("").astype(str)

    searchable = (
        songs[columns]
        .agg(" ".join, axis=1)
        .str.casefold()
    )

    matches = songs[
        searchable.str.contains(
            re.escape(query),
            regex=True,
            na=False
        )
    ].copy()

    if not matches.empty:

        matches["_artist_exact"] = (
            matches["priority_artist"]
            .str.casefold()
            .eq(query)
            .astype(int)
        )

        matches["_title_exact"] = (
            matches["title"]
            .str.casefold()
            .eq(query)
            .astype(int)
        )

        matches["_views"] = pd.to_numeric(
            matches["views_per_day"],
            errors="coerce"
        ).fillna(0)

        matches = matches.sort_values(
            ["_artist_exact", "_title_exact", "_views"],
            ascending=[False, False, False],
            kind="stable",
        )

    results = [
        row_to_track(row)
        for _, row in matches.head(limit).iterrows()
    ]

    return {
        "query": q.strip(),
        "total": int(len(matches)),
        "catalogue_size": recommender.catalogue_size,
        "results": results,
    }


# YOUTUBE MUSIC
@app.get("/music")
def get_music():
    """Return the cached YouTube discovery catalogue."""

    try:
        return fetch_music(force_refresh=False)
    except RuntimeError as error:
        raise HTTPException(
            status_code=502,
            detail=str(error)
        ) from error
