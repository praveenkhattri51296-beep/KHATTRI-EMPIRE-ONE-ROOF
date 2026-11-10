"""Telegram alerts + console logging. No token -> console only."""
from __future__ import annotations

import json
import urllib.request


class Notifier:
    def __init__(self, token: str, chat_id: str):
        self.token, self.chat_id = token, chat_id

    def send(self, text: str) -> None:
        print(f"[MONEY] {text}")
        if not self.token or not self.chat_id:
            return
        try:
            url = f"https://api.telegram.org/bot{self.token}/sendMessage"
            data = json.dumps({"chat_id": self.chat_id, "text": text}).encode()
            req = urllib.request.Request(url, data=data,
                                         headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=10)
        except Exception as e:  # alerts must never crash the bot
            print(f"[MONEY] telegram failed: {e}")
