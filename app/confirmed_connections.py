"""Encrypted confirmed connections. Caller must verify the current button tap."""

import json

import psycopg
from cryptography.fernet import Fernet

from app.pending_connection import PendingConnection


class ConfirmedConnections:
    def __init__(self, dsn, encryption_key, allowed_user_id):
        if not isinstance(dsn, str) or not dsn:
            raise ValueError('Database connection is required')
        if type(allowed_user_id) is not int or allowed_user_id <= 0:
            raise ValueError('A positive Telegram user ID is required')
        self._dsn = dsn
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
        with psycopg.connect(self._dsn, connect_timeout=3, options='-c statement_timeout=5000') as connection:
            connection.execute('INSERT INTO grocer_confirmed_connections (telegram_user_id, encrypted_payload) VALUES (%s, %s) ON CONFLICT (telegram_user_id) DO UPDATE SET encrypted_payload = EXCLUDED.encrypted_payload', (user_id, ciphertext))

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
        with psycopg.connect(self._dsn, connect_timeout=3, options='-c statement_timeout=5000') as connection:
            row = connection.execute('SELECT encrypted_payload FROM grocer_confirmed_connections WHERE telegram_user_id = %s', (user_id,)).fetchone()
        return None if row is None else bytes(row[0])

    def delete_if_current(self, user_id, snapshot):
        self._check_user(user_id)
        if not isinstance(snapshot, bytes) or not snapshot:
            raise ValueError('Invalid connection snapshot')
        with psycopg.connect(self._dsn, connect_timeout=3, options='-c statement_timeout=5000') as connection:
            row = connection.execute('DELETE FROM grocer_confirmed_connections WHERE telegram_user_id = %s AND encrypted_payload = %s RETURNING telegram_user_id', (user_id, snapshot)).fetchone()
        return row is not None

    def replace_if_current(self, user_id, snapshot, credential):
        self._check_user(user_id)
        if not isinstance(snapshot, bytes) or not snapshot:
            raise ValueError('Invalid connection snapshot')
        ciphertext = self._encrypt(user_id, credential)
        with psycopg.connect(self._dsn, connect_timeout=3, options='-c statement_timeout=5000') as connection:
            row = connection.execute('UPDATE grocer_confirmed_connections SET encrypted_payload = %s WHERE telegram_user_id = %s AND encrypted_payload = %s RETURNING telegram_user_id', (ciphertext, user_id, snapshot)).fetchone()
        return ciphertext if row is not None else None
