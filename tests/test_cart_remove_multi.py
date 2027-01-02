from tests.cart_fakes import (
    install_cart_boundary,
    make_cart_client,
    make_cart_item,
    post_callback,
    post_text,
)


def _multi_remove_groq(items):
    return {
        'intent': 'cart_remove',
        'query': None,
        'quantity': None,
        'prompt': None,
        'items': items,
    }


def test_multi_remove_batches_full_and_partial_and_preserves_other_items(local_test_dsn, monkeypatch):
    milk = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 3, 210)
    bread = make_cart_item('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 1, 45)
    curd = make_cart_item('spin-curd', 'sku-curd', 'Curd', '400 g', 1, 35)
    after_cart = {
        'items': [
            make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 2, 140),
            curd,
        ],
        'billBreakdown': {'lineItems': [], 'toPay': {'label': 'To Pay', 'value': '₹175'}},
    }
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'milk', 'quantity': 1},
            {'query': 'bread', 'quantity': None},
        ]),
        cart_sequence=[{'items': [milk, bread, curd]}, after_cart],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    body = post_text(client, 'remove 1 milk and bread').json()

    assert 'reply_markup' not in body
    assert 'Removed Amul Taaza Milk (1 L) × 1.' in body['text']
    assert 'Removed Brown Bread (400 g) × 1.' in body['text']
    assert 'To Pay: ₹175' in body['text']
    update_calls = [args for name, args in calls if name == 'update_cart']
    assert update_calls == [{'items': [
        {'spinId': 'spin-milk', 'quantity': 2, 'skuId': 'sku-milk'},
        {'spinId': 'spin-curd', 'quantity': 1, 'skuId': 'sku-curd'},
    ]}]


def test_multi_remove_all_items_sends_empty_list(local_test_dsn, monkeypatch):
    milk = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 1, 70)
    bread = make_cart_item('spin-bread', 'sku-bread', 'Brown Bread', '400 g', 1, 45)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'milk', 'quantity': None},
            {'query': 'bread', 'quantity': None},
        ]),
        cart_sequence=[{'items': [milk, bread]}, {'items': []}],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    body = post_text(client, 'remove milk and bread').json()

    assert 'Your Swiggy cart is empty.' in body['text']
    assert [args for name, args in calls if name == 'update_cart'] == [{'items': []}]


def test_multi_remove_partial_missing_and_ambiguous_with_independent_buttons(local_test_dsn, monkeypatch):
    milk1 = make_cart_item('spin-m1', 'sku-m1', 'Amul Gold Milk', '500 ml', 1, 35)
    milk2 = make_cart_item('spin-m2', 'sku-m2', 'Amul Taaza Milk', '1 L', 1, 70)
    bread1 = make_cart_item('spin-b1', 'sku-b1', 'White Bread', '400 g', 1, 40)
    bread2 = make_cart_item('spin-b2', 'sku-b2', 'Brown Bread', '400 g', 1, 50)
    eggs = make_cart_item('spin-eggs', 'sku-eggs', 'Farm Eggs', '6 pcs', 1, 60)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'eggs', 'quantity': None},
            {'query': 'milk', 'quantity': None},
            {'query': 'butter', 'quantity': None},
        ]),
        cart_sequence=[
            {'items': [milk1, milk2, bread1, bread2, eggs]},
            {'items': [milk1, milk2, bread1, bread2]},
            {'items': [milk1, milk2, bread1, bread2]},
            {'items': [milk2, bread1, bread2]},
        ],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    body = post_text(client, 'remove eggs, milk, and butter').json()

    assert 'Removed Farm Eggs (6 pcs) × 1.' in body['text']
    assert 'Could not find "butter" in your cart.' in body['text']
    assert 'Please pick which "milk" to remove below.' in body['text']
    rows = body['reply_markup']['inline_keyboard']
    assert len(rows) == 2
    assert rows[0][0]['callback_data'].startswith('cr_')
    assert rows[0][0]['text'] == '1. Amul Gold Milk'

    tap = post_callback(client, rows[0][0]['callback_data'], update_id=5001, callback_id='cb-rm').json()
    assert 'Removed Amul Gold Milk (500 ml) × 1.' in tap['text']
    assert len([args for name, args in calls if name == 'update_cart']) == 2


def test_multi_remove_two_ambiguous_groups_stay_independent(local_test_dsn, monkeypatch):
    milk1 = make_cart_item('spin-m1', 'sku-m1', 'Amul Gold Milk', '500 ml', 1, 35)
    milk2 = make_cart_item('spin-m2', 'sku-m2', 'Amul Taaza Milk', '1 L', 1, 70)
    bread1 = make_cart_item('spin-b1', 'sku-b1', 'White Bread', '400 g', 1, 40)
    bread2 = make_cart_item('spin-b2', 'sku-b2', 'Brown Bread', '400 g', 1, 50)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'milk', 'quantity': None},
            {'query': 'bread', 'quantity': None},
        ]),
        cart_sequence=[
            {'items': [milk1, milk2, bread1, bread2]},
            {'items': [milk1, milk2, bread1, bread2]},
            {'items': [milk2, bread1, bread2]},
            {'items': [milk2, bread1, bread2]},
            {'items': [milk2, bread1]},
        ],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    body = post_text(client, 'remove milk and bread').json()

    assert [name for name, _ in calls if name == 'update_cart'] == []
    rows = body['reply_markup']['inline_keyboard']
    assert len(rows) == 4
    tap_milk = post_callback(client, rows[0][0]['callback_data'], update_id=5010, callback_id='cb-m').json()
    assert 'Removed Amul Gold Milk (500 ml) × 1.' in tap_milk['text']

    replay_milk = post_callback(client, rows[1][0]['callback_data'], update_id=5011, callback_id='cb-m2').json()
    assert 'expired' in replay_milk['text'].lower()

    tap_bread = post_callback(client, rows[3][0]['callback_data'], update_id=5012, callback_id='cb-b').json()
    assert 'Removed Brown Bread (400 g) × 1.' in tap_bread['text']
    assert [args for name, args in calls if name == 'update_cart'][-1] == {'items': [
        {'spinId': 'spin-m2', 'quantity': 1, 'skuId': 'sku-m2'},
        {'spinId': 'spin-b1', 'quantity': 1, 'skuId': 'sku-b1'},
    ]}


