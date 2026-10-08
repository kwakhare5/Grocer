import json

from app.conversation import Interpretation, parse_interpretation
from app.pending_connection import PendingConnection
from tests.cart_fakes import (
    install_cart_boundary,
    make_cart_client,
    make_cart_item,
    post_callback,
    post_text,
)


def test_parse_cart_clear_rejects_extra_fields():
    assert parse_interpretation(json.dumps({
        'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('cart_clear')
    assert parse_interpretation(json.dumps({
        'intent': 'cart_clear', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')
    assert parse_interpretation(json.dumps({
        'intent': 'cart_clear', 'query': None, 'quantity': 1, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')
    assert parse_interpretation(json.dumps({
        'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': 'sure?', 'items': None,
    })) == Interpretation('provider_error')


def test_clear_empty_cart_writes_nothing_and_shows_no_button(local_test_dsn, monkeypatch):
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[{'items': []}],
        tools=['get_cart', 'update_cart', 'clear_cart'],
    )
    client, _ = make_cart_client(local_test_dsn)
    resp = post_text(client, 'clear cart', update_id=7101)
    assert resp.json()['text'] == 'Your Swiggy cart is empty.'
    assert 'reply_markup' not in resp.json()
    assert [name for name, _ in calls if name == 'clear_cart'] == []


def test_clear_requires_fresh_button_tap_and_rejects_wrong_user_replay_and_stale_snapshot(local_test_dsn, monkeypatch):
    non_empty = {'items': [
        make_cart_item('spin-1', 'sku-spin-1', 'Amul Milk', '1 L', 1, 70),
        make_cart_item('spin-2', 'sku-spin-2', 'Bread', '400 g', 1, 45),
    ]}
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[non_empty, {'items': []}],
        tools=['get_cart', 'update_cart', 'clear_cart'],
    )
    client, store = make_cart_client(local_test_dsn)

    req = post_text(client, 'clear my cart', update_id=7201)
    body = req.json()
    assert 'Clear all 2 items' in body['text']
    button = body['reply_markup']['inline_keyboard'][0][0]
    assert button['callback_data'].startswith('cc_')
    assert button['text'] == 'Clear cart'
    assert [name for name, _ in calls if name == 'clear_cart'] == []

    wrong = post_callback(client, button['callback_data'], update_id=7202, user_id=999, callback_id='cb-c')
    assert wrong.status_code == 200
    assert [name for name, _ in calls if name == 'clear_cart'] == []

    tap = post_callback(client, button['callback_data'], update_id=7203, user_id=42, callback_id='cb-c')
    assert tap.json()['method'] == 'sendMessage'
    assert tap.json()['text'] == 'Cart cleared.\n\nYour Swiggy cart is empty.'
    assert [name for name, _ in calls if name == 'clear_cart'] == ['clear_cart']

    replay = post_callback(client, button['callback_data'], update_id=7204, user_id=42, callback_id='cb-c')
    assert 'expired' in replay.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'clear_cart']) == 1

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[non_empty],
        tools=['get_cart', 'update_cart', 'clear_cart'],
    )
    req2 = post_text(client, 'empty cart', update_id=7205)
    key2 = req2.json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    store.save(42, PendingConnection('tok-new', None, expires_at=2000000000))
    stale = post_callback(client, key2, update_id=7206, user_id=42, callback_id='cb-c')
    assert 'connection changed' in stale.json()['text'].lower()
    assert [name for name, _ in calls if name == 'clear_cart'] == []


def test_clear_uncertain_write_and_non_empty_reread_are_honest(local_test_dsn, monkeypatch):
    non_empty = {'items': [make_cart_item('spin-1', 'sku-spin-1', 'Amul Milk', '1 L', 1, 70)]}
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[non_empty, non_empty],
        tools=['get_cart', 'update_cart', 'clear_cart'],
    )
    client, _ = make_cart_client(local_test_dsn)
    req = post_text(client, 'clear cart', update_id=7301)
    key = req.json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    tap = post_callback(client, key, update_id=7302, user_id=42, callback_id='cb-c')
    assert 'not empty yet' in tap.json()['text'].lower()
    assert [name for name, _ in calls if name == 'clear_cart'] == ['clear_cart']

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_clear', 'query': None, 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[non_empty, TimeoutError('slow cart read')],
        tools=['get_cart', 'update_cart', 'clear_cart'],
    )
    req2 = post_text(client, 'clear cart', update_id=7303)
    key2 = req2.json()['reply_markup']['inline_keyboard'][0][0]['callback_data']
    tap2 = post_callback(client, key2, update_id=7304, user_id=42, callback_id='cb-c')
    assert 'could not re-read your cart' in tap2.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'clear_cart']) == 1


def test_text_yes_never_calls_clear_cart(local_test_dsn, monkeypatch):
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'clarify', 'query': None, 'quantity': None, 'prompt': 'What would you like me to do?', 'items': None},
        cart_sequence=[{'items': [make_cart_item('spin-1', 'sku-spin-1', 'Amul Milk', '1 L', 1, 70)]}],
        tools=['get_cart', 'update_cart', 'clear_cart'],
    )
    client, _ = make_cart_client(local_test_dsn)
    resp = post_text(client, 'yes', update_id=7401)
    assert resp.status_code == 200
    assert calls == []
