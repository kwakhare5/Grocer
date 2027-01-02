"""Connection snapshot, token refresh, and safe Swiggy tool dispatch."""

import http.client
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from urllib.error import HTTPError, URLError

import psycopg
from cryptography.fernet import InvalidToken

from app.instamart_client import InstamartClient, SwiggyAuthError, SwiggyRateLimitError
from app.instamart_results import SwiggyToolError, format_cart, product_candidates
from app.local_signin import refresh_token

READ_ERRORS = (
    SwiggyToolError,
    URLError,
    http.client.HTTPException,
    OSError,
    TimeoutError,
    psycopg.Error,
    InvalidToken,
    ValueError,
)
READ_ERRORS_WITH_RUNTIME = (*READ_ERRORS, RuntimeError)


class ReconnectRequired(Exception):
    pass


class ChoiceExpired(Exception):
    pass


def rate_limit_message(exc):
    if exc.retry_after is not None:
        unit = 'second' if exc.retry_after == 1 else 'seconds'
        return f'Swiggy is busy right now. Please wait about {exc.retry_after} {unit} and try again.'
    return 'Swiggy is busy right now. Please wait a moment and try again.'


class ShoppingSessionMixin:
    def _connection(self, expected_snapshot=None, *, prefetched_snapshot=None):
        user = self._store.allowed_user_id
        if prefetched_snapshot is not None:
            if expected_snapshot is not None and prefetched_snapshot != expected_snapshot:
                raise ChoiceExpired()
            snapshot = prefetched_snapshot
        else:
            snapshot = self._store.snapshot(user)
        if snapshot is None:
            raise ReconnectRequired()
        if expected_snapshot is not None and snapshot != expected_snapshot:
            raise ChoiceExpired()
        connection = self._store.load_snapshot(user, snapshot)
        if connection.expires_at is None or connection.refresh_uncertain:
            raise ReconnectRequired()
        if connection.expires_at <= time.time() + 60:
            return self._refresh(snapshot, strict=expected_snapshot is not None)
        return snapshot, connection

    def _refresh(self, old_snapshot, *, strict=False):
        with self._refresh_lock:
            user = self._store.allowed_user_id
            snapshot = self._store.snapshot(user)
            if snapshot is None:
                raise ReconnectRequired()
            connection = self._store.load_snapshot(user, snapshot)
            if snapshot != old_snapshot:
                if strict:
                    raise ChoiceExpired()
                if connection.refresh_uncertain or connection.expires_at is None or connection.expires_at <= time.time() + 60:
                    raise ReconnectRequired()
                return snapshot, connection
            if connection.refresh_uncertain or connection.refresh_token is None:
                raise ReconnectRequired()
            try:
                # Mark before contacting Swiggy so a lost response stays blocked after restart.
                marked = self._store.replace_if_current(user, snapshot, replace(connection, refresh_uncertain=True))
                if marked is None:
                    raise ReconnectRequired()
                updated = refresh_token(connection.refresh_token)
                new_snapshot = self._store.replace_if_current(user, marked, updated)
                if new_snapshot is None:
                    raise ReconnectRequired()
                return new_snapshot, updated
            except (URLError, http.client.HTTPException, OSError, TimeoutError, psycopg.Error, ValueError):
                raise ReconnectRequired() from None

    def _call(self, name, args, *, expected_snapshot=None, with_snapshot=False, prefetched_snapshot=None):
        snapshot, connection = self._connection(expected_snapshot, prefetched_snapshot=prefetched_snapshot)

        def check_current():
            if self._store.snapshot(self._store.allowed_user_id) != snapshot:
                raise ChoiceExpired()

        try:
            result = InstamartClient(connection.access_token).call(name, args, before_dispatch=check_current)
            check_current()
            return (snapshot, result) if with_snapshot else result
        except HTTPError as exc:
            if exc.code != 401:
                raise
        except SwiggyAuthError:
            pass
        snapshot, connection = self._refresh(snapshot, strict=expected_snapshot is not None)
        result = InstamartClient(connection.access_token).call(name, args, before_dispatch=check_current)
        check_current()
        return (snapshot, result) if with_snapshot else result

    def _parallel_search_products(self, items, address_id, snapshot, *, limit=3, read_errors=READ_ERRORS):
        def _search_one(item):
            query, qty = item
            try:
                result = self._call(
                    'search_products',
                    {'query': query, 'addressId': address_id},
                    expected_snapshot=snapshot,
                )
                return query, qty, product_candidates(result, limit=limit, query=query), None
            except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, *read_errors) as exc:
                return query, qty, None, exc

        if len(items) == 1:
            outcomes = [_search_one(items[0])]
        else:
            with ThreadPoolExecutor(max_workers=len(items)) as pool:
                outcomes = list(pool.map(_search_one, items))
        for exc_type in (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError):
            for _query, _qty, _candidates, exc in outcomes:
                if isinstance(exc, exc_type):
                    raise exc
        return outcomes

    def _write_call(self, name, args, *, expected_snapshot, on_dispatch):
        snapshot, connection = self._connection(expected_snapshot)

        def check_current():
            if self._store.snapshot(self._store.allowed_user_id) != snapshot:
                raise ChoiceExpired()

        return InstamartClient(connection.access_token).call_cart_write(
            name,
            args,
            before_dispatch=check_current,
            on_dispatch=on_dispatch,
        )

    def _dispatch_and_reread(
        self,
        tool_name,
        args,
        snapshot,
        *,
        unchanged,
        uncertain,
        reread_failed,
        format_cart_reply,
        capture_env=None,
    ):
        dispatched = False

        def mark_dispatched():
            nonlocal dispatched
            dispatched = True

        try:
            self._write_call(tool_name, args, expected_snapshot=snapshot, on_dispatch=mark_dispatched)
        except ChoiceExpired:
            if not dispatched:
                return f'Connection changed. {unchanged} — please try again.'
            return uncertain
        except ReconnectRequired:
            if not dispatched:
                return f'Please sign in to Swiggy again. {unchanged}.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except SwiggyRateLimitError as exc:
            if not dispatched:
                return rate_limit_message(exc)
            return rate_limit_message(exc) + ' Check your cart before trying again.'
        except (SwiggyAuthError, HTTPError) as exc:
            if isinstance(exc, HTTPError) and exc.code not in (401, 403):
                return uncertain
            if not dispatched:
                return f'Please sign in to Swiggy again. {unchanged}.'
            return 'Please sign in to Swiggy again, then check your cart before trying again.'
        except (SwiggyToolError, URLError, http.client.HTTPException, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return uncertain

        try:
            after_env = self._call('get_cart', {}, expected_snapshot=snapshot)
            cart_text = format_cart(after_env)
        except (ChoiceExpired, ReconnectRequired, SwiggyRateLimitError, SwiggyToolError,
                URLError, http.client.HTTPException, OSError, TimeoutError, psycopg.Error, InvalidToken, ValueError):
            return reread_failed
        if capture_env is not None:
            capture_env(after_env)
        return format_cart_reply(cart_text)
