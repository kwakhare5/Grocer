"""Read-only shopping flows: saved addresses and in-memory Active Address."""

import secrets
import time
from urllib.error import URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.instamart_client import SwiggyRateLimitError
from app.instamart_results import (
    SwiggyToolError,
    address_choices,
    format_orders,
    select_address,
)
from app.shopping_session import ChoiceExpired, ReconnectRequired, rate_limit_message

_READ_ERRORS = (SwiggyToolError, URLError, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError, RuntimeError)


def _format_address_button(address_entry, fallback_label):
    if isinstance(address_entry, dict):
        tag = address_entry.get('addressTag') or address_entry.get('addressCategory')
        if isinstance(tag, str) and tag.strip():
            combined = f'{tag.strip()}: {fallback_label}'
            return combined[:60]
    return fallback_label[:60]


def _raw_address_map(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    addresses = data.get('addresses') if isinstance(data, dict) else None
    if not isinstance(addresses, list):
        return {}
    return {
        entry['id']: entry
        for entry in addresses
        if isinstance(entry, dict) and isinstance(entry.get('id'), str)
    }


class MoreActionsMixin:
    def clear_active_address(self):
        with self._lock:
            self._active_address_id = None

    def _resolve_address(self, addresses_envelope):
        choices = address_choices(addresses_envelope)
        valid_ids = {choice[0] for choice in choices}
        with self._lock:
            active_id = self._active_address_id
            if active_id is not None:
                if active_id in valid_ids:
                    return active_id
                self._active_address_id = None
        return select_address(addresses_envelope)

    def list_addresses(self):
        try:
            snapshot, addresses = self._call('get_addresses', {}, with_snapshot=True)
            choices = address_choices(addresses)
        except ChoiceExpired:
            return 'Connection changed. Please try again.', None
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.', None
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc), None
        except _READ_ERRORS:
            return 'Could not load your saved addresses right now. Please try again.', None

        if not choices:
            return 'No saved delivery addresses found. Add one in the Swiggy app first.', None

        raw_by_id = _raw_address_map(addresses)
        with self._lock:
            active_id = self._active_address_id

        entries = {}
        buttons = []
        expiry = time.monotonic() + 600
        for address_id, label in choices:
            key = 'sa_' + secrets.token_urlsafe(16)
            button_label = _format_address_button(raw_by_id.get(address_id), label)
            if address_id == active_id:
                button_label = f'✓ {button_label}'[:60]
            entries[key] = ('select_address', expiry, address_id, label[:80], snapshot)
            buttons.append([{'text': button_label, 'callback_data': key}])
        try:
            self._store_cart_choices(entries)
        except (OSError, RuntimeError):
            return 'Could not prepare address options right now. Please try again.', None

        return (
            (
                'Choose an active delivery address for this chat '
                '(your Swiggy default and cart will not be changed):'
            ),
            {'inline_keyboard': buttons},
        )

    def _select_active_address(self, address_id, label, snapshot):
        try:
            current = self._store.snapshot(self._store.allowed_user_id)
        except (psycopg.Error, ValueError):
            return 'Could not verify your connection. Please try again.'
        if current is None:
            return 'Please sign in to Swiggy again.'
        if current != snapshot:
            return 'That choice expired. Please try again.'
        with self._lock:
            self._active_address_id = address_id
        return (
            f'Active delivery address set to: {label}.\n'
            'I will use this for searches and cart adds in this chat until you switch, '
            'disconnect, or the server restarts. Your Swiggy default and cart were not changed.'
        )

    def order_history(self):
        try:
            result = self._call('get_orders', {'count': 3})
            return format_orders(result, limit=3)
        except ChoiceExpired:
            return 'Connection changed. Please try again.'
        except ReconnectRequired:
            return 'Please sign in to Swiggy again.'
        except SwiggyRateLimitError as exc:
            return rate_limit_message(exc)
        except _READ_ERRORS:
            return 'Could not load your order history right now. Please try again.'
