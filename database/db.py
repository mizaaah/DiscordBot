import aiosqlite
import json
import logging
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone

DB_PATH = os.getenv("DB_PATH", "bot.db")

ALLOWED_SETTINGS = {
    "log_channel_id", "welcome_channel_id", "goodbye_channel_id",
    "autorole_id", "autorole_bots_id", "welcome_message", "goodbye_message",
    "welcome_title", "goodbye_title",
    "report_channel_id", "ghostping_enabled", "language",
    "welcome_image", "goodbye_image", "welcome_color", "goodbye_color", "welcome_style",
    "log_category_id", "log_messages_id", "log_mod_id", "log_server_id", "log_voice_id", "log_members_id",
    "levelup_channel_id", "tagrole_id", "tagrole_text"
}

ALLOWED_BOOST_SETTINGS = {"reward_role_id", "channel_id", "message"}

ALLOWED_AUTOMOD_SETTINGS = {
    "enabled", "spam_enabled", "spam_threshold", "spam_window", "spam_action",
    "invite_enabled", "invite_action", "caps_enabled", "caps_threshold",
    "caps_min_length", "caps_action", "mention_enabled", "mention_threshold",
    "mention_action", "flood_enabled", "flood_threshold", "flood_action", "bypass_roles",
    "link_enabled", "link_action", "link_whitelist"
}

ALLOWED_TICKET_SETTINGS = {
    "category_id", "staff_role_id", "log_channel_id",
    "panel_message_id", "panel_channel_id",
    "embed_color", "welcome_message", "categories",
    "channel_name_format", "open_button_label", "open_button_emoji",
    "close_button_label", "close_button_emoji",
    "panel_title", "panel_desc", "questions",
    "panel_banner", "welcome_banner", "ticket_guide"
}

ALLOWED_ANTIRAID_SETTINGS = {
    "enabled", "join_threshold", "join_window",
    "min_account_age", "action", "alert_channel_id", "lockdown_active"
}

ALLOWED_TEMPVOICE_SETTINGS = {
    "trigger_channel_id", "control_channel_id", "category_id", "default_limit", "name_format"
}

ALLOWED_ANTINUKE_SETTINGS = {
    "enabled", "ban_threshold", "kick_threshold", "channel_delete_threshold",
    "role_delete_threshold", "action", "alert_channel_id", "bypass_roles"
}


