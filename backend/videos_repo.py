"""Listing video rows (migrations/005_videos.sql). The files are in video_storage."""

import secrets
from datetime import datetime, timedelta, timezone

import db


def add(listing_id: str, user_id: str, ext: str, mime: str, size: int, duration_s: int | None, proof: dict | None = None) -> dict:
    """`proof`: source, taken_at, distance_m, accuracy_m (capture.py). The file's own labels are added when it's checked."""
    video_id = secrets.token_urlsafe(9)
    key = f"listings/{listing_id}/{video_id}.{ext}"
    p = proof or {}
    with db.transaction() as c:
        c.execute(
            """INSERT INTO listing_videos (id, listing_id, user_id, object_key, mime, size, duration_s, status, created_at,
                                         source, taken_at, distance_m, accuracy_m)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?)""",
            (video_id, listing_id, user_id, key, mime, size, duration_s, db.now(), p.get("source", "upload"), p.get("taken_at"), p.get("distance_m"), p.get("accuracy_m")),
        )
    return get(video_id)


def get(video_id: str) -> dict | None:
    with db.transaction() as c:
        row = c.execute("SELECT * FROM listing_videos WHERE id = ?", (video_id,)).fetchone()
    return dict(row) if row else None


def set_check(video_id: str, label: str, detail: str | None, camera: bool) -> None:
    """Stores what the file says about AI or editing. A file that says it's AI-made loses the camera mark."""
    with db.transaction() as c:
        c.execute(
            "UPDATE listing_videos SET check_label = ?, check_detail = ?, source = ? WHERE id = ?",
            (label, detail, "camera" if camera else "upload", video_id),
        )


def mark_ready(video_id: str, size: int) -> dict | None:
    with db.transaction() as c:
        c.execute("UPDATE listing_videos SET status = 'ready', size = ?, ready_at = ? WHERE id = ?", (size, db.now(), video_id))
    return get(video_id)


def remove(video_id: str) -> None:
    with db.transaction() as c:
        c.execute("DELETE FROM listing_videos WHERE id = ?", (video_id,))


def for_listing(listing_id: str, ready_only: bool = True) -> list[dict]:
    where = "listing_id = ? AND status = 'ready'" if ready_only else "listing_id = ?"
    with db.transaction() as c:
        rows = c.execute(f"SELECT * FROM listing_videos WHERE {where} ORDER BY created_at", (listing_id,)).fetchall()
    return [dict(r) for r in rows]


def count_for_listing(listing_id: str) -> int:
    """Ready videos and uploads in progress, so two at once can't pass the limit"""
    with db.transaction() as c:
        return c.execute("SELECT COUNT(*) FROM listing_videos WHERE listing_id = ?", (listing_id,)).fetchone()[0]


def bytes_used(user_id: str | None = None) -> int:
    """Everything stored and promised, for one uploader or the whole site. An
    upload in progress counts at the size it said it would be."""
    with db.transaction() as c:
        if user_id is None:
            # The whole site shares one bucket: listing videos and team chat files
            return c.execute(
                "SELECT (SELECT COALESCE(SUM(size), 0) FROM listing_videos) + (SELECT COALESCE(SUM(size), 0) FROM ws_files)"
            ).fetchone()[0]
        return c.execute("SELECT COALESCE(SUM(size), 0) FROM listing_videos WHERE user_id = ?", (user_id,)).fetchone()[0]


def stale_pending(hours: int = 3) -> list[dict]:
    """Uploads that started but never finished"""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with db.transaction() as c:
        rows = c.execute("SELECT * FROM listing_videos WHERE status = 'pending' AND created_at < ?", (since,)).fetchall()
    return [dict(r) for r in rows]
