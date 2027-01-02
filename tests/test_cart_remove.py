import json

from app.conversation import Interpretation, parse_interpretation
from tests.cart_fakes import (
    install_cart_boundary,
    make_cart_client,
    make_cart_item,
    post_callback,
    post_text,
)


def _cart(items, *, to_pay='₹100'):
    if not items:
        return {'items': []}
    return {
        'items': items,
        'billBreakdown': {
            'lineItems': [{'label': 'Item Total', 'value': to_pay, 'note': ''}],
            'toPay': {'label': 'To Pay', 'value': to_pay},
        },
    }


def test_parse_cart_remove_validation():
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None,
    })) == Interpretation('cart_remove', query='milk', quantity=None)
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': 2, 'prompt': None, 'items': None,
    })) == Interpretation('cart_remove', query='milk', quantity=2)
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': 0, 'prompt': None, 'items': None,
    })).kind == 'clarify'
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': 1.5, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')
    assert parse_interpretation(json.dumps({
        'intent': 'cart_remove', 'query': 'milk', 'quantity': True, 'prompt': None, 'items': None,
    })) == Interpretation('provider_error')


def test_remove_partial_and_full_line_preserve_other_items(local_test_dsn, monkeypatch):
    bread = make_cart_item('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 1, 45)
    milk3 = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 3, 210)
    milk2 = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 2, 140)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': 1, 'prompt': None, 'items': None},
        cart_sequence=[_cart([bread, milk3]), _cart([bread, milk2], to_pay='₹185')],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    r1 = post_text(client, 'remove 1 milk', update_id=6101)
    assert r1.json()['text'].startswith('Removed Amul Taaza Milk (1 L) × 1.\n\n🛒 <b>Your Swiggy cart:</b>')
    assert 'Amul Taaza Milk (1 L) × 2 — ₹140' in r1.json()['text']
    assert [args for name, args in calls if name == 'update_cart'] == [{
        'items': [
            {'spinId': 'spin-bread', 'skuId': 'sku-bread', 'quantity': 1},
            {'spinId': 'spin-milk', 'skuId': 'sku-milk', 'quantity': 2},
        ],
    }]

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': 5, 'prompt': None, 'items': None},
        cart_sequence=[_cart([bread, milk2]), _cart([bread], to_pay='₹45')],
        forbid_search=True,
    )
    r2 = post_text(client, 'remove 5 milk', update_id=6102)
    assert r2.json()['text'].startswith('Removed Amul Taaza Milk (1 L) × 2.')
    assert [args for name, args in calls if name == 'update_cart'] == [{
        'items': [{'spinId': 'spin-bread', 'skuId': 'sku-bread', 'quantity': 1}],
    }]


def test_remove_last_item_sends_empty_items_and_rereads_empty_cart(local_test_dsn, monkeypatch):
    milk = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 1, 70)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[_cart([milk]), _cart([])],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    resp = post_text(client, 'remove milk', update_id=6201)
    assert resp.json()['text'] == 'Removed Amul Taaza Milk (1 L) × 1.\n\nYour Swiggy cart is empty.'
    assert [args for name, args in calls if name == 'update_cart'] == [{'items': []}]


def test_remove_missing_item_or_empty_cart_writes_nothing(local_test_dsn, monkeypatch):
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'butter', 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[_cart([])],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    r1 = post_text(client, 'remove butter', update_id=6301)
    assert 'cart is empty' in r1.json()['text'].lower()
    assert [name for name, _ in calls if name == 'update_cart'] == []

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'butter', 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[_cart([make_cart_item('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 1, 45)])],
        forbid_search=True,
    )
    r2 = post_text(client, 'remove butter', update_id=6302)
    assert 'Could not find "butter"' in r2.json()['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []


def test_remove_ambiguous_items_shows_cr_buttons_and_rechecks_cart(local_test_dsn, monkeypatch):
    m1 = make_cart_item('spin-m1', 'sku-m1', 'Amul Taaza Milk', '500 ml', 1, 28)
    m2 = make_cart_item('spin-m2', 'sku-m2', 'Amul Gold Milk', '1 L', 2, 144)
    m3 = make_cart_item('spin-m3', 'sku-m3', 'Nandini Milk', '500 ml', 1, 25)
    m4 = make_cart_item('spin-m4', 'sku-m4', 'Mother Dairy Milk', '1 L', 1, 60)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[_cart([m1, m2, m3, m4]), _cart([m1, m2, m3, m4]), _cart([m1, m3, m4], to_pay='₹113')],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    first = post_text(client, 'remove milk', update_id=6401)
    buttons = first.json()['reply_markup']['inline_keyboard']
    assert len(buttons) == 3
    assert all(row[0]['callback_data'].startswith('cr_') for row in buttons)
    assert [name for name, _ in calls if name == 'update_cart'] == []

    wrong = post_callback(client, buttons[1][0]['callback_data'], update_id=6402, user_id=999, callback_id='cb-r')
    assert wrong.status_code == 200
    assert [name for name, _ in calls if name == 'update_cart'] == []

    tap = post_callback(client, buttons[1][0]['callback_data'], update_id=6403, user_id=42, callback_id='cb-r')
    assert tap.json()['method'] == 'sendMessage'
    assert tap.json()['text'].startswith('Removed Amul Gold Milk (1 L) × 2.')
    assert [args for name, args in calls if name == 'update_cart'] == [{
        'items': [
            {'spinId': 'spin-m1', 'skuId': 'sku-m1', 'quantity': 1},
            {'spinId': 'spin-m3', 'skuId': 'sku-m3', 'quantity': 1},
            {'spinId': 'spin-m4', 'skuId': 'sku-m4', 'quantity': 1},
        ],
    }]

    replay = post_callback(client, buttons[1][0]['callback_data'], update_id=6404, user_id=42, callback_id='cb-r')
    assert 'expired' in replay.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_remove_uncertain_write_and_incomplete_other_item(local_test_dsn, monkeypatch):
    milk = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 1, 70)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[_cart([milk, {'itemName': 'Bad Item', 'quantity': 1}])],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    r1 = post_text(client, 'remove milk', update_id=6501)
    assert 'Nothing was changed' in r1.json()['text']
    assert [name for name, _ in calls if name == 'update_cart'] == []

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[_cart([milk]), TimeoutError('post-write timeout')],
        forbid_search=True,
    )
    r2 = post_text(client, 'remove milk', update_id=6502)
    assert 'could not re-read your cart' in r2.json()['text'].lower()
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_remove_silent_drop_reports_unconfirmed_change(local_test_dsn, monkeypatch):
    milk = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 1, 70)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj={'intent': 'cart_remove', 'query': 'milk', 'quantity': None, 'prompt': None, 'items': None},
        cart_sequence=[_cart([milk]), _cart([milk])],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    resp = post_text(client, 'remove milk', update_id=6601).json()
    assert 'unconfirmed change' in resp['text'].lower()
    assert not resp['text'].startswith('Removed ')
    assert 'reply_markup' not in resp
    assert len([name for name, _ in calls if name == 'update_cart']) == 1
