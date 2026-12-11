"""
Telethon client wrapper – Streamlit-safe version.

Runs the entire Telethon client in a dedicated background thread
with its own permanent event loop. This completely avoids the
"event loop must not change after connection" problem.
"""

import asyncio
import threading
from typing import Optional, Dict, Callable, Any
from concurrent.futures import Future

from telethon import TelegramClient
from telethon.tl.types import User, Chat, Channel
from telethon.errors import SessionPasswordNeededError

from config import API_ID, API_HASH, SESSION_PATH
from database import upsert_recipient, add_log


class TelegramManager:
    def __init__(self):
        self.client: Optional[TelegramClient] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._is_authorized = False

    # ─────────────────────────────────────────────
    # Background loop management
    # ─────────────────────────────────────────────

    def _start_background_loop(self):
        """Start a permanent event loop in a daemon thread."""
        if self._thread and self._thread.is_alive():
            return

        def run_loop():
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self._ready.set()
            self._loop.run_forever()

        self._thread = threading.Thread(target=run_loop, daemon=True, name="TelethonLoop")
        self._thread.start()
        self._ready.wait(timeout=5)

    def _run(self, coro) -> Any:
        """
        Submit a coroutine to the background loop and wait for the result.
        Safe to call from Streamlit's main thread.
        """
        if not self._loop or not self._loop.is_running():
            self._start_background_loop()

        future: Future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=60)  # 60s timeout for login/sync

    # ─────────────────────────────────────────────
    # Public API (all sync from Streamlit's perspective)
    # ─────────────────────────────────────────────

    def connect(self, api_id: str = None, api_hash: str = None) -> bool:
        """Connect (or reconnect) using existing session."""
        api_id = api_id or API_ID
        api_hash = api_hash or API_HASH

        if not api_id or not api_hash:
            raise ValueError("API_ID and API_HASH are required. Set them in .env")

        async def _connect():
            if self.client is None:
                self.client = TelegramClient(
                    str(SESSION_PATH),
                    int(api_id),
                    api_hash,
                    device_model="LT Automation",
                    system_version="Windows",
                    app_version="1.0.0",
                )
            if not self.client.is_connected():
                await self.client.connect()
            self._is_authorized = await self.client.is_user_authorized()
            return self._is_authorized

        return self._run(_connect())

    def start_login(self, phone: str) -> str:
        """Send login code. Returns phone_code_hash."""
        async def _start():
            if not self.client or not self.client.is_connected():
                await self.client.connect()
            result = await self.client.send_code_request(phone)
            return result.phone_code_hash

        return self._run(_start())

    def complete_login(self, phone: str, code: str, phone_code_hash: str,
                       password: str = None) -> bool:
        """Complete login with code (+ optional 2FA)."""
        async def _complete():
            try:
                await self.client.sign_in(
                    phone=phone,
                    code=code,
                    phone_code_hash=phone_code_hash
                )
            except SessionPasswordNeededError:
                if not password:
                    raise ValueError("2FA password is required")
                await self.client.sign_in(password=password)

            self._is_authorized = await self.client.is_user_authorized()
            if self._is_authorized:
                me = await self.client.get_me()
                add_log("info", f"Logged in as {me.first_name} (@{me.username})")
            return self._is_authorized

        return self._run(_complete())

    def logout(self):
        async def _logout():
            if self.client:
                await self.client.log_out()
                self._is_authorized = False
                add_log("info", "Logged out")

        self._run(_logout())

    def get_me(self) -> Optional[Dict]:
        if not self.is_ready:
            return None

        async def _me():
            me = await self.client.get_me()
            return {
                "id": me.id,
                "first_name": me.first_name or "",
                "last_name": me.last_name or "",
                "username": me.username or "",
                "phone": me.phone or "",
            }

        return self._run(_me())

    def sync_dialogs(self, progress_callback: Callable = None) -> int:
        """Fetch all dialogs and store them in the database."""
        if not self.is_ready:
            raise RuntimeError("Not connected / not authorized")

        async def _sync():
            count = 0
            async for dialog in self.client.iter_dialogs():
                entity = dialog.entity

                if isinstance(entity, User):
                    chat_type = "bot" if entity.bot else "user"
                    name = (entity.first_name or "")
                    if entity.last_name:
                        name += " " + entity.last_name
                    username = entity.username or ""
                    chat_id = entity.id
                elif isinstance(entity, Chat):
                    chat_type = "group"
                    name = entity.title or ""
                    username = ""
                    chat_id = entity.id
                elif isinstance(entity, Channel):
                    chat_type = "group" if entity.megagroup else "channel"
                    name = entity.title or ""
                    username = entity.username or ""
                    chat_id = entity.id
                else:
                    continue

                name = name.strip()
                if not name:
                    continue

                last_msg_at = None
                last_msg_id = None
                try:
                    if getattr(dialog, "date", None):
                        last_msg_at = dialog.date.isoformat()
                    msg = getattr(dialog, "message", None)
                    if msg is not None and getattr(msg, "id", None):
                        last_msg_id = msg.id
                except Exception:
                    pass

                upsert_recipient(
                    chat_id, name, username, chat_type,
                    last_message_at=last_msg_at,
                    last_message_id=last_msg_id,
                )
                count += 1

                if progress_callback and count % 25 == 0:
                    progress_callback(count)

            add_log("info", f"Synced {count} recipients")
            return count

        return self._run(_sync())

    def disconnect(self):
        async def _disconnect():
            if self.client and self.client.is_connected():
                await self.client.disconnect()

        try:
            self._run(_disconnect())
        except Exception:
            pass

    @property
    def is_ready(self) -> bool:
        return self.client is not None and self._is_authorized

    @property
    def is_connected(self) -> bool:
        return self.client is not None and self.client.is_connected()


# Global singleton
tg = TelegramManager()


# Backward-compatible helper (no longer needed, but kept so old code doesn't break)
def run_async(coro):
    """Deprecated – use the methods on `tg` directly."""
    raise RuntimeError(
        "run_async is no longer used. Call methods on `tg` (TelegramManager) instead."
    )
