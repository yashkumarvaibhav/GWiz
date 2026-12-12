"""SQLite migration and durable identifiers for invite access."""
import hmac
import sqlite3

from backend.config.config import get_settings


def subject_key(sub: str) -> str:
    pepper = get_settings().tombstone_pepper
    if len(pepper.strip()) < 32:
        raise RuntimeError("Configure a persistent TOMBSTONE_PEPPER of at least 32 characters")
    return hmac.digest(pepper.encode(), sub.encode(), "sha256").hex()


def migrate(db: sqlite3.Connection) -> None:
    # SQLite cannot drop NOT NULL in place on all supported versions.
    # Disable FK enforcement only on this connection, before BEGIN. Never
    # rename the original table (SQLite would rewrite dependent references).
    db.execute("PRAGMA foreign_keys=OFF")
    try:
        db.executescript("""
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS invites(
            id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL,
            inviter TEXT NOT NULL, label TEXT NOT NULL, note TEXT NOT NULL,
            created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
            max_uses INTEGER NOT NULL CHECK(max_uses BETWEEN 1 AND 20),
            revoked INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS invite_uses(
            invite_id TEXT NOT NULL REFERENCES invites(id),
            account_id TEXT UNIQUE REFERENCES users(id) ON DELETE SET NULL,
            used_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS uses_by_invite ON invite_uses(invite_id);
        CREATE TABLE IF NOT EXISTS password_resets(
            token_hash TEXT PRIMARY KEY,
            account_id TEXT UNIQUE NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS daily_ai_usage(
            account_id TEXT REFERENCES users(id) ON DELETE CASCADE,
            day TEXT NOT NULL, requests INTEGER NOT NULL,
            PRIMARY KEY(account_id, day)
        );
        CREATE TABLE IF NOT EXISTS tombstones(
            subject_key TEXT PRIMARY KEY, invite_id TEXT REFERENCES invites(id), deleted_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS auth_attempts(
            bucket TEXT PRIMARY KEY, attempts INTEGER NOT NULL, expires_at INTEGER NOT NULL
        );
        CREATE INDEX IF NOT EXISTS attempts_expiry ON auth_attempts(expires_at);
        CREATE TABLE IF NOT EXISTS connection_total(
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), total INTEGER NOT NULL
        );
        INSERT OR IGNORE INTO connection_total SELECT 1, count(google_sub) FROM users;
        """)
        if "user_id" not in {r[1] for r in db.execute("PRAGMA table_info(users)")}:
            db.execute("""CREATE TABLE new_users(
                id TEXT PRIMARY KEY, google_sub TEXT UNIQUE, email TEXT NOT NULL DEFAULT '',
                name TEXT, picture_url TEXT, created_at TEXT NOT NULL,
                user_id TEXT COLLATE NOCASE UNIQUE, password_hash TEXT,
                invite_id TEXT REFERENCES invites(id), disabled INTEGER NOT NULL DEFAULT 0,
                session_version INTEGER NOT NULL DEFAULT 0
            )""")
            db.execute("""INSERT INTO new_users(id,google_sub,email,name,picture_url,created_at)
                        SELECT id,google_sub,email,name,picture_url,created_at FROM users""")
            db.execute("DROP TABLE users")
            db.execute("ALTER TABLE new_users RENAME TO users")
            db.execute("ALTER TABLE web_sessions ADD COLUMN session_version INTEGER")
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("Foreign key check failed during account migration")
        columns = {r[1] for r in db.execute("PRAGMA table_info(users)")}
        if "terms_accepted_at" not in columns:
            db.execute("ALTER TABLE users ADD COLUMN terms_accepted_at TEXT")
        if "terms_version" not in columns:
            db.execute("ALTER TABLE users ADD COLUMN terms_version TEXT")
        db.commit()
    finally:
        db.rollback()
        db.execute("PRAGMA foreign_keys=ON")
