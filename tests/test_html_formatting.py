import io
import json

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

import app.instamart_client as client_module
from app.confirmed_connections import ConfirmedConnections
from app.conversation import GroqInterpreter
from app.pending_connection import PendingConnection, PendingConnections
from app.telegram_webhook import create_app, format_telegram_html
from tests.cart_fakes import post_callback, post_text, swiggy_result


def test_format_telegram_html_escapes_special_chars_and_bolds_headers():
    raw = 'Your Swiggy cart:\n- Cookies & Cream <500g> × 1 — ₹99\n\nItem Total: ₹99\nTo Pay: ₹99'
    formatted = format_telegram_html(raw)
    assert formatted == (
        '🛒 <b>Your Swiggy cart:</b>\n'
        '• Cookies &amp; Cream &lt;500g&gt; × 1 — ₹99\n'
        '─────────────\n'
        'Item Total: ₹99\n'
        '<b>To Pay: ₹99</b>'
    )
    assert format_telegram_html("Choose delivery address:\n(Doesn't change your Swiggy default.)").startswith(
        '📍 <b>Choose delivery address:</b>'
    )
    assert format_telegram_html('Recent orders (2):\n1. DELIVERED').startswith('📦 <b>Recent orders (2):</b>')
    review_html = format_telegram_html(
        'Checkout review:\n- Milk × 1 — ₹50\n\nTo Pay: ₹50\n\nDelivery address: Home\nPayment: Chosen at real checkout'
    )
    assert '🧾 <b>Checkout review:</b>' in review_html
    assert '<b>To Pay: ₹50</b>' in review_html
    assert '─────────────\nDelivery address: Home' in review_html


def test_send_message_uses_html_mode_and_callback_popup_does_not(local_test_dsn, monkeypatch):
    def fake_open(_self, request, timeout):
        payload = json.loads(request.data.decode('utf-8'))
        method = payload['method']
        if method == 'notifications/initialized':
            resp = io.BytesIO(b'')
            resp.status = 202
            return resp
        if method == 'initialize':
            return swiggy_result({'protocolVersion': '2025-03-26'}, payload['id'])
        if method == 'tools/list':
            return swiggy_result({'tools': [{'name': 'get_cart'}]}, payload['id'])
        return swiggy_result({'structuredContent': {
            'items': [{'itemName': 'Cookies & Cream <Lite>', 'itemVariant': '500 g', 'quantity': 1, 'discountedFinalPrice': 99}],
            'billBreakdown': {'lineItems': [{'label': 'Item Total', 'value': '₹99'}], 'toPay': {'label': 'To Pay', 'value': '₹99'}},
        }}, payload['id'])

    from tests.http_fakes import patch_https_pool

    patch_https_pool(monkeypatch, fake_open)
    monkeypatch.setattr(client_module, '_LAST_CALL', 0.0)
    monkeypatch.setattr(client_module.time, 'sleep', lambda _d: None)

    user_id = 42
    store = ConfirmedConnections(local_test_dsn, Fernet.generate_key(), user_id)
    store.save(user_id, PendingConnection('tok', 'ref', expires_at=2000000000))
    client = TestClient(create_app('secret', PendingConnections(user_id), store, interpreter=GroqInterpreter('gsk_synthetic')))

    cart_reply = post_text(client, 'cart', update_id=9201).json()
    assert cart_reply['parse_mode'] == 'HTML'
    assert '<b>Your Swiggy cart:</b>' in cart_reply['text']
    assert 'Cookies &amp; Cream &lt;Lite&gt;' in cart_reply['text']
    assert '<b>To Pay: ₹99</b>' in cart_reply['text']

    disc_req = post_text(client, '/disconnect', update_id=9202).json()
    disc_key = disc_req['reply_markup']['inline_keyboard'][0][0]['callback_data']
    popup = post_callback(client, disc_key, update_id=9203, callback_id='cb-d').json()
    assert popup['method'] == 'answerCallbackQuery'
    assert 'parse_mode' not in popup
