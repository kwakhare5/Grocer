"""Durable update claims; callers must commit a send marker before sending."""

import psycopg


class TelegramInbox:
    def __init__(self, dsn):
        if not isinstance(dsn, str) or not dsn:
            raise ValueError('Database connection is required')
        self._dsn = dsn

    @staticmethod
    def _validate(update_id):
        if type(update_id) is not int or not 0 <= update_id <= 9223372036854775807:
            raise ValueError('Invalid update ID')

    def claim(self, update_id):
        self._validate(update_id)
        with psycopg.connect(self._dsn, connect_timeout=3, options='-c statement_timeout=5000') as connection:
            row = connection.execute(
                "INSERT INTO grocer_telegram_inbox (update_id, state) VALUES (%s, 'claimed') "
                'ON CONFLICT DO NOTHING RETURNING update_id', (update_id,)
            ).fetchone()
        return row is not None

    def _transition(self, update_id, old, new):
        self._validate(update_id)
        with psycopg.connect(self._dsn, connect_timeout=3, options='-c statement_timeout=5000') as connection:
            row = connection.execute(
                'UPDATE grocer_telegram_inbox SET state = %s WHERE update_id = %s AND state = %s RETURNING update_id',
                (new, update_id, old)
            ).fetchone()
        return row is not None

    def begin_send(self, update_id):
        return self._transition(update_id, 'claimed', 'sending')

    def mark_sent(self, update_id):
        return self._transition(update_id, 'sending', 'sent')