def test_multi_remove_sums_duplicate_target_quantities(local_test_dsn, monkeypatch):
    milk = make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 4, 280)
    after = {'items': [make_cart_item('spin-milk', 'sku-milk', 'Amul Taaza Milk', '1 L', 2, 140)]}
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'milk', 'quantity': 1},
            {'query': 'amul milk', 'quantity': 1},
        ]),
        cart_sequence=[{'items': [milk]}, after],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    body = post_text(client, 'remove 1 milk and 1 amul milk').json()

    assert 'Removed Amul Taaza Milk (1 L) × 2.' in body['text']
    assert [args for name, args in calls if name == 'update_cart'] == [{'items': [
        {'spinId': 'spin-milk', 'quantity': 2, 'skuId': 'sku-milk'},
    ]}]


def test_multi_remove_empty_cart_and_missing_identifier_write_nothing(local_test_dsn, monkeypatch):
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'milk', 'quantity': None},
            {'query': 'bread', 'quantity': None},
        ]),
        cart_sequence=[{'items': []}],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    assert 'empty' in post_text(client, 'remove milk and bread').json()['text'].lower()
    assert [name for name, _ in calls if name == 'update_cart'] == []

    calls2 = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'milk', 'quantity': None},
            {'query': 'bread', 'quantity': None},
        ]),
        cart_sequence=[{'items': [{'itemName': 'Bad Item', 'quantity': 1}]}],
        forbid_search=True,
    )
    assert 'Could not read your cart safely' in post_text(client, 'remove milk and bread', update_id=5020).json()['text']
    assert [name for name, _ in calls2 if name == 'update_cart'] == []


def test_multi_remove_uncertain_write_omits_buttons_and_never_retries(local_test_dsn, monkeypatch):
    milk1 = make_cart_item('spin-m1', 'sku-m1', 'Amul Gold Milk', '500 ml', 1, 35)
    milk2 = make_cart_item('spin-m2', 'sku-m2', 'Amul Taaza Milk', '1 L', 1, 70)
    eggs = make_cart_item('spin-eggs', 'sku-eggs', 'Farm Eggs', '6 pcs', 1, 60)

    def fail_write(_args, _rid):
        raise TimeoutError('lost response')

    calls = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'eggs', 'quantity': None},
            {'query': 'milk', 'quantity': None},
        ]),
        cart_sequence=[{'items': [milk1, milk2, eggs]}],
        on_update=fail_write,
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    body = post_text(client, 'remove eggs and milk').json()

    assert 'could not confirm' in body['text'].lower()
    assert 'reply_markup' not in body
    assert len([name for name, _ in calls if name == 'update_cart']) == 1


def test_multi_remove_silent_drop_and_ambiguous_labels(local_test_dsn, monkeypatch):
    milk1 = make_cart_item('spin-m1', 'sku-m1', 'Amul Gold Milk', '500 ml', 1, 35)
    milk2 = make_cart_item('spin-m2', 'sku-m2', 'Amul Taaza Milk', '1 L', 1, 70)
    eggs = make_cart_item('spin-eggs', 'sku-eggs', 'Farm Eggs', '6 pcs', 1, 60)
    calls = install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'eggs', 'quantity': None},
            {'query': 'milk', 'quantity': None},
        ]),
        cart_sequence=[{'items': [milk1, milk2, eggs]}, {'items': [milk1, milk2, eggs]}],
        forbid_search=True,
    )
    client, _ = make_cart_client(local_test_dsn)
    body = post_text(client, 'remove eggs and milk', update_id=5030).json()
    assert 'unconfirmed change' in body['text'].lower()
    assert 'Removed Farm Eggs' not in body['text']
    assert 'reply_markup' not in body
    assert len([name for name, _ in calls if name == 'update_cart']) == 1

    # Ambiguous groups include query name labels.
    curd = make_cart_item('spin-curd', 'sku-curd', 'Amul Curd', '400 g', 1, 35)
    install_cart_boundary(
        monkeypatch,
        groq_obj=_multi_remove_groq([
            {'query': 'milk', 'quantity': None},
            {'query': 'curd', 'quantity': None},
        ]),
        cart_sequence=[{'items': [milk1, milk2, curd]}, {'items': [milk1, milk2]}],
        forbid_search=True,
    )
    body2 = post_text(client, 'remove milk and curd', update_id=5031).json()
    assert 'Options for "milk":' in body2['text']
