"""Process-local pending connections; caller must authenticate Telegram updates."""

import re
import secrets
import threading
import time
from dataclasses import dataclass, field


@dataclass(frozen=True, repr=False)
class PendingConnection:
    access_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    expires_at: int | None = field(default=None, repr=False)
    refresh_uncertain: bool = field(default=False, repr=False)

    def __post_init__(self):
        if not isinstance(self.access_token, str) or not self.access_token:
            raise ValueError('Access token is required')
        if self.refresh_token is not None and (not isinstance(self.refresh_token, str) or not self.refresh_token):
            raise ValueError('Invalid refresh token')
        if self.expires_at is not None and (type(self.expires_at) is not int or self.expires_at <= 0):
            raise ValueError('Invalid token expiry')
        if type(self.refresh_uncertain) is not bool:
            raise ValueError('Invalid refresh state')


class PendingConnections:
    def __init__(self, allowed_user_id, lifetime_seconds=600):
        if type(allowed_user_id) is not int or allowed_user_id <= 0:
            raise ValueError('A positive Telegram user ID is required')
        if type(lifetime_seconds) not in (int, float) or not 0 < lifetime_seconds <= 600:
            raise ValueError('Pending lifetime must be between zero and ten minutes')
        self._allowed_user_id = allowed_user_id
        self._lifetime = lifetime_seconds
        self._lock = threading.Lock()
        self._entries = {}
        self._sequence = 0
        self._confirmed_sequence = 0

    @property
    def allowed_user_id(self):
        return self._allowed_user_id

    def handoff_url(self, bot_username, reference):
        if (not isinstance(bot_username, str)
                or not re.fullmatch(r'[A-Za-z0-9_]{5,32}', bot_username)
                or not bot_username.lower().endswith('bot')):
            raise ValueError('Invalid bot username')
        if not isinstance(reference, str):
            raise TypeError('Invalid reference')
        with self._lock:
            entry = self._entries.get(reference)
            if (entry is None or entry[3] is not None or time.monotonic() >= entry[0]
                    or entry[5] <= self._confirmed_sequence):
                raise ValueError('Pending connection unavailable')
        return f'https://t.me/{bot_username}?start={reference}'

    def add(self, credential):
        if not isinstance(credential, PendingConnection):
            raise TypeError('Expected a pending connection')
        with self._lock:
            if len(self._entries) >= 100:
                raise ValueError('Too many pending connections')
            reference = secrets.token_urlsafe(24)
            while reference in self._entries:
                reference = secrets.token_urlsafe(24)
            timer = threading.Timer(self._lifetime, self._expire, args=(reference,))
            timer.daemon = True
            self._sequence += 1
            self._entries[reference] = (time.monotonic() + self._lifetime, credential, timer, None, None, self._sequence)
            try:
                timer.start()
            except (RuntimeError, OSError):
                self._entries.pop(reference)
                raise
        return reference

    def _expire(self, reference):
        with self._lock:
            self._entries.pop(reference, None)

    def is_allowed_message(self, update):
        message = update.get('message') if isinstance(update, dict) else None
        if not isinstance(message, dict):
            return False
        sender, chat, text = message.get('from'), message.get('chat'), message.get('text')
        return (isinstance(sender, dict) and isinstance(chat, dict) and isinstance(text, str)
                and type(sender.get('id')) is int and sender['id'] == self._allowed_user_id
                and type(chat.get('id')) is int and chat['id'] == self._allowed_user_id
                and chat.get('type') == 'private')

    def is_allowed_start(self, update):
        return self.is_allowed_message(update) and update['message']['text'].startswith('/start ')

    def begin_confirmation(self, update, *, local_replay=False):
        if not self.is_allowed_start(update):
            return None
        reference = update['message']['text'][7:]
        update_id = update.get('update_id')
        with self._lock:
            entry = self._entries.get(reference)
            if entry is None or time.monotonic() >= entry[0] or entry[5] <= self._confirmed_sequence:
                return None
            if entry[3] is not None:
                if local_replay and type(update_id) is int and update_id >= 0 and entry[4] == update_id:
                    return entry[3]
                return None
            button = 'c_' + secrets.token_urlsafe(24)
            self._entries[reference] = (*entry[:3], button, update_id if type(update_id) is int and update_id >= 0 else None, entry[5])
            return button

    def confirm(self, update):
        result = self.confirm_with_sequence(update)
        return None if result is None else result[0]

    def confirm_with_sequence(self, update):
        if not isinstance(update, dict):
            return None
        query = update.get('callback_query')
        if not isinstance(query, dict):
            return None
        sender = query.get('from')
        message = query.get('message')
        if not isinstance(sender, dict) or not isinstance(message, dict):
            return None
        chat = message.get('chat')
        reference = query.get('data')
        if (not isinstance(chat, dict) or not isinstance(reference, str)
                or type(sender.get('id')) is not int or sender['id'] != self._allowed_user_id
                or type(chat.get('id')) is not int or chat['id'] != self._allowed_user_id
                or chat.get('type') != 'private'):
            return None
        with self._lock:
            key = next((key for key, value in self._entries.items() if value[3] == reference), None)
            entry = self._entries.pop(key, None)
            if entry is None:
                return None
            entry[2].cancel()
            if time.monotonic() >= entry[0] or entry[5] <= self._confirmed_sequence:
                return None
            return entry[1], entry[5]

    def mark_confirmed(self, sequence):
        with self._lock:
            self._confirmed_sequence = max(self._confirmed_sequence, sequence)
