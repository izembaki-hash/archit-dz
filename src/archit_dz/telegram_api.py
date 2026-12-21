"""Minimal, reliable Telegram Bot HTTP API client via httpx."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

WORKSPACE_ROOT = Path(__file__).resolve().parent.parent.parent


def load_bot_token() -> str:
    load_dotenv(WORKSPACE_ROOT / ".env", override=False)
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token or token == "your_bot_token_here":
        raise RuntimeError("TELEGRAM_BOT_TOKEN manquant dans .env")
    return token


class TelegramAPI:
    """Synchronous Telegram Bot API client."""

    def __init__(self, token: str | None = None) -> None:
        self.token = token or load_bot_token()
        self.base_url = f"https://api.telegram.org/bot{self.token}"
        self._client = httpx.Client(timeout=45.0)

    def close(self) -> None:
        self._client.close()

    def _post(self, method: str, data: dict[str, Any] | None = None) -> Any:
        resp = self._client.post(f"{self.base_url}/{method}", json=data or {})
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("ok"):
            raise RuntimeError(f"Telegram API error ({method}): {payload}")
        return payload["result"]

    def get_me(self) -> dict[str, Any]:
        return self._post("getMe")

    def get_updates(self, offset: int | None = None, timeout: int = 25) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"timeout": timeout, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        resp = self._client.post(f"{self.base_url}/getUpdates", json=params, timeout=timeout + 15.0)
        resp.raise_for_status()
        payload = resp.json()
        if not payload.get("ok"):
            raise RuntimeError(f"getUpdates failed: {payload}")
        return payload["result"]

    def send_chat_action(self, chat_id: int, action: str = "typing") -> None:
        try:
            self._post("sendChatAction", {"chat_id": chat_id, "action": action})
        except Exception:
            pass

    def send_message(self, chat_id: int, text: str, parse_mode: str | None = None) -> list[dict[str, Any]]:
        """Send a message, chunking cleanly if longer than Telegram's 4096-char limit."""
        chunks: list[str] = []
        remaining = text.strip()
        while remaining:
            if len(remaining) <= 3900:
                chunks.append(remaining)
                break
            split_at = remaining.rfind("\n", 0, 3900)
            if split_at <= 0:
                split_at = 3900
            chunks.append(remaining[:split_at])
            remaining = remaining[split_at:].lstrip()

        results = []
        for chunk in chunks:
            body: dict[str, Any] = {"chat_id": chat_id, "text": chunk}
            if parse_mode:
                body["parse_mode"] = parse_mode
            try:
                results.append(self._post("sendMessage", body))
            except Exception:
                # Retry without parse_mode if markdown formatting caused an issue
                if parse_mode:
                    body.pop("parse_mode", None)
                    results.append(self._post("sendMessage", body))
                else:
                    raise
        return results

    def send_photo(self, chat_id: int, photo_path: Path, caption: str = "") -> dict[str, Any]:
        with photo_path.open("rb") as f:
            files = {"photo": (photo_path.name, f, "image/png")}
            data = {"chat_id": str(chat_id)}
            if caption:
                data["caption"] = caption[:1000]
            resp = self._client.post(f"{self.base_url}/sendPhoto", data=data, files=files, timeout=60.0)
        resp.raise_for_status()
        return resp.json()["result"]

    def send_document(self, chat_id: int, doc_path: Path, caption: str = "") -> dict[str, Any]:
        with doc_path.open("rb") as f:
            files = {"document": (doc_path.name, f)}
            data = {"chat_id": str(chat_id)}
            if caption:
                data["caption"] = caption[:1000]
            resp = self._client.post(f"{self.base_url}/sendDocument", data=data, files=files, timeout=90.0)
        resp.raise_for_status()
        return resp.json()["result"]
