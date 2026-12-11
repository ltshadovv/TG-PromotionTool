"""
SQLite database layer for LT Message Automation.
Tables: settings, recipients, templates, history, logs
"""

import sqlite3
from datetime import datetime
from typing import List, Dict, Optional, Any
from contextlib import contextmanager

from config import DB_PATH


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session():
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    """Create all tables if they do not exist + run lightweight migrations."""
    with db_session() as conn:
        # Settings (key-value)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT
            )
        """)

        # Recipients (users + groups)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS recipients (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id          INTEGER UNIQUE NOT NULL,
                name             TEXT,
                username         TEXT,
                type             TEXT CHECK(type IN ('user', 'group', 'channel', 'bot')),
                selected         INTEGER DEFAULT 0,
                last_message_at  TEXT,
                last_message_id  INTEGER,
                last_synced      TEXT,
                created_at       TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at       TEXT
            )
        """)

        # Lightweight migrations for existing databases
        cols = {row[1] for row in conn.execute("PRAGMA table_info(recipients)").fetchall()}
        if "last_message_at" not in cols:
            conn.execute("ALTER TABLE recipients ADD COLUMN last_message_at TEXT")
        if "last_message_id" not in cols:
            conn.execute("ALTER TABLE recipients ADD COLUMN last_message_id INTEGER")
        if "updated_at" not in cols:
            conn.execute("ALTER TABLE recipients ADD COLUMN updated_at TEXT")

        # Message templates
        conn.execute("""
            CREATE TABLE IF NOT EXISTS templates (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT UNIQUE NOT NULL,
                content    TEXT NOT NULL,
                has_media  INTEGER DEFAULT 0,
                media_path TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Send history
        conn.execute("""
            CREATE TABLE IF NOT EXISTS history (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                recipient_id INTEGER,
                chat_id      INTEGER,
                template_id  INTEGER,
                message      TEXT,
                status       TEXT CHECK(status IN ('success', 'failed', 'skipped')),
                error        TEXT,
                sent_at      TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (recipient_id) REFERENCES recipients(id)
            )
        """)

        # Detailed logs
        conn.execute("""
            CREATE TABLE IF NOT EXISTS logs (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                level     TEXT,
                message   TEXT,
                details   TEXT,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Indexes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_recipients_type ON recipients(type)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_recipients_selected ON recipients(selected)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_history_status ON history(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_history_sent_at ON history(sent_at)")

        # Collections
        conn.execute("""
            CREATE TABLE IF NOT EXISTS collections (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT UNIQUE NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS collection_members (
                collection_id INTEGER NOT NULL,
                chat_id       INTEGER NOT NULL,
                PRIMARY KEY (collection_id, chat_id),
                FOREIGN KEY (collection_id) REFERENCES collections(id) ON DELETE CASCADE
            )
        """)

        # Selection history (for Undo)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS selection_history (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                label      TEXT,
                chat_ids   TEXT NOT NULL,
                count      INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        """)


# ─────────────────────────────────────────────
# Settings helpers
# ─────────────────────────────────────────────

def get_setting(key: str, default: Any = None) -> Any:
    with db_session() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key: str, value: Any):
    with db_session() as conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value))
        )


# ─────────────────────────────────────────────
# Recipients helpers
# ─────────────────────────────────────────────

def upsert_recipient(
    chat_id: int,
    name: str,
    username: str,
    chat_type: str,
    last_message_at: str = None,
    last_message_id: int = None,
):
    now = datetime.utcnow().isoformat()
    with db_session() as conn:
        conn.execute("""
            INSERT INTO recipients (
                chat_id, name, username, type,
                last_message_at, last_message_id,
                last_synced, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET
                name = excluded.name,
                username = excluded.username,
                type = excluded.type,
                last_message_at = COALESCE(excluded.last_message_at, recipients.last_message_at),
                last_message_id = COALESCE(excluded.last_message_id, recipients.last_message_id),
                last_synced = excluded.last_synced,
                updated_at = excluded.updated_at
        """, (
            chat_id, name, username, chat_type,
            last_message_at, last_message_id,
            now, now
        ))


def get_all_recipients(
    chat_type: Optional[str] = None,
    selected_only: bool = False,
    sort_by: str = "name_asc",
) -> List[Dict]:
    query = "SELECT * FROM recipients WHERE 1=1"
    params = []

    if chat_type:
        query += " AND type = ?"
        params.append(chat_type)
    if selected_only:
        query += " AND selected = 1"

    order_map = {
        "newest": "CASE WHEN last_message_at IS NULL THEN 1 ELSE 0 END, last_message_at DESC, name COLLATE NOCASE ASC",
        "oldest": "CASE WHEN last_message_at IS NULL THEN 1 ELSE 0 END, last_message_at ASC, name COLLATE NOCASE ASC",
        "name_asc": "name COLLATE NOCASE ASC",
        "name_desc": "name COLLATE NOCASE DESC",
        "selected_first": "selected DESC, name COLLATE NOCASE ASC",
        "imported": "CASE WHEN last_synced IS NULL THEN 1 ELSE 0 END, last_synced DESC, name COLLATE NOCASE ASC",
        "type": "type ASC, name COLLATE NOCASE ASC",
    }

    order = order_map.get(sort_by, order_map["newest"])
    query += f" ORDER BY {order}"

    with db_session() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]


def search_recipients(query: str) -> List[Dict]:
    q = f"%{query}%"
    with db_session() as conn:
        rows = conn.execute("""
            SELECT * FROM recipients
            WHERE name LIKE ? OR username LIKE ? OR CAST(chat_id AS TEXT) LIKE ?
            ORDER BY name COLLATE NOCASE
            LIMIT 200
        """, (q, q, q)).fetchall()
        return [dict(r) for r in rows]


def set_selected(chat_ids: List[int], selected: bool = True):
    if not chat_ids:
        return
    placeholders = ",".join("?" * len(chat_ids))
    with db_session() as conn:
        conn.execute(
            f"UPDATE recipients SET selected = ? WHERE chat_id IN ({placeholders})",
            [1 if selected else 0] + chat_ids
        )


def clear_all_selected():
    with db_session() as conn:
        conn.execute("UPDATE recipients SET selected = 0")


def get_selected_count() -> int:
    with db_session() as conn:
        row = conn.execute("SELECT COUNT(*) as cnt FROM recipients WHERE selected = 1").fetchone()
        return row["cnt"] if row else 0


def get_recipient_stats() -> Dict[str, int]:
    with db_session() as conn:
        total = conn.execute("SELECT COUNT(*) as c FROM recipients").fetchone()["c"]
        users = conn.execute("SELECT COUNT(*) as c FROM recipients WHERE type = 'user'").fetchone()["c"]
        groups = conn.execute("SELECT COUNT(*) as c FROM recipients WHERE type = 'group'").fetchone()["c"]
        channels = conn.execute("SELECT COUNT(*) as c FROM recipients WHERE type = 'channel'").fetchone()["c"]
        selected = conn.execute("SELECT COUNT(*) as c FROM recipients WHERE selected = 1").fetchone()["c"]
        return {
            "total": total,
            "users": users,
            "groups": groups,
            "channels": channels,
            "selected": selected,
        }


# ─────────────────────────────────────────────
# Templates helpers
# ─────────────────────────────────────────────

def save_template(name: str, content: str, has_media: bool = False, media_path: str = None) -> int:
    now = datetime.utcnow().isoformat()
    with db_session() as conn:
        cur = conn.execute("""
            INSERT INTO templates (name, content, has_media, media_path, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                content = excluded.content,
                has_media = excluded.has_media,
                media_path = excluded.media_path,
                updated_at = excluded.updated_at
        """, (name, content, 1 if has_media else 0, media_path, now))
        return cur.lastrowid


def get_templates() -> List[Dict]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM templates ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def get_template(name: str) -> Optional[Dict]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM templates WHERE name = ?", (name,)).fetchone()
        return dict(row) if row else None


def delete_template(name: str):
    with db_session() as conn:
        conn.execute("DELETE FROM templates WHERE name = ?", (name,))


# ─────────────────────────────────────────────
# History & Logs
# ─────────────────────────────────────────────

def add_history(recipient_id: int, chat_id: int, message: str, status: str,
                error: str = None, template_id: int = None):
    with db_session() as conn:
        conn.execute("""
            INSERT INTO history (recipient_id, chat_id, template_id, message, status, error)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (recipient_id, chat_id, template_id, message, status, error))


def get_history(limit: int = 100) -> List[Dict]:
    with db_session() as conn:
        rows = conn.execute("""
            SELECT h.*, r.name as recipient_name
            FROM history h
            LEFT JOIN recipients r ON h.recipient_id = r.id
            ORDER BY h.sent_at DESC
            LIMIT ?
        """, (limit,)).fetchall()
        return [dict(r) for r in rows]


def add_log(level: str, message: str, details: str = None):
    with db_session() as conn:
        conn.execute(
            "INSERT INTO logs (level, message, details) VALUES (?, ?, ?)",
            (level, message, details)
        )


def get_logs(limit: int = 200) -> List[Dict]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM logs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]



# ─────────────────────────────────────────────
# Collections helpers
# ─────────────────────────────────────────────

def get_collections() -> List[Dict]:
    with db_session() as conn:
        rows = conn.execute("""
            SELECT c.*,
                   (SELECT COUNT(*) FROM collection_members m WHERE m.collection_id = c.id) as member_count
            FROM collections c
            ORDER BY c.name COLLATE NOCASE
        """).fetchall()
        return [dict(r) for r in rows]


def create_collection(name: str) -> int:
    now = datetime.utcnow().isoformat()
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO collections (name, updated_at) VALUES (?, ?)",
            (name.strip(), now)
        )
        return cur.lastrowid


def rename_collection(collection_id: int, new_name: str):
    now = datetime.utcnow().isoformat()
    with db_session() as conn:
        conn.execute(
            "UPDATE collections SET name = ?, updated_at = ? WHERE id = ?",
            (new_name.strip(), now, collection_id)
        )


def delete_collection(collection_id: int):
    with db_session() as conn:
        conn.execute("DELETE FROM collection_members WHERE collection_id = ?", (collection_id,))
        conn.execute("DELETE FROM collections WHERE id = ?", (collection_id,))


def save_selection_to_collection(collection_id: int):
    """Replace collection members with currently selected recipients."""
    selected = get_all_recipients(selected_only=True)
    now = datetime.utcnow().isoformat()
    with db_session() as conn:
        conn.execute("DELETE FROM collection_members WHERE collection_id = ?", (collection_id,))
        for r in selected:
            conn.execute(
                "INSERT OR IGNORE INTO collection_members (collection_id, chat_id) VALUES (?, ?)",
                (collection_id, r["chat_id"])
            )
        conn.execute(
            "UPDATE collections SET updated_at = ? WHERE id = ?",
            (now, collection_id)
        )


def load_collection_to_selection(collection_id: int, replace: bool = True):
    """Load collection members into the selected set."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT chat_id FROM collection_members WHERE collection_id = ?",
            (collection_id,)
        ).fetchall()
        chat_ids = [r["chat_id"] for r in rows]

    if replace:
        clear_all_selected()
    if chat_ids:
        set_selected(chat_ids, selected=True)
    return len(chat_ids)


def get_collection_chat_ids(collection_id: int) -> List[int]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT chat_id FROM collection_members WHERE collection_id = ?",
            (collection_id,)
        ).fetchall()
        return [r["chat_id"] for r in rows]


# ─────────────────────────────────────────────
# Selection History (Undo)
# ─────────────────────────────────────────────

def snapshot_selection(label: str = None):
    """Save current selected chat_ids as a history entry."""
    selected = get_all_recipients(selected_only=True)
    chat_ids = [str(r["chat_id"]) for r in selected]
    import json
    payload = json.dumps(chat_ids)
    with db_session() as conn:
        conn.execute(
            "INSERT INTO selection_history (label, chat_ids, count) VALUES (?, ?, ?)",
            (label or f"{len(chat_ids)} chats", payload, len(chat_ids))
        )
        # Keep only last 20 snapshots
        conn.execute("""
            DELETE FROM selection_history
            WHERE id NOT IN (
                SELECT id FROM selection_history ORDER BY created_at DESC LIMIT 20
            )
        """)


def get_selection_history(limit: int = 10) -> List[Dict]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM selection_history ORDER BY created_at DESC LIMIT ?",
            (limit,)
        ).fetchall()
        return [dict(r) for r in rows]


def restore_selection_from_history(history_id: int):
    import json
    with db_session() as conn:
        row = conn.execute(
            "SELECT chat_ids FROM selection_history WHERE id = ?", (history_id,)
        ).fetchone()
        if not row:
            return 0
        chat_ids = [int(x) for x in json.loads(row["chat_ids"])]

    clear_all_selected()
    if chat_ids:
        set_selected(chat_ids, selected=True)
    return len(chat_ids)


def query_recipients_for_builder(
    types: List[str] = None,
    contains: str = None,
    source_chat_ids: List[int] = None,
    limit_mode: str = "all",
    limit_n: int = None,
    sort_for_first_last: str = "name_asc",
) -> List[Dict]:
    """
    Dry-run query used by the Selection Builder.
    Returns matching recipients without changing selection.
    """
    query = "SELECT * FROM recipients WHERE 1=1"
    params: list = []

    if source_chat_ids is not None:
        if not source_chat_ids:
            return []
        placeholders = ",".join("?" * len(source_chat_ids))
        query += f" AND chat_id IN ({placeholders})"
        params.extend(source_chat_ids)

    if types:
        placeholders = ",".join("?" * len(types))
        query += f" AND type IN ({placeholders})"
        params.extend(types)

    if contains and contains.strip():
        q = f"%{contains.strip()}%"
        query += " AND (name LIKE ? OR username LIKE ?)"
        params.extend([q, q])

    # Ordering for First / Last
    if limit_mode in ("first", "last"):
        order = "name COLLATE NOCASE ASC" if limit_mode == "first" else "name COLLATE NOCASE DESC"
        query += f" ORDER BY {order}"
    else:
        query += " ORDER BY name COLLATE NOCASE ASC"

    with db_session() as conn:
        rows = conn.execute(query, params).fetchall()
        results = [dict(r) for r in rows]

    if limit_mode == "random" and limit_n and limit_n > 0:
        import random
        if len(results) > limit_n:
            results = random.sample(results, limit_n)
    elif limit_mode in ("first", "last", "maximum") and limit_n and limit_n > 0:
        results = results[:limit_n]

    return results


def ensure_default_template():
    """Create the default promo template if it does not exist."""
    existing = get_template("Default Promo")
    if existing:
        return

    default_msg = """Cheap bans starting from 50USD 🔥 
--> permanent ban only 💕
--> fastest + trusted 💕 

Bonus :
--> lifetime guarantee ✅
--> fastest in market ✅

@ltb4nning for proofs + Free CPR / mass report tools 💕"""

    save_template("Default Promo", default_msg)
    add_log("info", "Default promo template created")


# Initialize on import
init_db()
ensure_default_template()
