"""Pending in-memory connections and encrypted confirmed connections."""

import json
import re
import secrets
import threading
import time
from dataclasses import dataclass, field

from cryptography.fernet import Fernet

from app.db import SharedConnection

_MAX_PENDING_CONNECTIONS = 100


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


@dataclass
class _PendingEntry:
    expires_at: float
    credential: PendingConnection
    button: str | None = None
    update_id: int | None = None
    sequence: int = 0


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

    def _prune_expired(self, now):
        expired = [
            key for key, value in self._entries.items()
            if value.expires_at <= now or value.sequence <= self._confirmed_sequence
        ]
        for key in expired:
            self._entries.pop(key, None)

    def handoff_url(self, bot_username, reference):
        if (not isinstance(bot_username, str)
                or not re.fullmatch(r'[A-Za-z0-9_]{5,32}', bot_username)
                or not bot_username.lower().endswith('bot')):
            raise ValueError('Invalid bot username')
        if not isinstance(reference, str):
            raise TypeError('Invalid reference')
        with self._lock:
            now = time.monotonic()
            self._prune_expired(now)
            entry = self._entries.get(reference)
            if entry is None or entry.button is not None:
                raise ValueError('Pending connection unavailable')
        return f'https://t.me/{bot_username}?start={reference}'

    def add(self, credential):
        if not isinstance(credential, PendingConnection):
            raise TypeError('Expected a pending connection')
        with self._lock:
            now = time.monotonic()
            self._prune_expired(now)
            if len(self._entries) >= _MAX_PENDING_CONNECTIONS:
                raise ValueError('Too many pending connections')
            reference = secrets.token_urlsafe(24)
            while reference in self._entries:
                reference = secrets.token_urlsafe(24)
            self._sequence += 1
            self._entries[reference] = _PendingEntry(
                expires_at=now + self._lifetime,
                credential=credential,
                sequence=self._sequence,
            )
        return reference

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
            now = time.monotonic()
            self._prune_expired(now)
            entry = self._entries.get(reference)
            if entry is None:
                return None
            if entry.button is not None:
                if local_replay and type(update_id) is int and update_id >= 0 and entry.update_id == update_id:
                    return entry.button
                return None
            button = 'c_' + secrets.token_urlsafe(24)
            entry.button = button
            entry.update_id = update_id if type(update_id) is int and update_id >= 0 else None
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
            now = time.monotonic()
            self._prune_expired(now)
            key = next((key for key, value in self._entries.items() if value.button == reference), None)
            entry = self._entries.pop(key, None)
            if entry is None:
                return None
            return entry.credential, entry.sequence

    def mark_confirmed(self, sequence):
        with self._lock:
            self._confirmed_sequence = max(self._confirmed_sequence, sequence)
            self._prune_expired(time.monotonic())


class ConfirmedConnections:
    def __init__(self, dsn, encryption_key, allowed_user_id, *, shared=None):
        if shared is None and (not isinstance(dsn, str) or not dsn):
            raise ValueError('Database connection is required')
        if type(allowed_user_id) is not int or allowed_user_id <= 0:
            raise ValueError('A positive Telegram user ID is required')
        self._db = shared if shared is not None else SharedConnection(dsn)
        self._cipher = Fernet(encryption_key)
        self._allowed_user_id = allowed_user_id

    @property
    def allowed_user_id(self):
        return self._allowed_user_id

    def _check_user(self, user_id):
        if type(user_id) is not int or user_id != self._allowed_user_id:
            raise PermissionError('User is not allowed')

    def save(self, user_id, credential):
        self._check_user(user_id)
        ciphertext = self._encrypt(user_id, credential)
        self._db.run(lambda conn: conn.execute(
            'INSERT INTO grocer_confirmed_connections (telegram_user_id, encrypted_payload) VALUES (%s, %s) '
            'ON CONFLICT (telegram_user_id) DO UPDATE SET encrypted_payload = EXCLUDED.encrypted_payload',
            (user_id, ciphertext),
        ))

    def _encrypt(self, user_id, credential):
        if not isinstance(credential, PendingConnection):
            raise TypeError('Expected a confirmed connection')
        payload = json.dumps({'user_id': user_id, 'access_token': credential.access_token,
                              'refresh_token': credential.refresh_token, 'expires_at': credential.expires_at,
                              'refresh_uncertain': credential.refresh_uncertain}).encode('utf-8')
        return self._cipher.encrypt(payload)

    def load(self, user_id):
        snapshot = self.snapshot(user_id)
        if snapshot is None:
            return None
        return self.load_snapshot(user_id, snapshot)

    def load_snapshot(self, user_id, snapshot):
        self._check_user(user_id)
        payload = json.loads(self._cipher.decrypt(snapshot))
        if type(payload.get('user_id')) is not int or payload['user_id'] != user_id:
            raise ValueError('Stored connection does not match user')
        return PendingConnection(access_token=payload['access_token'], refresh_token=payload['refresh_token'],
                                 expires_at=payload.get('expires_at'), refresh_uncertain=payload.get('refresh_uncertain', False))

    def snapshot(self, user_id):
        self._check_user(user_id)
        row = self._db.run(
            lambda conn: conn.execute(
                'SELECT encrypted_payload FROM grocer_confirmed_connections WHERE telegram_user_id = %s',
                (user_id,),
            ).fetchone(),
            retry_read=True,
        )
        return None if row is None else bytes(row[0])

    def delete_if_current(self, user_id, snapshot):
        self._check_user(user_id)
        if not isinstance(snapshot, bytes) or not snapshot:
            raise ValueError('Invalid connection snapshot')
        row = self._db.run(lambda conn: conn.execute(
            'DELETE FROM grocer_confirmed_connections WHERE telegram_user_id = %s AND encrypted_payload = %s RETURNING telegram_user_id',
            (user_id, snapshot),
        ).fetchone())
        return row is not None

    def replace_if_current(self, user_id, snapshot, credential):
        self._check_user(user_id)
        if not isinstance(snapshot, bytes) or not snapshot:
            raise ValueError('Invalid connection snapshot')
        ciphertext = self._encrypt(user_id, credential)
        row = self._db.run(lambda conn: conn.execute(
            'UPDATE grocer_confirmed_connections SET encrypted_payload = %s WHERE telegram_user_id = %s AND encrypted_payload = %s RETURNING telegram_user_id',
            (ciphertext, user_id, snapshot),
        ).fetchone())
        return ciphertext if row is not None else None
