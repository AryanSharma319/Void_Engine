"""Small SQLite persistence layer for conversations, installed models and settings."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def database_path() -> Path:
    configured = os.getenv("VOID_DATABASE_PATH")
    return Path(configured).expanduser() if configured else Path(__file__).resolve().parents[2] / "chat_history.db"


@contextmanager
def connection() -> Iterator[sqlite3.Connection]:
    path = database_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def create_database() -> None:
    with connection() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA synchronous=NORMAL")
        con.executescript("""
        CREATE TABLE IF NOT EXISTS conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL DEFAULT 1,
            title TEXT NOT NULL DEFAULT 'New conversation',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL DEFAULT 1,
            role TEXT NOT NULL CHECK(role IN ('system','user','assistant')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);
        CREATE TABLE IF NOT EXISTS installed_models (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            publisher TEXT,
            source_url TEXT,
            filename TEXT NOT NULL UNIQUE,
            path TEXT NOT NULL UNIQUE,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT,
            architecture TEXT,
            quantization TEXT,
            context_length INTEGER,
            license TEXT,
            source_revision TEXT,
            added_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """)
        # Upgrade the earlier chat_history.db schema in place when it is used.
        for table, column, definition in (
            ("conversations", "user_id", "INTEGER NOT NULL DEFAULT 1"),
            ("messages", "user_id", "INTEGER NOT NULL DEFAULT 1"),
            ("installed_models", "source_revision", "TEXT"),
        ):
            existing = {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}
            if column not in existing:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def create_conversation(user_id: int = 1, title: str = "New conversation", now: str = "") -> dict[str, Any]:
    with connection() as con:
        cur = con.execute("INSERT INTO conversations(user_id,title,created_at,updated_at) VALUES(?,?,?,?)", (user_id, title, now, now))
        row = con.execute("SELECT * FROM conversations WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)


def list_conversations(user_id: int = 1) -> list[dict[str, Any]]:
    with connection() as con:
        return [dict(row) for row in con.execute("SELECT * FROM conversations WHERE user_id=? ORDER BY updated_at DESC", (user_id,))]


def get_conversation(conversation_id: int, user_id: int = 1) -> dict[str, Any] | None:
    with connection() as con:
        row = con.execute("SELECT * FROM conversations WHERE id=? AND user_id=?", (conversation_id, user_id)).fetchone()
        return dict(row) if row else None


def rename_conversation(conversation_id: int, user_id: int, title: str, now: str) -> bool:
    with connection() as con:
        cur = con.execute("UPDATE conversations SET title=?, updated_at=? WHERE id=? AND user_id=?", (title, now, conversation_id, user_id))
        return cur.rowcount > 0


def delete_conversation(conversation_id: int, user_id: int = 1) -> bool:
    with connection() as con:
        exists = con.execute("SELECT 1 FROM conversations WHERE id=? AND user_id=?", (conversation_id, user_id)).fetchone()
        if not exists:
            return False
        con.execute("DELETE FROM messages WHERE conversation_id=? AND user_id=?", (conversation_id, user_id))
        con.execute("DELETE FROM conversations WHERE id=? AND user_id=?", (conversation_id, user_id))
        return True


def add_message(conversation_id: int, user_id: int, role: str, content: str, now: str) -> dict[str, Any]:
    if role not in {"system", "user", "assistant"}:
        raise ValueError("Invalid message role")
    with connection() as con:
        exists = con.execute("SELECT 1 FROM conversations WHERE id=? AND user_id=?", (conversation_id, user_id)).fetchone()
        if not exists:
            raise ValueError("Conversation not found")
        cur = con.execute("INSERT INTO messages(conversation_id,user_id,role,content,created_at) VALUES(?,?,?,?,?)", (conversation_id, user_id, role, content, now))
        con.execute("UPDATE conversations SET updated_at=? WHERE id=?", (now, conversation_id))
        row = con.execute("SELECT * FROM messages WHERE id=?", (cur.lastrowid,)).fetchone()
        return dict(row)


def list_messages(conversation_id: int, user_id: int = 1) -> list[dict[str, Any]]:
    with connection() as con:
        return [dict(row) for row in con.execute("SELECT * FROM messages WHERE conversation_id=? AND user_id=? ORDER BY id", (conversation_id, user_id))]


def upsert_model(model: dict[str, Any]) -> None:
    with connection() as con:
        con.execute("""INSERT INTO installed_models
        (id,name,publisher,source_url,filename,path,size_bytes,sha256,architecture,quantization,context_length,license,source_revision,added_at)
        VALUES(:id,:name,:publisher,:source_url,:filename,:path,:size_bytes,:sha256,:architecture,:quantization,:context_length,:license,:source_revision,:added_at)
        ON CONFLICT(id) DO UPDATE SET name=excluded.name, filename=excluded.filename, path=excluded.path,
        size_bytes=excluded.size_bytes, sha256=excluded.sha256, architecture=excluded.architecture,
        quantization=excluded.quantization, context_length=excluded.context_length, license=excluded.license,
        source_revision=excluded.source_revision""", model)


def list_models() -> list[dict[str, Any]]:
    with connection() as con:
        return [dict(row) for row in con.execute("SELECT * FROM installed_models ORDER BY added_at DESC")]


def get_model(model_id: str) -> dict[str, Any] | None:
    with connection() as con:
        row = con.execute("SELECT * FROM installed_models WHERE id=?", (model_id,)).fetchone()
        return dict(row) if row else None


def delete_model(model_id: str) -> dict[str, Any] | None:
    with connection() as con:
        row = con.execute("SELECT * FROM installed_models WHERE id=?", (model_id,)).fetchone()
        if row:
            con.execute("DELETE FROM installed_models WHERE id=?", (model_id,))
            return dict(row)
        return None


def get_settings() -> dict[str, Any]:
    with connection() as con:
        return {row["key"]: json.loads(row["value_json"]) for row in con.execute("SELECT key,value_json FROM settings")}


def update_settings(values: dict[str, Any], now: str) -> dict[str, Any]:
    with connection() as con:
        for key, value in values.items():
            con.execute("INSERT INTO settings(key,value_json,updated_at) VALUES(?,?,?) ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at", (key, json.dumps(value), now))
    return get_settings()

# Backwards-compatible names used by the first prototype.
def new_conversation(user_id, title, created_at, updated_at):
    return create_conversation(user_id, title, created_at)["id"]

def load_conversation(user_ID):
    return list_conversations(user_ID)

def delete_conversation_legacy(user_id, conv_id):
    return delete_conversation(conv_id, user_id)

def conv_checker(user_id, conv_id):
    return get_conversation(conv_id, user_id) is not None

def new_message(user_id, conversation_id, role, content, created_at):
    if conversation_id == -1:
        conversation_id = create_conversation(user_id, content[:50] or "New conversation", created_at)["id"]
    message = add_message(conversation_id, user_id, role, content, created_at)
    return {"user_id": user_id, "conversation_id": conversation_id, "message_id": message["id"]}

def load_messages(conv_id, user_id):
    return list_messages(conv_id, user_id)
