"""Focused behavioral tests for UX formatting, shortcuts, Cancel, and quick-action buttons."""

from app.conversation import match_shortcut
from app.instamart_results import CartCandidate
from app.shopping import _expired_hint, _short_btn_label
from app.telegram_webhook import format_telegram_html


def test_html_headers_and_checkout_divider():
    addr_html = format_telegram_html("Choose delivery address:\n(Doesn't change your Swiggy default.)")
    assert addr_html.startswith('📍 <b>Choose delivery address:</b>')

    orders_html = format_telegram_html('Recent orders (2):\n1. DELIVERED')
    assert orders_html.startswith('📦 <b>Recent orders (2):</b>')

    review_html = format_telegram_html(
        'Checkout review:\n- Milk × 1 — ₹50\n\nTo Pay: ₹50\n\nDelivery address: Home\nPayment: Chosen at real checkout'
    )
    assert '🧾 <b>Checkout review:</b>' in review_html
    assert '<b>To Pay: ₹50</b>' in review_html
    assert '─────────────\nDelivery address: Home' in review_html


def test_new_one_word_shortcuts():
    assert match_shortcut('checkout').kind == 'checkout_request'
    assert match_shortcut('menu').kind == 'chat_help'
    assert match_shortcut('start').kind == 'chat_help'
    assert match_shortcut('cart').kind == 'cart_lookup'
    assert match_shortcut('orders').kind == 'order_history'
    assert match_shortcut('address').kind == 'address_list'


def test_expired_button_retry_hints():
    assert 'address' in _expired_hint('sa_abc')
    assert 'track' in _expired_hint('to_abc')
    assert 'reorder' in _expired_hint('ro_abc')
    assert 'checkout' in _expired_hint('co_abc')
    assert 'cart' in _expired_hint('ca_abc')
    assert 'cart' in _expired_hint('cr_abc')
    assert 'cart' in _expired_hint('cc_abc')
    assert 'cart' in _expired_hint('ct_abc')
    assert 'search' in _expired_hint('sr_abc')
    assert 'already closed' in _expired_hint('cx_abc')


def test_short_button_label_keeps_price():
    label = _short_btn_label(1, 'Amul Taaza Toned Fresh Milk Pack', 74)
    assert label.startswith('1. ')
    assert label.endswith('· ₹74')
    assert len(label) <= 24


def test_large_quantity_requires_confirmation_and_cancel_prevents_write():
    from app.cart_actions import CONFIRM_LARGE_QTY
    from app.shopping import Shopping

    class FakeStore:
        allowed_user_id = 42

        def snapshot(self, _user):
            return b'snap1'

    calls = []
    shopping = Shopping(FakeStore())
    shopping._read_cart_items = lambda **kw: (b'snap1', {'success': True, 'data': {'items': []}}, [], None)
    shopping._dispatch_and_reread = lambda *a, **kw: calls.append(a) or 'DONE'

    cand = CartCandidate(spin_id='sp1', sku_id='sk1', name='Amul Taaza', pack='1 L', price=74, max_quantity=10)
    text, keyboard = shopping._apply_add(cand, CONFIRM_LARGE_QTY, 'addr1', b'snap1')
    assert 'Add 4 × Amul Taaza (1 L)?' == text
    assert calls == []
    row = keyboard['inline_keyboard'][0]
    assert row[0]['text'] == 'Add 4'
    assert row[1]['text'] == 'Cancel'

    cancel_text, cancel_kb = shopping.choose_cart_action(row[1]['callback_data'])
    assert cancel_text == 'Cancelled. Nothing was added.'
    assert cancel_kb is None
    assert calls == []


def test_product_search_more_options_uses_cached_candidates_only():
    from app.shopping import Shopping

    class FakeStore:
        allowed_user_id = 42

    search_calls = []

    def fake_call(name, args, **_kw):
        search_calls.append(name)
        return {
            'success': True,
            'data': {
                'products': [
                    {
                        'displayName': f'Milk {i}',
                        'inStock': True,
                        'isAvail': True,
                        'variations': [{
                            'spinId': f'sp{i}',
                            'skuId': f'sk{i}',
                            'quantityDescription': '1 L',
                            'price': {'offerPrice': 50 + i},
                            'isInStockAndAvailable': True,
                        }],
                    }
                    for i in range(1, 5)
                ],
            },
        }

    shopping = Shopping(FakeStore())
    shopping._call = fake_call

    text, kb = shopping._find_with_buttons('milk', 'addr1', b'snap1')
    assert text == 'Milk 1 — 1 L — ₹51'
    row = kb['inline_keyboard'][0]
    assert [btn['text'] for btn in row] == ['Add 1', 'More options', '🛒 Cart']
    assert search_calls == ['search_products']

    more_text, more_kb = shopping.choose_cart_action(row[1]['callback_data'])
    assert search_calls == ['search_products']
    assert '1. Milk 2 (1 L) — ₹52' in more_text
    assert '3. Milk 4 (1 L) — ₹54' in more_text
    more_btns = [r[0]['text'] for r in more_kb['inline_keyboard']]
    assert all(btn.startswith('Add ') and '₹' in btn for btn in more_btns)


def test_cart_controls_for_three_vs_four_items():
    from app.shopping import Shopping

    class FakeStore:
        allowed_user_id = 42

    def make_env(n):
        return {
            'success': True,
            'data': {
                'items': [
                    {
                        'spinId': f'sp{i}',
                        'skuId': f'sk{i}',
                        'itemName': f'Item {i}',
                        'itemVariant': '1 pc',
                        'quantity': 1,
                        'discountedFinalPrice': 10 * i,
                    }
                    for i in range(1, n + 1)
                ],
            },
        }

    shopping = Shopping(FakeStore())
    _t3, kb3 = shopping._attach_cart_controls('Cart', make_env(3), b'snap1')
    assert len(kb3['inline_keyboard']) == 4
    assert kb3['inline_keyboard'][0][0]['text'].startswith('−1 ')
    assert kb3['inline_keyboard'][0][1]['text'].startswith('+1 ')
    assert kb3['inline_keyboard'][0][2]['text'] == 'Remove'
    assert [b['text'] for b in kb3['inline_keyboard'][-1]] == ['Review checkout', 'Clear cart']

    t4, kb4 = shopping._attach_cart_controls('Cart', make_env(4), b'snap1')
    assert len(kb4['inline_keyboard']) == 1
    assert [b['text'] for b in kb4['inline_keyboard'][0]] == ['Review checkout', 'Clear cart']
    assert "Send 'remove <item>' to edit an item." in t4


def test_attach_cart_controls_reads_active_address_under_lock():
    from app.shopping import Shopping

    class FakeStore:
        allowed_user_id = 42

    class TrackingLock:
        def __init__(self):
            self.held = False
            self.entries = 0

        def __enter__(self):
            self.held = True
            self.entries += 1
            return self

        def __exit__(self, *_exc):
            self.held = False

    shopping = Shopping(FakeStore())
    lock = TrackingLock()
    shopping._lock = lock
    shopping._active_address_id = 'addr-locked'
    env = {
        'success': True,
        'data': {
            'items': [{
                'spinId': 'sp1',
                'skuId': 'sk1',
                'itemName': 'Milk',
                'itemVariant': '1 L',
                'quantity': 1,
                'discountedFinalPrice': 54,
            }],
        },
    }
    _text, kb = shopping._attach_cart_controls('Cart', env, b'snap1')
    inc_key = kb['inline_keyboard'][0][1]['callback_data']
    assert shopping._cart_choices[inc_key][1][3] == 'addr-locked'
    assert lock.entries >= 2