class Database:
    def __init__(self):
        self.db: aiosqlite.Connection = None
        self._guild_settings_cache = {}
        self._automod_cache = {}
        self._ticket_cache = {}
        self._antiraid_cache = {}
        self._antinuke_cache = {}

    # ── Internal helpers ──────────────────────────────────────────────────────

    async def _row(self, sql: str, *args) -> dict | None:
        async with self.db.execute(sql, args) as cur:
            row = await cur.fetchone()
            return dict(row) if row else None

    async def _rows(self, sql: str, *args) -> list:
        async with self.db.execute(sql, args) as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def _val(self, sql: str, *args):
        async with self.db.execute(sql, args) as cur:
            row = await cur.fetchone()
            return row[0] if row else None

    async def _exec(self, sql: str, *args) -> aiosqlite.Cursor:
        cur = await self.db.execute(sql, args)
        await self.db.commit()
        return cur

    # ── Connect / init ────────────────────────────────────────────────────────

    async def connect(self):
        db_dir = os.path.dirname(DB_PATH)
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)

        try:
            await self._open_connection()
        except (sqlite3.DatabaseError, aiosqlite.DatabaseError) as e:
            err_str = str(e).lower()
            if "malformed" in err_str or "corrupt" in err_str or "file is not a database" in err_str:
                logging.error(f"❌ La base de données '{DB_PATH}' est corrompue ({e}). Auto-récupération en cours...")
                await self._handle_corrupted_db()
                await self._open_connection()
            else:
                raise

    async def _open_connection(self):
        if self.db:
            try:
                await self.db.close()
            except Exception:
                pass
            self.db = None

        self.db = await aiosqlite.connect(DB_PATH)
        self.db.row_factory = aiosqlite.Row
        await self.db.execute("PRAGMA journal_mode=WAL")
        await self.db.execute("PRAGMA synchronous=NORMAL")
        await self.db.execute("PRAGMA foreign_keys=ON")
        await self._init_tables()

    async def _handle_corrupted_db(self):
        if self.db:
            try:
                await self.db.close()
            except Exception:
                pass
            self.db = None

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_base = f"{DB_PATH}.corrupted_{timestamp}"

        # Sauvegarder les fichiers corrompus existants
        if os.path.exists(DB_PATH):
            try:
                shutil.copy2(DB_PATH, backup_base)
            except Exception as e:
                logging.warning(f"Impossible de sauvegarder {DB_PATH}: {e}")

        for ext in ["-wal", "-shm"]:
            f = f"{DB_PATH}{ext}"
            if os.path.exists(f):
                try:
                    shutil.move(f, f"{backup_base}{ext}")
                except Exception as e:
                    logging.warning(f"Impossible de déplacer {f}: {e}")

        # Tenter une récupération avec sqlite3 CLI (.recover) si disponible
        salvaged = False
        try:
            proc = subprocess.run(
                ["sqlite3", backup_base, ".recover"],
                capture_output=True,
                text=True,
                timeout=15
            )
            if proc.returncode == 0 and proc.stdout.strip():
                if os.path.exists(DB_PATH):
                    os.remove(DB_PATH)
                con = sqlite3.connect(DB_PATH)
                con.executescript(proc.stdout)
                con.close()
                salvaged = True
                logging.info("✅ Données de la base récupérées avec succès via l'outil SQLite .recover !")
        except Exception:
            pass

        # Si pas récupérable, supprimer le fichier corrompu pour permettre l'initialisation propre
        if not salvaged and os.path.exists(DB_PATH):
            try:
                os.remove(DB_PATH)
                logging.info(f"ℹ️ Ancienne base corrompue archivée sous '{backup_base}'. Une nouvelle base propre sera initialisée.")
            except Exception as e:
                logging.error(f"Erreur lors de la suppression de la base corrompue: {e}")

    async def _init_tables(self):
        stmts = [
            """CREATE TABLE IF NOT EXISTS guild_settings (
                guild_id            INTEGER PRIMARY KEY,
                log_channel_id      INTEGER,
                welcome_channel_id  INTEGER,
                goodbye_channel_id  INTEGER,
                autorole_id         INTEGER,
                autorole_bots_id    INTEGER,
                welcome_title       TEXT,
                welcome_message     TEXT DEFAULT 'Bienvenue {mention} sur **{server}** !',
                goodbye_title       TEXT,
                goodbye_message     TEXT DEFAULT 'Au revoir **{name}**, bonne continuation !',
                report_channel_id   INTEGER,
                ghostping_enabled   INTEGER DEFAULT 0,
                language            TEXT DEFAULT 'fr',
                welcome_image       TEXT,
                welcome_color       TEXT,
                goodbye_color       TEXT,
                goodbye_image       TEXT,
                log_category_id     INTEGER,
                log_messages_id     INTEGER,
                log_mod_id          INTEGER,
                log_server_id       INTEGER,
                log_voice_id        INTEGER,
                log_members_id      INTEGER,
                levelup_channel_id  INTEGER,
                tagrole_id          INTEGER,
                tagrole_text        TEXT
            )""",
            """CREATE TABLE IF NOT EXISTS warnings (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                user_id         INTEGER NOT NULL,
                moderator_id    INTEGER NOT NULL,
                reason          TEXT NOT NULL DEFAULT 'Aucune raison fournie',
                created_at      TEXT DEFAULT (datetime('now'))
            )""",
            """CREATE TABLE IF NOT EXISTS xp (
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                xp          INTEGER NOT NULL DEFAULT 0,
                level       INTEGER NOT NULL DEFAULT 0,
                messages    INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (guild_id, user_id)
            )""",
            """CREATE TABLE IF NOT EXISTS temp_bans (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                user_id         INTEGER NOT NULL,
                moderator_id    INTEGER NOT NULL,
                reason          TEXT NOT NULL DEFAULT 'Aucune raison fournie',
                unban_at        TEXT NOT NULL,
                created_at      TEXT DEFAULT (datetime('now'))
            )""",
            """CREATE TABLE IF NOT EXISTS automod_config (
                guild_id            INTEGER PRIMARY KEY,
                enabled             INTEGER DEFAULT 1,
                spam_enabled        INTEGER DEFAULT 1,
                spam_threshold      INTEGER DEFAULT 5,
                spam_window         INTEGER DEFAULT 5,
                spam_action         TEXT DEFAULT 'mute',
                invite_enabled      INTEGER DEFAULT 0,
                invite_action       TEXT DEFAULT 'warn',
                caps_enabled        INTEGER DEFAULT 0,
                caps_threshold      INTEGER DEFAULT 70,
                caps_min_length     INTEGER DEFAULT 10,
                caps_action         TEXT DEFAULT 'warn',
                mention_enabled     INTEGER DEFAULT 0,
                mention_threshold   INTEGER DEFAULT 5,
                mention_action      TEXT DEFAULT 'mute',
                flood_enabled       INTEGER DEFAULT 1,
                flood_threshold     INTEGER DEFAULT 3,
                flood_action        TEXT DEFAULT 'warn',
                bypass_roles        TEXT DEFAULT '[]',
                link_enabled        INTEGER DEFAULT 0,
                link_action         TEXT DEFAULT 'warn',
                link_whitelist      TEXT DEFAULT '[]'
            )""",
            """CREATE TABLE IF NOT EXISTS antiraid_config (
                guild_id            INTEGER PRIMARY KEY,
                enabled             INTEGER DEFAULT 0,
                join_threshold      INTEGER DEFAULT 10,
                join_window         INTEGER DEFAULT 30,
                min_account_age     INTEGER DEFAULT 0,
                action              TEXT DEFAULT 'kick',
                alert_channel_id    INTEGER,
                lockdown_active     INTEGER DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS antinuke_config (
                guild_id                 INTEGER PRIMARY KEY,
                enabled                  INTEGER DEFAULT 0,
                ban_threshold            INTEGER DEFAULT 3,
                kick_threshold           INTEGER DEFAULT 3,
                channel_delete_threshold INTEGER DEFAULT 2,
                role_delete_threshold    INTEGER DEFAULT 2,
                action                   TEXT DEFAULT 'quarantine',
                alert_channel_id         INTEGER,
                bypass_roles             TEXT DEFAULT '[]'
            )""",
            """CREATE TABLE IF NOT EXISTS backups (
                id          TEXT PRIMARY KEY,
                guild_id    INTEGER NOT NULL,
                created_at  TEXT DEFAULT (datetime('now')),
                data        TEXT NOT NULL
            )""",
            """CREATE TABLE IF NOT EXISTS ticket_config (
                guild_id            INTEGER PRIMARY KEY,
                category_id         INTEGER,
                staff_role_id       INTEGER,
                log_channel_id      INTEGER,
                ticket_counter      INTEGER DEFAULT 0,
                panel_message_id    INTEGER,
                panel_channel_id    INTEGER,
                embed_color         INTEGER DEFAULT 5793266,
                welcome_message     TEXT,
                categories          TEXT DEFAULT '[]',
                channel_name_format TEXT DEFAULT '{category}-{number}',
                open_button_label   TEXT DEFAULT 'Ouvrir un ticket',
                open_button_emoji   TEXT DEFAULT '📩',
                close_button_label  TEXT DEFAULT 'Fermer le ticket',
                close_button_emoji  TEXT DEFAULT '🔒',
                panel_title         TEXT,
                panel_desc          TEXT,
                panel_banner        TEXT,
                welcome_banner      TEXT,
                ticket_guide        TEXT,
                questions           TEXT DEFAULT '{}'
            )""",
            """CREATE TABLE IF NOT EXISTS tickets (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                channel_id      INTEGER NOT NULL UNIQUE,
                user_id         INTEGER NOT NULL,
                ticket_number   INTEGER NOT NULL,
                category        TEXT,
                claimed_by      INTEGER,
                status          TEXT DEFAULT 'open',
                created_at      TEXT DEFAULT (datetime('now')),
                closed_at       TEXT,
                closed_by       INTEGER,
                form_responses  TEXT
            )""",
            """CREATE TABLE IF NOT EXISTS stats_channels (
                guild_id            INTEGER PRIMARY KEY,
                category_id         INTEGER,
                members_channel_id  INTEGER,
                online_channel_id   INTEGER,
                bots_channel_id     INTEGER
            )""",
            """CREATE TABLE IF NOT EXISTS whitelist (
                guild_id INTEGER,
                user_id INTEGER,
                PRIMARY KEY (guild_id, user_id)
            )""",
            """CREATE TABLE IF NOT EXISTS blacklist (
                guild_id INTEGER,
                user_id INTEGER,
                PRIMARY KEY (guild_id, user_id)
            )""",
            """CREATE TABLE IF NOT EXISTS rr_panels (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                message_id  INTEGER NOT NULL UNIQUE,
                title       TEXT NOT NULL,
                description TEXT,
                exclusive   INTEGER DEFAULT 0,
                banner_url  TEXT
            )""",
            """CREATE TABLE IF NOT EXISTS rr_buttons (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                panel_id    INTEGER REFERENCES rr_panels(id) ON DELETE CASCADE,
                role_id     INTEGER NOT NULL,
                label       TEXT NOT NULL,
                emoji       TEXT,
                style       TEXT DEFAULT 'secondary'
            )""",
            """CREATE TABLE IF NOT EXISTS embed_custom_buttons (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                message_id  INTEGER NOT NULL,
                label       TEXT NOT NULL,
                style       TEXT DEFAULT 'secondary',
                emoji       TEXT,
                action_type TEXT NOT NULL,
                action_data TEXT NOT NULL,
                ephemeral   INTEGER DEFAULT 1,
                position    INTEGER DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS autosanctions (
                guild_id    INTEGER NOT NULL,
                warn_count  INTEGER NOT NULL,
                action      TEXT NOT NULL,
                duration    INTEGER,
                PRIMARY KEY (guild_id, warn_count)
            )""",
            """CREATE TABLE IF NOT EXISTS reports (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                message_id      INTEGER,
                reporter_id     INTEGER NOT NULL,
                reported_id     INTEGER NOT NULL,
                reason          TEXT NOT NULL,
                resolved        INTEGER DEFAULT 0,
                created_at      TEXT DEFAULT (datetime('now'))
            )""",
            """CREATE TABLE IF NOT EXISTS xp_roles (
                guild_id    INTEGER NOT NULL,
                level       INTEGER NOT NULL,
                role_id     INTEGER NOT NULL,
                PRIMARY KEY (guild_id, level)
            )""",
            """CREATE TABLE IF NOT EXISTS tempvoice_config (
                guild_id            INTEGER PRIMARY KEY,
                trigger_channel_id  INTEGER,
                control_channel_id  INTEGER,
                category_id         INTEGER,
                default_limit       INTEGER DEFAULT 0,
                name_format         TEXT DEFAULT '✨ | Salon de {user}'
            )""",
            """CREATE TABLE IF NOT EXISTS tempvoice_channels (
                channel_id      INTEGER PRIMARY KEY,
                guild_id        INTEGER NOT NULL,
                owner_id        INTEGER NOT NULL,
                control_msg_id  INTEGER,
                locked          INTEGER DEFAULT 0,
                hidden          INTEGER DEFAULT 0,
                allowed_users   TEXT DEFAULT '[]'
            )""",
            """CREATE TABLE IF NOT EXISTS boost_config (
                guild_id        INTEGER PRIMARY KEY,
                reward_role_id  INTEGER,
                channel_id      INTEGER,
                message         TEXT DEFAULT '🚀 {mention} vient de booster **{server}** ! Merci ! 🎉'
            )""",
            """CREATE TABLE IF NOT EXISTS cmd_permissions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                command     TEXT NOT NULL,
                type        TEXT NOT NULL,
                target_id   INTEGER NOT NULL,
                UNIQUE(guild_id, command, type, target_id)
            )""",
            """CREATE TABLE IF NOT EXISTS sanctions (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                user_id         INTEGER NOT NULL,
                moderator_id    INTEGER NOT NULL,
                type            TEXT NOT NULL,
                reason          TEXT,
                duration        TEXT,
                case_id         INTEGER,
                created_at      TEXT DEFAULT (datetime('now'))
            )""",
            """CREATE TABLE IF NOT EXISTS case_counters (
                guild_id    INTEGER PRIMARY KEY,
                counter     INTEGER NOT NULL DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS nickname_locks (
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                locked_nick TEXT,
                PRIMARY KEY (guild_id, user_id)
            )""",
            """CREATE TABLE IF NOT EXISTS giveaways (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id        INTEGER NOT NULL,
                channel_id      INTEGER NOT NULL,
                message_id      INTEGER UNIQUE,
                prize           TEXT NOT NULL,
                winners_count   INTEGER DEFAULT 1,
                host_id         INTEGER NOT NULL,
                ends_at         TEXT NOT NULL,
                ended           INTEGER DEFAULT 0,
                winner_ids      TEXT DEFAULT '[]',
                created_at      TEXT DEFAULT (datetime('now'))
            )""",
            """CREATE TABLE IF NOT EXISTS starboard_config (
                guild_id    INTEGER PRIMARY KEY,
                channel_id  INTEGER,
                threshold   INTEGER DEFAULT 3,
                enabled     INTEGER DEFAULT 1
            )""",
            """CREATE TABLE IF NOT EXISTS starboard_posts (
                original_msg_id INTEGER PRIMARY KEY,
                guild_id        INTEGER NOT NULL,
                star_msg_id     INTEGER,
                star_count      INTEGER DEFAULT 0
            )""",
            """CREATE TABLE IF NOT EXISTS afk (
                guild_id    INTEGER NOT NULL,
                user_id     INTEGER NOT NULL,
                reason      TEXT DEFAULT 'AFK',
                since       TEXT DEFAULT (datetime('now')),
                PRIMARY KEY (guild_id, user_id)
            )""",
            """CREATE TABLE IF NOT EXISTS notification_config (
                guild_id    INTEGER PRIMARY KEY,
                channel_id  INTEGER
            )""",
            """CREATE TABLE IF NOT EXISTS notification_feeds (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                platform    TEXT NOT NULL,
                username    TEXT NOT NULL,
                message     TEXT,
                ping_role_id INTEGER,
                embed_color TEXT,
                created_at  TEXT DEFAULT (datetime('now')),
                UNIQUE(guild_id, platform, username)
            )""",
            """CREATE TABLE IF NOT EXISTS autoreact_channels (
                guild_id    INTEGER NOT NULL,
                channel_id  INTEGER NOT NULL,
                emojis      TEXT NOT NULL DEFAULT '["❤️"]',
                photos_only INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (guild_id, channel_id)
            )""",
        ]
        for stmt in stmts:
            await self.db.execute(stmt)

        # Migrations pour ajouter les colonnes manquantes (ignorées si elles existent déjà)
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN report_channel_id INTEGER")
        except aiosqlite.OperationalError: pass
        
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN ghostping_enabled INTEGER DEFAULT 0")
        except aiosqlite.OperationalError: pass
        
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN language TEXT DEFAULT 'fr'")
        except aiosqlite.OperationalError: pass
        
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN welcome_image TEXT")
        except aiosqlite.OperationalError: pass
        
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN goodbye_image TEXT")
        except aiosqlite.OperationalError: pass
        
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN welcome_color TEXT")
        except aiosqlite.OperationalError: pass
        
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN goodbye_color TEXT")
        except aiosqlite.OperationalError: pass

        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN welcome_style TEXT DEFAULT 'embed'")
        except aiosqlite.OperationalError: pass
        
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN log_category_id INTEGER")
        except aiosqlite.OperationalError: pass
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN log_messages_id INTEGER")
        except aiosqlite.OperationalError: pass
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN log_mod_id INTEGER")
        except aiosqlite.OperationalError: pass
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN log_server_id INTEGER")
        except aiosqlite.OperationalError: pass
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN log_voice_id INTEGER")
        except aiosqlite.OperationalError: pass
        try: await self.db.execute("ALTER TABLE guild_settings ADD COLUMN levelup_channel_id INTEGER")
        except aiosqlite.OperationalError: pass

        await self.db.commit()
        # Migrations pour installations existantes
        for migration in [
            "ALTER TABLE guild_settings ADD COLUMN report_channel_id INTEGER",
            "ALTER TABLE guild_settings ADD COLUMN ghostping_enabled INTEGER DEFAULT 1",
            "ALTER TABLE guild_settings ADD COLUMN language TEXT DEFAULT 'fr'",
            "ALTER TABLE automod_config ADD COLUMN link_enabled INTEGER DEFAULT 0",
            "ALTER TABLE automod_config ADD COLUMN link_action TEXT DEFAULT 'warn'",
            "ALTER TABLE automod_config ADD COLUMN link_whitelist TEXT DEFAULT '[]'",
            "ALTER TABLE ticket_config ADD COLUMN channel_name_format TEXT DEFAULT '{category}-{number}'",
            "ALTER TABLE ticket_config ADD COLUMN open_button_label TEXT DEFAULT 'Ouvrir un ticket'",
            "ALTER TABLE ticket_config ADD COLUMN open_button_emoji TEXT DEFAULT '📩'",
            "ALTER TABLE ticket_config ADD COLUMN close_button_label TEXT DEFAULT 'Fermer le ticket'",
            "ALTER TABLE ticket_config ADD COLUMN close_button_emoji TEXT DEFAULT '🔒'",
            "ALTER TABLE sanctions ADD COLUMN case_id INTEGER",
            "ALTER TABLE rr_panels ADD COLUMN exclusive INTEGER DEFAULT 0",
            "ALTER TABLE rr_panels ADD COLUMN banner_url TEXT",
            "ALTER TABLE notification_feeds ADD COLUMN ping_role_id INTEGER",
            "ALTER TABLE notification_feeds ADD COLUMN embed_color TEXT",
            "ALTER TABLE ticket_config ADD COLUMN questions TEXT DEFAULT '{}'",
            "ALTER TABLE tickets ADD COLUMN form_responses TEXT",
            "ALTER TABLE guild_settings ADD COLUMN welcome_title TEXT",
            "ALTER TABLE guild_settings ADD COLUMN goodbye_title TEXT",
            "ALTER TABLE guild_settings ADD COLUMN autorole_bots_id INTEGER",
            "ALTER TABLE guild_settings ADD COLUMN tagrole_id INTEGER",
            "ALTER TABLE guild_settings ADD COLUMN tagrole_text TEXT",
            "ALTER TABLE guild_settings ADD COLUMN log_members_id INTEGER",
            "ALTER TABLE guild_settings ADD COLUMN welcome_style TEXT DEFAULT 'embed'",
            "ALTER TABLE ticket_config ADD COLUMN panel_banner TEXT",
            "ALTER TABLE ticket_config ADD COLUMN welcome_banner TEXT",
            "ALTER TABLE ticket_config ADD COLUMN ticket_guide TEXT",
        ]:
            try:
                await self.db.execute(migration)
                await self.db.commit()
            except Exception:
                pass

    async def close(self):
        if self.db:
            try:
                await self.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except Exception:
                pass
            try:
                await self.db.close()
            except Exception:
                pass
            self.db = None

    # ── Guild settings ────────────────────────────────────────────────────────

    async def get_guild_settings(self, guild_id: int) -> dict:
        if guild_id in self._guild_settings_cache:
            return self._guild_settings_cache[guild_id]
        row = await self._row("SELECT * FROM guild_settings WHERE guild_id = ?", guild_id)
        if not row:
            await self._exec("INSERT OR IGNORE INTO guild_settings (guild_id) VALUES (?)", guild_id)
            row = await self._row("SELECT * FROM guild_settings WHERE guild_id = ?", guild_id)
        self._guild_settings_cache[guild_id] = row
        return row

    async def update_guild_setting(self, guild_id: int, setting: str, value):
        if setting not in ALLOWED_SETTINGS:
            raise ValueError(f"Paramètre '{setting}' non autorisé.")
        if guild_id in self._guild_settings_cache:
            self._guild_settings_cache[guild_id][setting] = value
        await self._exec(
            f"INSERT INTO guild_settings (guild_id, {setting}) VALUES (?, ?)"
            f" ON CONFLICT(guild_id) DO UPDATE SET {setting} = excluded.{setting}",
            guild_id, value
        )

    # ── Warnings ──────────────────────────────────────────────────────────────

    async def add_warning(self, guild_id: int, user_id: int, moderator_id: int, reason: str) -> int:
        cur = await self._exec(
            "INSERT INTO warnings (guild_id, user_id, moderator_id, reason) VALUES (?, ?, ?, ?)",
            guild_id, user_id, moderator_id, reason
        )
        return cur.lastrowid

    async def get_warnings(self, guild_id: int, user_id: int) -> list:
        return await self._rows(
            "SELECT * FROM warnings WHERE guild_id = ? AND user_id = ? ORDER BY created_at DESC",
            guild_id, user_id
        )

    async def get_all_warnings(self, guild_id: int, limit: int = 25) -> list:
        return await self._rows(
            "SELECT * FROM warnings WHERE guild_id = ? ORDER BY created_at DESC LIMIT ?",
            guild_id, limit
        )

    async def get_warning_count(self, guild_id: int, user_id: int) -> int:
        return await self._val(
            "SELECT COUNT(*) FROM warnings WHERE guild_id = ? AND user_id = ?",
            guild_id, user_id
        ) or 0

    async def remove_warning(self, warning_id: int, guild_id: int) -> bool:
        cur = await self._exec(
            "DELETE FROM warnings WHERE id = ? AND guild_id = ?",
            warning_id, guild_id
        )
        return cur.rowcount > 0

    async def clear_warnings(self, guild_id: int, user_id: int) -> int:
        cur = await self._exec(
            "DELETE FROM warnings WHERE guild_id = ? AND user_id = ?",
            guild_id, user_id
        )
        return cur.rowcount

    # ── XP ───────────────────────────────────────────────────────────────────

    async def get_xp(self, guild_id: int, user_id: int) -> dict:
        row = await self._row("SELECT * FROM xp WHERE guild_id = ? AND user_id = ?", guild_id, user_id)
        return row or {"guild_id": guild_id, "user_id": user_id, "xp": 0, "level": 0, "messages": 0}

    async def add_xp(self, guild_id: int, user_id: int, amount: int) -> dict:
        await self._exec(
            """INSERT INTO xp (guild_id, user_id, xp, messages) VALUES (?, ?, ?, 1)
               ON CONFLICT(guild_id, user_id)
               DO UPDATE SET xp = xp.xp + excluded.xp, messages = xp.messages + 1""",
            guild_id, user_id, amount
        )
        return await self.get_xp(guild_id, user_id)

    async def set_xp(self, guild_id: int, user_id: int, amount: int, level: int):
        await self._exec(
            """INSERT INTO xp (guild_id, user_id, xp, level) VALUES (?, ?, ?, ?)
               ON CONFLICT(guild_id, user_id) DO UPDATE SET xp = excluded.xp, level = excluded.level""",
            guild_id, user_id, amount, level
        )

    async def reset_xp(self, guild_id: int, user_id: int):
        await self._exec("DELETE FROM xp WHERE guild_id = ? AND user_id = ?", guild_id, user_id)

    async def get_leaderboard(self, guild_id: int, limit: int = 10) -> list:
        return await self._rows(
            "SELECT * FROM xp WHERE guild_id = ? ORDER BY xp DESC LIMIT ?", guild_id, limit
        )

    async def get_all_xp(self) -> list:
        return await self._rows("SELECT * FROM xp")

    async def get_rank(self, guild_id: int, user_id: int) -> int:
        user_xp = await self._val("SELECT xp FROM xp WHERE guild_id = ? AND user_id = ?", guild_id, user_id) or 0
        rank    = await self._val("SELECT COUNT(*) FROM xp WHERE guild_id = ? AND xp > ?", guild_id, user_xp) or 0
        return rank + 1

    # ── Temp bans ─────────────────────────────────────────────────────────────

    async def add_temp_ban(self, guild_id: int, user_id: int, moderator_id: int, reason: str, unban_at):
        unban_str = unban_at.isoformat() if hasattr(unban_at, "isoformat") else str(unban_at)
        await self._exec(
            "INSERT OR IGNORE INTO temp_bans (guild_id, user_id, moderator_id, reason, unban_at)"
            " VALUES (?, ?, ?, ?, ?)",
            guild_id, user_id, moderator_id, reason, unban_str
        )

    async def get_expired_bans(self) -> list:
        return await self._rows("SELECT * FROM temp_bans WHERE unban_at <= datetime('now')")

    async def remove_temp_ban(self, guild_id: int, user_id: int):
        await self._exec("DELETE FROM temp_bans WHERE guild_id = ? AND user_id = ?", guild_id, user_id)

    # ── AutoMod ───────────────────────────────────────────────────────────────

    async def get_automod_config(self, guild_id: int) -> dict:
        if guild_id in self._automod_cache:
            return self._automod_cache[guild_id]
        row = await self._row("SELECT * FROM automod_config WHERE guild_id = ?", guild_id)
        if not row:
            await self._exec("INSERT OR IGNORE INTO automod_config (guild_id) VALUES (?)", guild_id)
            row = await self._row("SELECT * FROM automod_config WHERE guild_id = ?", guild_id)
        row["bypass_roles"]   = json.loads(row.get("bypass_roles") or "[]")
        row["link_whitelist"] = json.loads(row.get("link_whitelist") or "[]")
        self._automod_cache[guild_id] = row
        return row

    async def update_automod_setting(self, guild_id: int, setting: str, value):
        if setting not in ALLOWED_AUTOMOD_SETTINGS:
            raise ValueError(f"Paramètre '{setting}' non autorisé.")
        if guild_id in self._automod_cache:
            self._automod_cache[guild_id][setting] = value
        if isinstance(value, list):
            value = json.dumps(value)
        await self._exec(
            f"INSERT INTO automod_config (guild_id, {setting}) VALUES (?, ?)"
            f" ON CONFLICT(guild_id) DO UPDATE SET {setting} = excluded.{setting}",
            guild_id, value
        )

    # ── Tickets ───────────────────────────────────────────────────────────────

    async def get_ticket_config(self, guild_id: int) -> dict:
        if guild_id in self._ticket_cache:
            return self._ticket_cache[guild_id]
        row = await self._row("SELECT * FROM ticket_config WHERE guild_id = ?", guild_id)
        if not row:
            await self._exec("INSERT OR IGNORE INTO ticket_config (guild_id) VALUES (?)", guild_id)
            row = await self._row("SELECT * FROM ticket_config WHERE guild_id = ?", guild_id)
        raw_cats = json.loads(row.get("categories") or "[]")
        row["categories"] = [{"name": c, "category_id": None} if isinstance(c, str) else c for c in raw_cats]
        raw_q = row.get("questions")
        if isinstance(raw_q, str):
            try:
                row["questions"] = json.loads(raw_q)
            except Exception:
                row["questions"] = {}
        elif not isinstance(raw_q, dict):
            row["questions"] = {}
        self._ticket_cache[guild_id] = row
        return row

    async def update_ticket_config(self, guild_id: int, setting: str, value):
        if setting not in ALLOWED_TICKET_SETTINGS:
            raise ValueError(f"Paramètre '{setting}' non autorisé.")
        if guild_id in self._ticket_cache:
            self._ticket_cache[guild_id][setting] = value
        if isinstance(value, (list, dict)):
            value = json.dumps(value)
        await self._exec(
            f"INSERT INTO ticket_config (guild_id, {setting}) VALUES (?, ?)"
            f" ON CONFLICT(guild_id) DO UPDATE SET {setting} = excluded.{setting}",
            guild_id, value
        )

    async def increment_ticket_counter(self, guild_id: int) -> int:
        await self._exec("INSERT OR IGNORE INTO ticket_config (guild_id) VALUES (?)", guild_id)
        await self._exec(
            "UPDATE ticket_config SET ticket_counter = ticket_counter + 1 WHERE guild_id = ?", guild_id
        )
        return await self._val("SELECT ticket_counter FROM ticket_config WHERE guild_id = ?", guild_id)

    async def create_ticket(self, guild_id: int, channel_id: int, user_id: int, ticket_number: int, category: str = None, form_responses: dict = None):
        responses_json = json.dumps(form_responses) if form_responses else None
        await self._exec(
            "INSERT INTO tickets (guild_id, channel_id, user_id, ticket_number, category, form_responses) VALUES (?, ?, ?, ?, ?, ?)",
            guild_id, channel_id, user_id, ticket_number, category, responses_json
        )

    async def claim_ticket(self, channel_id: int, user_id: int):
        await self._exec("UPDATE tickets SET claimed_by = ? WHERE channel_id = ?", user_id, channel_id)

    async def unclaim_ticket(self, channel_id: int):
        await self._exec("UPDATE tickets SET claimed_by = NULL WHERE channel_id = ?", channel_id)

    async def get_ticket(self, channel_id: int) -> dict | None:
        return await self._row("SELECT * FROM tickets WHERE channel_id = ?", channel_id)

    async def get_user_open_ticket(self, guild_id: int, user_id: int, category: str = None) -> dict | None:
        if category:
            return await self._row(
                "SELECT * FROM tickets WHERE guild_id = ? AND user_id = ? AND status = 'open' AND category = ?",
                guild_id, user_id, category
            )
        return await self._row(
            "SELECT * FROM tickets WHERE guild_id = ? AND user_id = ? AND status = 'open' AND (category IS NULL OR category = '')",
            guild_id, user_id
        )

    async def close_ticket(self, channel_id: int, closed_by: int):
        await self._exec(
            "UPDATE tickets SET status = 'closed', closed_at = datetime('now'), closed_by = ? WHERE channel_id = ?",
            closed_by, channel_id
        )

    # ── AntiNuke ──────────────────────────────────────────────────────────────
    
    async def get_antinuke_config(self, guild_id: int) -> dict:
        if guild_id in self._antinuke_cache:
            return self._antinuke_cache[guild_id]
        row = await self._row("SELECT * FROM antinuke_config WHERE guild_id = ?", guild_id)
        if not row:
            await self._exec("INSERT OR IGNORE INTO antinuke_config (guild_id) VALUES (?)", guild_id)
            row = await self._row("SELECT * FROM antinuke_config WHERE guild_id = ?", guild_id)
        row["bypass_roles"] = json.loads(row.get("bypass_roles") or "[]")
        self._antinuke_cache[guild_id] = row
        return row

    async def update_antinuke_setting(self, guild_id: int, setting: str, value):
        if setting not in ALLOWED_ANTINUKE_SETTINGS:
            raise ValueError(f"Paramètre '{setting}' non autorisé.")
        if guild_id in self._antinuke_cache:
            self._antinuke_cache[guild_id][setting] = value
        if isinstance(value, list):
            value = json.dumps(value)
        await self._exec(
            f"INSERT INTO antinuke_config (guild_id, {setting}) VALUES (?, ?)"
            f" ON CONFLICT(guild_id) DO UPDATE SET {setting} = excluded.{setting}",
            guild_id, value
        )

    # ── Reaction Roles ────────────────────────────────────────────────────────

    async def create_rr_panel(self, guild_id: int, channel_id: int, message_id: int, title: str, description: str = None, exclusive: bool = False, banner_url: str = None) -> int:
        cur = await self._exec(
            "INSERT INTO rr_panels (guild_id, channel_id, message_id, title, description, exclusive, banner_url) VALUES (?, ?, ?, ?, ?, ?, ?)",
            guild_id, channel_id, message_id, title, description, int(exclusive), banner_url
        )
        return cur.lastrowid

    async def get_rr_panel_by_id(self, panel_id: int, guild_id: int) -> dict | None:
        return await self._row("SELECT * FROM rr_panels WHERE id = ? AND guild_id = ?", panel_id, guild_id)

    async def get_all_rr_panels(self, guild_id: int) -> list:
        return await self._rows("SELECT * FROM rr_panels WHERE guild_id = ? ORDER BY id", guild_id)

    async def get_all_rr_panels_global(self) -> list:
        return await self._rows("SELECT * FROM rr_panels ORDER BY id")

    async def update_rr_panel_banner(self, panel_id: int, banner_url: str = None):
        await self._exec(
            "UPDATE rr_panels SET banner_url = ? WHERE id = ?",
            banner_url,
            panel_id,
        )

    async def update_rr_panel_message(self, panel_id: int, message_id: int):
        await self._exec(
            "UPDATE rr_panels SET message_id = ? WHERE id = ?",
            message_id,
            panel_id,
        )

    async def update_rr_panel(
        self,
        panel_id: int,
        title: str = None,
        description: str = None,
        exclusive: bool = None,
        channel_id: int = None,
    ):
        updates = []
        params = []
        if title is not None:
            updates.append("title = ?")
            params.append(title)
        if description is not None:
            updates.append("description = ?")
            params.append(description)
        if exclusive is not None:
            updates.append("exclusive = ?")
            params.append(int(exclusive))
        if channel_id is not None:
            updates.append("channel_id = ?")
            params.append(channel_id)
        if not updates:
            return
        params.append(panel_id)
        await self._exec(
            f"UPDATE rr_panels SET {', '.join(updates)} WHERE id = ?",
            *params,
        )

    async def add_rr_button(self, panel_id: int, role_id: int, label: str, emoji: str = None, style: str = "secondary") -> int:
        cur = await self._exec(
            "INSERT INTO rr_buttons (panel_id, role_id, label, emoji, style) VALUES (?, ?, ?, ?, ?)",
            panel_id, role_id, label, emoji, style
        )
        return cur.lastrowid

    async def get_rr_buttons(self, panel_id: int) -> list:
        return await self._rows("SELECT * FROM rr_buttons WHERE panel_id = ? ORDER BY id", panel_id)

    async def remove_rr_button(self, button_id: int, panel_id: int):
        await self._exec("DELETE FROM rr_buttons WHERE id = ? AND panel_id = ?", button_id, panel_id)

    async def delete_rr_panel(self, panel_id: int):
        await self._exec("DELETE FROM rr_panels WHERE id = ?", panel_id)

    # ── Embed Custom Buttons ──────────────────────────────────────────────────

    async def save_embed_button(
        self, guild_id: int, channel_id: int, message_id: int,
        label: str, style: str, emoji: str | None,
        action_type: str, action_data: str, ephemeral: bool, position: int
    ) -> int:
        cur = await self._exec(
            """INSERT INTO embed_custom_buttons
               (guild_id, channel_id, message_id, label, style, emoji, action_type, action_data, ephemeral, position)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            guild_id, channel_id, message_id, label, style, emoji,
            action_type, action_data, int(ephemeral), position
        )
        return cur.lastrowid

    async def get_embed_buttons(self, message_id: int) -> list:
        rows = await self._rows(
            "SELECT * FROM embed_custom_buttons WHERE message_id = ? ORDER BY position", message_id
        )
        for r in rows:
            r["ephemeral"] = bool(r["ephemeral"])
        return rows

    async def get_all_embed_button_message_ids(self) -> list:
        return await self._rows(
            "SELECT DISTINCT message_id FROM embed_custom_buttons WHERE action_type != 'link'"
        )

    async def delete_embed_buttons_for_message(self, message_id: int):
        await self._exec("DELETE FROM embed_custom_buttons WHERE message_id = ?", message_id)

    # ── Anti-Raid ─────────────────────────────────────────────────────────────

    async def get_antiraid_config(self, guild_id: int) -> dict:
        if guild_id in self._antiraid_cache:
            return self._antiraid_cache[guild_id]
        row = await self._row("SELECT * FROM antiraid_config WHERE guild_id = ?", guild_id)
        if not row:
            await self._exec("INSERT OR IGNORE INTO antiraid_config (guild_id) VALUES (?)", guild_id)
            row = await self._row("SELECT * FROM antiraid_config WHERE guild_id = ?", guild_id)
        self._antiraid_cache[guild_id] = row
        return row

    async def update_antiraid_setting(self, guild_id: int, setting: str, value):
        if setting not in ALLOWED_ANTIRAID_SETTINGS:
            raise ValueError(f"Paramètre '{setting}' non autorisé.")
        if guild_id in self._antiraid_cache:
            self._antiraid_cache[guild_id][setting] = value
        await self._exec(
            f"INSERT INTO antiraid_config (guild_id, {setting}) VALUES (?, ?)"
            f" ON CONFLICT(guild_id) DO UPDATE SET {setting} = excluded.{setting}",
            guild_id, value
        )

    # ── Auto-sanctions ────────────────────────────────────────────────────────

    async def get_autosanctions(self, guild_id: int) -> list:
        return await self._rows("SELECT * FROM autosanctions WHERE guild_id = ? ORDER BY warn_count", guild_id)

    async def add_autosanction(self, guild_id: int, warn_count: int, action: str, duration: int | None):
        await self._exec(
            "INSERT INTO autosanctions (guild_id, warn_count, action, duration) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(guild_id, warn_count) DO UPDATE SET action = excluded.action, duration = excluded.duration",
            guild_id, warn_count, action, duration
        )

    async def remove_autosanction(self, guild_id: int, warn_count: int) -> bool:
        cur = await self._exec("DELETE FROM autosanctions WHERE guild_id = ? AND warn_count = ?", guild_id, warn_count)
        return cur.rowcount > 0

    # ── Reports ───────────────────────────────────────────────────────────────

    async def create_report(self, guild_id: int, message_id: int, reporter_id: int, reported_id: int, reason: str) -> int:
        cur = await self._exec(
            "INSERT INTO reports (guild_id, message_id, reporter_id, reported_id, reason) VALUES (?, ?, ?, ?, ?)",
            guild_id, message_id, reporter_id, reported_id, reason
        )
        return cur.lastrowid

    async def get_report_by_msg(self, message_id: int) -> dict | None:
        return await self._row("SELECT * FROM reports WHERE message_id = ?", message_id)

    async def resolve_report(self, report_id: int):
        await self._exec("UPDATE reports SET resolved = 1 WHERE id = ?", report_id)

    async def get_unresolved_reports(self) -> list:
        return await self._rows("SELECT * FROM reports WHERE resolved = 0")

    # ── XP Roles ──────────────────────────────────────────────────────────────

    async def get_xp_roles(self, guild_id: int) -> list:
        return await self._rows("SELECT * FROM xp_roles WHERE guild_id = ? ORDER BY level", guild_id)

    async def add_xp_role(self, guild_id: int, level: int, role_id: int):
        await self._exec(
            "INSERT INTO xp_roles (guild_id, level, role_id) VALUES (?, ?, ?)"
            " ON CONFLICT(guild_id, level) DO UPDATE SET role_id = excluded.role_id",
            guild_id, level, role_id
        )

    async def remove_xp_role(self, guild_id: int, level: int) -> bool:
        cur = await self._exec("DELETE FROM xp_roles WHERE guild_id = ? AND level = ?", guild_id, level)
        return cur.rowcount > 0

    # ── TempVoice Config ──────────────────────────────────────────────────────

    async def get_tempvoice_config(self, guild_id: int) -> dict:
        row = await self._row("SELECT * FROM tempvoice_config WHERE guild_id = ?", guild_id)
        if not row:
            await self._exec("INSERT OR IGNORE INTO tempvoice_config (guild_id) VALUES (?)", guild_id)
            row = await self._row("SELECT * FROM tempvoice_config WHERE guild_id = ?", guild_id)
        return row

    async def update_tempvoice_config(self, guild_id: int, setting: str, value):
        if setting not in ALLOWED_TEMPVOICE_SETTINGS:
            raise ValueError(f"Paramètre '{setting}' non autorisé.")
        await self._exec(
            f"INSERT INTO tempvoice_config (guild_id, {setting}) VALUES (?, ?)"
            f" ON CONFLICT(guild_id) DO UPDATE SET {setting} = excluded.{setting}",
            guild_id, value
        )

    # ── TempVoice Channels ────────────────────────────────────────────────────

    async def create_tempvoice_channel(self, channel_id: int, guild_id: int, owner_id: int, control_msg_id: int | None):
        await self._exec(
            "INSERT OR IGNORE INTO tempvoice_channels (channel_id, guild_id, owner_id, control_msg_id) VALUES (?, ?, ?, ?)",
            channel_id, guild_id, owner_id, control_msg_id
        )

    async def get_tempvoice_channel(self, channel_id: int) -> dict | None:
        return await self._row("SELECT * FROM tempvoice_channels WHERE channel_id = ?", channel_id)

    async def get_tempvoice_by_msg(self, msg_id: int) -> dict | None:
        return await self._row("SELECT * FROM tempvoice_channels WHERE control_msg_id = ?", msg_id)

    async def get_all_tempvoice_channels(self) -> list:
        return await self._rows("SELECT * FROM tempvoice_channels")

    async def update_tempvoice_state(self, channel_id: int, locked: int = None, hidden: int = None):
        if locked is not None:
            await self._exec("UPDATE tempvoice_channels SET locked = ? WHERE channel_id = ?", locked, channel_id)
        if hidden is not None:
            await self._exec("UPDATE tempvoice_channels SET hidden = ? WHERE channel_id = ?", hidden, channel_id)

    async def update_tempvoice_allowed(self, channel_id: int, allowed_users: list):
        await self._exec(
            "UPDATE tempvoice_channels SET allowed_users = ? WHERE channel_id = ?",
            json.dumps(allowed_users), channel_id
        )

    async def update_tempvoice_owner(self, channel_id: int, owner_id: int):
        await self._exec("UPDATE tempvoice_channels SET owner_id = ? WHERE channel_id = ?", owner_id, channel_id)

    async def delete_tempvoice_channel(self, channel_id: int):
        await self._exec("DELETE FROM tempvoice_channels WHERE channel_id = ?", channel_id)

    # ── Boost ─────────────────────────────────────────────────────────────────

    async def get_boost_config(self, guild_id: int) -> dict:
        row = await self._row("SELECT * FROM boost_config WHERE guild_id = ?", guild_id)
        if not row:
            await self._exec("INSERT OR IGNORE INTO boost_config (guild_id) VALUES (?)", guild_id)
            row = await self._row("SELECT * FROM boost_config WHERE guild_id = ?", guild_id)
        return row

    async def update_boost_config(self, guild_id: int, setting: str, value):
        if setting not in ALLOWED_BOOST_SETTINGS:
            raise ValueError(f"Paramètre '{setting}' non autorisé.")
        await self._exec(
            f"INSERT INTO boost_config (guild_id, {setting}) VALUES (?, ?)"
            f" ON CONFLICT(guild_id) DO UPDATE SET {setting} = excluded.{setting}",
            guild_id, value
        )

    # ── Cmd permissions ───────────────────────────────────────────────────────

    async def get_cmd_permissions(self, guild_id: int, command: str) -> list:
        return await self._rows(
            "SELECT * FROM cmd_permissions WHERE guild_id = ? AND command = ?", guild_id, command
        )

    async def get_all_cmd_permissions(self, guild_id: int, command: str = None) -> list:
        if command:
            return await self._rows(
                "SELECT * FROM cmd_permissions WHERE guild_id = ? AND command = ? ORDER BY command",
                guild_id, command
            )
        return await self._rows(
            "SELECT * FROM cmd_permissions WHERE guild_id = ? ORDER BY command", guild_id
        )

    async def add_cmd_permission(self, guild_id: int, command: str, ptype: str, target_id: int):
        await self._exec(
            "INSERT OR IGNORE INTO cmd_permissions (guild_id, command, type, target_id) VALUES (?, ?, ?, ?)",
            guild_id, command, ptype, target_id
        )

    async def clear_cmd_permissions(self, guild_id: int, command: str) -> int:
        cur = await self._exec(
            "DELETE FROM cmd_permissions WHERE guild_id = ? AND command = ?", guild_id, command
        )
        return cur.rowcount

    # ── Language ──────────────────────────────────────────────────────────────

    async def get_guild_lang(self, guild_id: int) -> str:
        val = await self._val("SELECT language FROM guild_settings WHERE guild_id = ?", guild_id)
        return val or "fr"

    # ── Sanctions history ─────────────────────────────────────────────────────

    async def next_case_id(self, guild_id: int) -> int:
        await self._exec("INSERT OR IGNORE INTO case_counters (guild_id) VALUES (?)", guild_id)
        await self._exec("UPDATE case_counters SET counter = counter + 1 WHERE guild_id = ?", guild_id)
        return await self._val("SELECT counter FROM case_counters WHERE guild_id = ?", guild_id)

    async def add_sanction(self, guild_id: int, user_id: int, moderator_id: int, stype: str, reason: str = None, duration: str = None, case_id: int = None):
        await self._exec(
            "INSERT INTO sanctions (guild_id, user_id, moderator_id, type, reason, duration, case_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
            guild_id, user_id, moderator_id, stype, reason, duration, case_id
        )

    async def get_sanctions(self, guild_id: int, user_id: int, limit: int = 20) -> list:
        return await self._rows(
            "SELECT * FROM sanctions WHERE guild_id = ? AND user_id = ? ORDER BY created_at DESC LIMIT ?",
            guild_id, user_id, limit
        )

    # ── Giveaways ─────────────────────────────────────────────────────────────

    async def create_giveaway(self, guild_id: int, channel_id: int, prize: str, winners_count: int, host_id: int, ends_at: str) -> int:
        cur = await self._exec(
            "INSERT INTO giveaways (guild_id, channel_id, prize, winners_count, host_id, ends_at) VALUES (?, ?, ?, ?, ?, ?)",
            guild_id, channel_id, prize, winners_count, host_id, ends_at
        )
        return cur.lastrowid

    async def set_giveaway_message(self, giveaway_id: int, message_id: int):
        await self._exec("UPDATE giveaways SET message_id = ? WHERE id = ?", message_id, giveaway_id)

    async def get_giveaway(self, giveaway_id: int) -> dict | None:
        return await self._row("SELECT * FROM giveaways WHERE id = ?", giveaway_id)

    async def get_giveaway_by_msg(self, message_id: int) -> dict | None:
        return await self._row("SELECT * FROM giveaways WHERE message_id = ?", message_id)

    async def get_active_giveaways(self, guild_id: int) -> list:
        return await self._rows("SELECT * FROM giveaways WHERE guild_id = ? AND ended = 0", guild_id)

    async def get_expired_giveaways(self) -> list:
        return await self._rows("SELECT * FROM giveaways WHERE ended = 0 AND ends_at <= datetime('now')")

    async def end_giveaway(self, giveaway_id: int, winner_ids: list):
        await self._exec(
            "UPDATE giveaways SET ended = 1, winner_ids = ? WHERE id = ?",
            json.dumps(winner_ids), giveaway_id
        )

    # ── Starboard ─────────────────────────────────────────────────────────────

    async def get_starboard_config(self, guild_id: int) -> dict:
        row = await self._row("SELECT * FROM starboard_config WHERE guild_id = ?", guild_id)
        if not row:
            await self._exec("INSERT OR IGNORE INTO starboard_config (guild_id) VALUES (?)", guild_id)
            row = await self._row("SELECT * FROM starboard_config WHERE guild_id = ?", guild_id)
        return row

    async def update_starboard_config(self, guild_id: int, channel_id: int, threshold: int):
        await self._exec(
            "INSERT INTO starboard_config (guild_id, channel_id, threshold, enabled) VALUES (?, ?, ?, 1)"
            " ON CONFLICT(guild_id) DO UPDATE SET channel_id = ?, threshold = ?, enabled = 1",
            guild_id, channel_id, threshold, channel_id, threshold
        )

    async def disable_starboard(self, guild_id: int):
        await self._exec("UPDATE starboard_config SET enabled = 0 WHERE guild_id = ?", guild_id)

    async def get_starboard_post(self, original_msg_id: int) -> dict | None:
        return await self._row("SELECT * FROM starboard_posts WHERE original_msg_id = ?", original_msg_id)

    async def upsert_starboard_post(self, original_msg_id: int, guild_id: int, star_msg_id: int, star_count: int):
        await self._exec(
            "INSERT INTO starboard_posts (original_msg_id, guild_id, star_msg_id, star_count) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(original_msg_id) DO UPDATE SET star_msg_id = ?, star_count = ?",
            original_msg_id, guild_id, star_msg_id, star_count, star_msg_id, star_count
        )

    async def delete_starboard_post(self, original_msg_id: int):
        await self._exec("DELETE FROM starboard_posts WHERE original_msg_id = ?", original_msg_id)

    # ── Auto-React Channels ───────────────────────────────────────────────────

    async def get_autoreact_channels(self, guild_id: int) -> list[dict]:
        rows = await self._rows("SELECT * FROM autoreact_channels WHERE guild_id = ?", guild_id)
        result = []
        for r in rows:
            d = dict(r)
            try:
                d["emojis"] = json.loads(d["emojis"])
            except Exception:
                d["emojis"] = ["❤️"]
            result.append(d)
        return result

    async def get_autoreact_channel(self, guild_id: int, channel_id: int) -> dict | None:
        row = await self._row("SELECT * FROM autoreact_channels WHERE guild_id = ? AND channel_id = ?", guild_id, channel_id)
        if not row:
            return None
        d = dict(row)
        try:
            d["emojis"] = json.loads(d["emojis"])
        except Exception:
            d["emojis"] = ["❤️"]
        return d

    async def add_autoreact_channel(self, guild_id: int, channel_id: int, emojis: list[str], photos_only: bool = True):
        emojis_json = json.dumps(emojis if emojis else ["❤️"])
        p_only = 1 if photos_only else 0
        await self._exec(
            "INSERT INTO autoreact_channels (guild_id, channel_id, emojis, photos_only) VALUES (?, ?, ?, ?)"
            " ON CONFLICT(guild_id, channel_id) DO UPDATE SET emojis = excluded.emojis, photos_only = excluded.photos_only",
            guild_id, channel_id, emojis_json, p_only
        )

    async def remove_autoreact_channel(self, guild_id: int, channel_id: int):
        await self._exec("DELETE FROM autoreact_channels WHERE guild_id = ? AND channel_id = ?", guild_id, channel_id)

    async def clear_autoreact_channels(self, guild_id: int):
        await self._exec("DELETE FROM autoreact_channels WHERE guild_id = ?", guild_id)

    # ── AFK ───────────────────────────────────────────────────────────────────

    async def set_afk(self, guild_id: int, user_id: int, reason: str):
        await self._exec(
            "INSERT INTO afk (guild_id, user_id, reason) VALUES (?, ?, ?)"
            " ON CONFLICT(guild_id, user_id) DO UPDATE SET reason = ?, since = datetime('now')",
            guild_id, user_id, reason, reason
        )

    async def get_afk(self, guild_id: int, user_id: int) -> dict | None:
        return await self._row("SELECT * FROM afk WHERE guild_id = ? AND user_id = ?", guild_id, user_id)

    async def remove_afk(self, guild_id: int, user_id: int):
        await self._exec("DELETE FROM afk WHERE guild_id = ? AND user_id = ?", guild_id, user_id)

    # ── Nickname locks ────────────────────────────────────────────────────────

    async def set_nickname_lock(self, guild_id: int, user_id: int, locked_nick: str | None):
        await self._exec(
            "INSERT INTO nickname_locks (guild_id, user_id, locked_nick) VALUES (?, ?, ?)"
            " ON CONFLICT(guild_id, user_id) DO UPDATE SET locked_nick = ?",
            guild_id, user_id, locked_nick, locked_nick
        )

    async def get_nickname_lock(self, guild_id: int, user_id: int) -> dict | None:
        return await self._row("SELECT * FROM nickname_locks WHERE guild_id = ? AND user_id = ?", guild_id, user_id)

    async def remove_nickname_lock(self, guild_id: int, user_id: int) -> bool:
        cur = await self._exec("DELETE FROM nickname_locks WHERE guild_id = ? AND user_id = ?", guild_id, user_id)
        return cur.rowcount > 0

    # ── Whitelist & Blacklist ─────────────────────────────────────────────────

    async def add_whitelist(self, guild_id: int, user_id: int):
        await self._exec("INSERT OR IGNORE INTO whitelist (guild_id, user_id) VALUES (?, ?)", guild_id, user_id)

    async def remove_whitelist(self, guild_id: int, user_id: int) -> bool:
        cur = await self._exec("DELETE FROM whitelist WHERE guild_id = ? AND user_id = ?", guild_id, user_id)
        return cur.rowcount > 0

    async def get_whitelist(self, guild_id: int) -> list:
        return await self._rows("SELECT user_id FROM whitelist WHERE guild_id = ?", guild_id)

    async def is_whitelisted(self, guild_id: int, user_id: int) -> bool:
        return bool(await self._val("SELECT 1 FROM whitelist WHERE guild_id = ? AND user_id = ?", guild_id, user_id))

    async def add_blacklist(self, guild_id: int, user_id: int):
        await self._exec("INSERT OR IGNORE INTO blacklist (guild_id, user_id) VALUES (?, ?)", guild_id, user_id)

    async def remove_blacklist(self, guild_id: int, user_id: int) -> bool:
        cur = await self._exec("DELETE FROM blacklist WHERE guild_id = ? AND user_id = ?", guild_id, user_id)
        return cur.rowcount > 0

    async def get_blacklist(self, guild_id: int) -> list:
        return await self._rows("SELECT user_id FROM blacklist WHERE guild_id = ?", guild_id)

    async def is_blacklisted(self, guild_id: int, user_id: int) -> bool:
        return bool(await self._val("SELECT 1 FROM blacklist WHERE guild_id = ? AND user_id = ?", guild_id, user_id))

    # ── Backups ───────────────────────────────────────────────────────────────

    async def create_backup(self, backup_id: str, guild_id: int, data: str):
        await self._exec("INSERT INTO backups (id, guild_id, data) VALUES (?, ?, ?)", backup_id, guild_id, data)

    async def get_backups(self, guild_id: int) -> list:
        return await self._rows("SELECT id, created_at FROM backups WHERE guild_id = ? ORDER BY created_at DESC", guild_id)

    async def get_backup(self, backup_id: str) -> dict | None:
        return await self._row("SELECT * FROM backups WHERE id = ?", backup_id)

    async def delete_backup(self, backup_id: str) -> bool:
        cur = await self._exec("DELETE FROM backups WHERE id = ?", backup_id)
        return cur.rowcount > 0

    # ── STATS CHANNELS ────────────────────────────────────────────────────────

    async def get_stats_channels(self, guild_id: int) -> dict | None:
        return await self._row("SELECT * FROM stats_channels WHERE guild_id = ?", guild_id)

    async def get_all_stats_channels(self) -> list:
        return await self._rows("SELECT * FROM stats_channels")

    async def set_stats_channels(self, guild_id: int, category_id: int, members_id: int, online_id: int, bots_id: int):
        await self._exec('''
            INSERT INTO stats_channels (guild_id, category_id, members_channel_id, online_channel_id, bots_channel_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                category_id = excluded.category_id,
                members_channel_id = excluded.members_channel_id,
                online_channel_id = excluded.online_channel_id,
                bots_channel_id = excluded.bots_channel_id
        ''', guild_id, category_id, members_id, online_id, bots_id)

    async def delete_stats_channels(self, guild_id: int):
        await self._exec("DELETE FROM stats_channels WHERE guild_id = ?", guild_id)

    # ── Notifications (Twitch / TikTok) ───────────────────────────────────────

    async def set_notification_channel(self, guild_id: int, channel_id: int):
        await self._exec(
            "INSERT INTO notification_config (guild_id, channel_id) VALUES (?, ?)"
            " ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id",
            guild_id, channel_id
        )

    async def get_notification_channel(self, guild_id: int) -> int | None:
        return await self._val("SELECT channel_id FROM notification_config WHERE guild_id = ?", guild_id)

    async def add_notification_feed(self, guild_id: int, channel_id: int, platform: str, username: str):
        await self._exec(
            "INSERT OR IGNORE INTO notification_feeds (guild_id, channel_id, platform, username) VALUES (?, ?, ?, ?)",
            guild_id, channel_id, platform, username
        )

    async def get_notification_feeds(self, guild_id: int) -> list:
        return await self._rows(
            "SELECT * FROM notification_feeds WHERE guild_id = ? ORDER BY platform, username",
            guild_id
        )

    async def get_all_notification_feeds(self) -> list:
        return await self._rows("SELECT * FROM notification_feeds")

    async def remove_notification_feed(self, guild_id: int, platform: str, username: str) -> bool:
        cur = await self._exec(
            "DELETE FROM notification_feeds WHERE guild_id = ? AND platform = ? AND username = ?",
            guild_id, platform, username
        )
        return cur.rowcount > 0

    async def update_notification_message(self, feed_id: int, message: str):
        await self._exec("UPDATE notification_feeds SET message = ? WHERE id = ?", message, feed_id)

    async def update_notification_channel(self, guild_id: int, platform: str, username: str, channel_id: int) -> bool:
        cur = await self._exec(
            "UPDATE notification_feeds SET channel_id = ? WHERE guild_id = ? AND platform = ? AND username = ?",
            channel_id, guild_id, platform, username
        )
        return cur.rowcount > 0

    async def update_notification_role(self, guild_id: int, platform: str, username: str, role_id: int | None) -> bool:
        cur = await self._exec(
            "UPDATE notification_feeds SET ping_role_id = ? WHERE guild_id = ? AND platform = ? AND username = ?",
            role_id, guild_id, platform, username
        )
        return cur.rowcount > 0

    async def update_notification_color(self, guild_id: int, platform: str, username: str, color: str | None) -> bool:
        cur = await self._exec(
            "UPDATE notification_feeds SET embed_color = ? WHERE guild_id = ? AND platform = ? AND username = ?",
            color, guild_id, platform, username
        )
        return cur.rowcount > 0

