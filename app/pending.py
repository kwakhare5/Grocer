import hashlib
import hmac
import json

import psycopg
from cryptography.fernet import Fernet, InvalidToken


class PendingStore:
    def __init__(self, database_url: str, encryption_key: bytes):
        self.database_url = database_url
        self.cipher = Fernet(encryption_key)
        self.sender_key = hmac.digest(encryption_key, b'grocer-whatsapp-sender', 'sha256')

    def save(self, session: str, reference: str, credentials: dict, expiry: float) -> None:
        payload = json.dumps({"reference": reference, "credentials": credentials})
        encrypted = self.cipher.encrypt(payload.encode("utf-8"))
        with psycopg.connect(self.database_url) as conn:
            conn.execute(
                "INSERT INTO pending_credentials (session_hash, encrypted_payload, expires_at, reference_hash) "
                "VALUES (%s, %s, %s, %s)",
                (hashlib.sha256(session.encode()).digest(), encrypted, expiry,
                 hashlib.sha256(reference.encode()).digest()),
            )

    def reference(self, session: str, now: float) -> str | None:
        with psycopg.connect(self.database_url) as conn:
            row = conn.execute(
                "SELECT encrypted_payload FROM pending_credentials "
                "WHERE session_hash = %s AND expires_at > %s",
                (hashlib.sha256(session.encode()).digest(), now),
            ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(self.cipher.decrypt(bytes(row[0])))
            reference = payload["reference"]
            return reference if isinstance(reference, str) else None
        except (InvalidToken, ValueError, KeyError, TypeError):
            return None

    def begin_confirmation(self, reference: str, sender: str, button: str, expiry: float,
                           *, message_id: str | None = None) -> bool:
        sender_hash = hmac.digest(self.sender_key, sender.encode(), 'sha256')
        reference_hash = hashlib.sha256(reference.encode()).digest()
        with psycopg.connect(self.database_url) as conn:
            conn.execute('SELECT pg_advisory_xact_lock(%s)', (int.from_bytes(sender_hash[:8], 'big', signed=True),))
            row = conn.execute(
                'SELECT expires_at FROM pending_credentials WHERE reference_hash = %s '
                'AND expires_at > extract(epoch from now()) AND %s > extract(epoch from now()) FOR UPDATE',
                (reference_hash, expiry),
            ).fetchone()
            if row is None:
                return False
            result = conn.execute(
                'INSERT INTO confirmation_messages (message_hash, reference_hash) VALUES (%s, %s) '
                'ON CONFLICT DO NOTHING',
                (hashlib.sha256((message_id or button).encode()).digest(), reference_hash),
            )
            if result.rowcount != 1:
                return False
            conn.execute('DELETE FROM confirmation_buttons WHERE reference_hash = %s OR sender_hash = %s',
                         (reference_hash, sender_hash))
            conn.execute(
                'INSERT INTO confirmation_buttons (button_hash, sender_hash, reference_hash, expires_at) '
                'VALUES (%s, %s, %s, %s)',
                (hashlib.sha256(button.encode()).digest(), sender_hash, reference_hash, min(expiry, row[0])),
            )
            return True

    def confirm(self, sender: str, button: str) -> bool:
        sender_hash = hmac.digest(self.sender_key, sender.encode(), 'sha256')
        button_hash = hashlib.sha256(button.encode()).digest()
        with psycopg.connect(self.database_url) as conn:
            conn.execute('SELECT pg_advisory_xact_lock(%s)', (int.from_bytes(sender_hash[:8], 'big', signed=True),))
            button_row = conn.execute(
                'SELECT reference_hash FROM confirmation_buttons '
                'WHERE button_hash = %s AND sender_hash = %s AND expires_at > extract(epoch from now())',
                (button_hash, sender_hash),
            ).fetchone()
            if button_row is None:
                return False
            row = conn.execute(
                'SELECT reference_hash, encrypted_payload FROM pending_credentials '
                'WHERE reference_hash = %s AND expires_at > extract(epoch from now()) FOR UPDATE',
                (button_row[0],),
            ).fetchone()
            current = conn.execute(
                'SELECT button_hash FROM confirmation_buttons WHERE button_hash = %s AND sender_hash = %s '
                'AND reference_hash = %s AND expires_at > extract(epoch from now()) FOR UPDATE',
                (button_hash, sender_hash, button_row[0]),
            ).fetchone()
            if row is None or current is None:
                return False
            try:
                payload = json.loads(self.cipher.decrypt(bytes(row[1])))
                if not isinstance(payload.get('credentials'), dict) or not payload['credentials']:
                    return False
            except (InvalidToken, ValueError, AttributeError, KeyError, TypeError):
                return False
            conn.execute(
                'INSERT INTO linked_credentials (sender_hash, encrypted_payload) VALUES (%s, %s) '
                'ON CONFLICT (sender_hash) DO UPDATE SET encrypted_payload = EXCLUDED.encrypted_payload',
                (sender_hash, row[1]),
            )
            conn.execute('DELETE FROM pending_credentials WHERE reference_hash = %s', (row[0],))
            return True

    def connection(self, sender: str) -> dict | None:
        sender_hash = hmac.digest(self.sender_key, sender.encode(), 'sha256')
        with psycopg.connect(self.database_url) as conn:
            row = conn.execute('SELECT encrypted_payload FROM linked_credentials WHERE sender_hash = %s',
                               (sender_hash,)).fetchone()
        if row is None:
            return None
        try:
            value = json.loads(self.cipher.decrypt(bytes(row[0])))['credentials']
            return value if isinstance(value, dict) else None
        except (InvalidToken, ValueError, KeyError, TypeError):
            return None
