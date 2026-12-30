"""Compteurs de messages et de vocal, par heure, dans data/stats.db."""
import os
import sqlite3
import time


os.makedirs("data", exist_ok=True)
db = sqlite3.connect("data/stats.db")
db.execute(
    """CREATE TABLE IF NOT EXISTS stats (
        guild_id INTEGER,
        user_id INTEGER,
        hour INTEGER,
        messages INTEGER DEFAULT 0,
        voice INTEGER DEFAULT 0,
        PRIMARY KEY (guild_id, user_id, hour)
    )"""
)

SCORES = {"messages": "SUM(messages)", "vocal": "SUM(voice)"}


def add(guild_id, user_ids, messages=0, voice=0):
    hour = int(time.time() // 3600)
    with db:
        db.executemany(
            """INSERT INTO stats VALUES (?, ?, ?, ?, ?)
               ON CONFLICT DO UPDATE SET
                   messages = messages + excluded.messages,
                   voice = voice + excluded.voice""",
            [
                (guild_id, user_id, hour, messages, voice)
                for user_id in user_ids
            ],
        )


def top(guild_id, kind, days=None):
    since = int(time.time() // 3600) - days * 24 if days else 0
    return db.execute(
        f"""SELECT user_id, {SCORES[kind]} AS score
            FROM stats
            WHERE guild_id = ? AND hour > ?
            GROUP BY user_id
            HAVING score > 0
            ORDER BY score DESC""",
        (guild_id, since),
    ).fetchall()
