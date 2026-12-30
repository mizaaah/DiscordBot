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
db.execute(
    """CREATE TABLE IF NOT EXISTS guild_stats (
        guild_id INTEGER,
        hour INTEGER,
        messages INTEGER DEFAULT 0,
        voice INTEGER DEFAULT 0,
        member_count INTEGER DEFAULT 0,
        joins INTEGER DEFAULT 0,
        leaves INTEGER DEFAULT 0,
        PRIMARY KEY (guild_id, hour)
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


def add_guild(guild_id, messages=0, voice=0, member_count=None, joins=0, leaves=0):
    hour = int(time.time() // 3600)
    with db:
        db.execute(
            """INSERT INTO guild_stats
               (guild_id, hour, messages, voice, member_count, joins, leaves)
               VALUES (?, ?, ?, ?, COALESCE(?, 0), ?, ?) 
               ON CONFLICT(guild_id, hour) DO UPDATE SET
                   messages = messages + excluded.messages,
                   voice = voice + excluded.voice,
                   member_count = CASE WHEN excluded.member_count > 0
                                       THEN excluded.member_count
                                       ELSE guild_stats.member_count END,
                   joins = joins + excluded.joins,
                   leaves = leaves + excluded.leaves""",
            (guild_id, hour, messages, voice, member_count, joins, leaves),
        )


def guild_series(guild_id, days=30):
    since = int(time.time() // 3600) - days * 24 if days else 0
    return db.execute(
        """SELECT hour, SUM(messages), SUM(voice), MAX(member_count),
                  SUM(joins), SUM(leaves)
           FROM guild_stats
           WHERE guild_id = ? AND hour >= ?
           GROUP BY hour
           ORDER BY hour""",
        (guild_id, since),
    ).fetchall()
