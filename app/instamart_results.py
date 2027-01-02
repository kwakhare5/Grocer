"""Parse and format Swiggy Instamart tool results without inventing details."""

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

TELEGRAM_MESSAGE_MAX_LEN = 4096


class SwiggyToolError(Exception):
    pass


@dataclass(frozen=True)
class CartCandidate:
    spin_id: str
    sku_id: str | None
    name: str
    pack: str
    price: int | float
    max_quantity: int | None = None


_ALWAYS_ERROR_STATUSES = frozenset({
    'error', 'unauthorized', 'forbidden', 'denied',
    'invalid', 'rate_limited', 'timeout', 'unavailable',
})
_ORDER_ERROR_STATUSES = frozenset({'fail', 'failed', 'failure'})
_ORDER_LIKE_KEYS = frozenset({
    'orderId', 'order_id', 'deliveryStatus', 'orderStatus', 'eta', 'etaMinutes',
})
_INVALID_QTY = object()


def format_amount(value):
    if type(value) is int:
        return str(value)
    if type(value) is float and math.isfinite(value):
        if value == 0:
            return '0'
        text = format(Decimal(str(value)), 'f')
        if '.' in text:
            text = text.rstrip('0').rstrip('.')
        return '0' if text == '-0' else text
    return str(value)


def strip_control_chars(value, *, max_len=128):
    if not isinstance(value, str):
        return None
    cleaned = ''.join(ch for ch in value if ord(ch) >= 32 and ord(ch) != 127).strip()
    if not cleaned:
        return None
    return cleaned[:max_len] if max_len is not None else cleaned


def sanitize_display_text(value, *, max_len=120, fallback=''):
    if not isinstance(value, str):
        return fallback
    cleaned = ' '.join(
        ''.join(' ' if (ord(ch) < 32 or ord(ch) == 127) else ch for ch in value).split()
    )
    if not cleaned:
        return fallback
    if len(cleaned) > max_len:
        return cleaned[: max(1, max_len - 1)].rstrip() + '…'
    return cleaned


def cap_telegram_text(text, *, max_len=TELEGRAM_MESSAGE_MAX_LEN):
    if len(text) <= max_len:
        return text
    suffix = '\n…(truncated)'
    return text[: max_len - len(suffix)].rstrip() + suffix


def _has_non_empty_error(envelope):
    err = envelope.get('error')
    if isinstance(err, str) and err.strip():
        return True
    if isinstance(err, (list, dict)) and err:
        return True
    if err is True:
        return True
    errs = envelope.get('errors')
    return isinstance(errs, list) and bool(errs)


def _has_error_status(envelope):
    if _has_non_empty_error(envelope):
        return True
    status = envelope.get('status')
    if status is False:
        return True
    if type(status) is int and not isinstance(status, bool) and status >= 400:
        return True
    if isinstance(status, str):
        norm = status.strip().lower()
        if norm in _ALWAYS_ERROR_STATUSES:
            return True
        if norm in _ORDER_ERROR_STATUSES and not any(k in envelope for k in ('orderId', 'order_id')):
            return True
    return False


def parse_tool_result(result):
    if not isinstance(result, dict) or result.get('isError') is True:
        raise SwiggyToolError('Swiggy tool failed')
    envelope = result.get('structuredContent')
    if isinstance(envelope, dict) and envelope.get('success') is not True and _has_error_status(envelope):
        raise SwiggyToolError('Swiggy tool failed')
    if (isinstance(envelope, dict) and 'success' not in envelope and 'error' not in envelope
            and 'errors' not in envelope
            and (isinstance(envelope.get('addresses'), list)
                 or isinstance(envelope.get('products'), list)
                 or isinstance(envelope.get('items'), list)
                 or isinstance(envelope.get('orders'), list)
                 or any(k in envelope for k in ('deliveryStatus', 'orderStatus', 'status', 'eta', 'etaMinutes')))):
        return {'success': True, 'data': envelope}
    if not envelope:
        content = result.get('content')
        if not isinstance(content, list) or not content or not isinstance(content[0], dict):
            raise SwiggyToolError('Swiggy returned no data')
        try:
            envelope = json.loads(content[0].get('text', ''))
        except (ValueError, TypeError):
            raise SwiggyToolError('Swiggy returned invalid data') from None
    if not isinstance(envelope, dict) or envelope.get('success') is not True or not isinstance(envelope.get('data'), dict):
        raise SwiggyToolError('Swiggy tool failed')
    return envelope


def select_address(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    if not isinstance(data, dict):
        raise SwiggyToolError('Swiggy returned invalid addresses')
    addresses, pagination, resolution = data.get('addresses'), data.get('pagination'), data.get('resolution')
    if not isinstance(addresses, list) or not isinstance(pagination, dict) or not isinstance(resolution, dict):
        raise SwiggyToolError('Swiggy returned invalid addresses')
    total = pagination.get('total')
    if type(total) is not int or total < 0:
        raise SwiggyToolError('Swiggy returned invalid addresses')
    if pagination.get('hasMore') is True or total != len(addresses):
        return None
    choices = address_choices(envelope)
    selected = resolution.get('defaultAddressId')
    if selected is not None:
        if not isinstance(selected, str) or selected not in {choice[0] for choice in choices}:
            raise SwiggyToolError('Swiggy returned invalid addresses')
        return selected
    return choices[0][0] if len(choices) == 1 else None


def address_choices(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    if not isinstance(data, dict):
        raise SwiggyToolError('Swiggy returned invalid addresses')
    addresses, pagination = data.get('addresses'), data.get('pagination')
    if not isinstance(addresses, list) or not isinstance(pagination, dict):
        raise SwiggyToolError('Swiggy returned invalid addresses')
    total, has_more = pagination.get('total'), pagination.get('hasMore')
    if type(total) is not int or total < 0 or type(has_more) is not bool:
        raise SwiggyToolError('Swiggy returned invalid addresses')
    if has_more or total != len(addresses):
        raise SwiggyToolError('More addresses need to be loaded')
    choices = []
    for item in addresses:
        if not isinstance(item, dict):
            raise SwiggyToolError('Swiggy returned invalid addresses')
        address_id, label = item.get('id'), item.get('addressLine')
        if not isinstance(address_id, str) or not address_id or not isinstance(label, str) or not label.strip():
            raise SwiggyToolError('Swiggy returned invalid addresses')
        choices.append((address_id, sanitize_display_text(label, max_len=180)))
    if len({item[0] for item in choices}) != len(choices):
        raise SwiggyToolError('Swiggy returned duplicate addresses')
    return choices


def select_product(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    products = data.get('products') if isinstance(data, dict) else None
    if not isinstance(products, list):
        raise SwiggyToolError('Swiggy returned invalid products')
    incomplete = False
    for product in products:
        if not isinstance(product, dict) or type(product.get('inStock')) is not bool or type(product.get('isAvail')) is not bool:
            incomplete = True
            continue
        if not product['inStock'] or not product['isAvail']:
            continue
        name = product.get('displayName')
        variations = product.get('variations')
        if not isinstance(name, str) or not name.strip() or not isinstance(variations, list) or not variations:
            incomplete = True
            continue
        for variant in variations:
            if not isinstance(variant, dict) or type(variant.get('isInStockAndAvailable')) is not bool:
                incomplete = True
                continue
            if not variant['isInStockAndAvailable']:
                continue
            pack, price = variant.get('quantityDescription'), variant.get('price')
            amount = price.get('offerPrice') if isinstance(price, dict) else None
            if (not isinstance(pack, str) or not pack.strip() or type(amount) not in (int, float)
                    or not math.isfinite(amount) or amount < 0):
                incomplete = True
                continue
            return cap_telegram_text(
                f'{sanitize_display_text(name, max_len=100)} — '
                f'{sanitize_display_text(pack, max_len=60)} — ₹{format_amount(amount)}'
            )
    if incomplete:
        raise SwiggyToolError('Swiggy returned incomplete product information')
    return None


def product_candidates(envelope, *, limit=3, query=None):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    products = data.get('products') if isinstance(data, dict) else None
    if not isinstance(products, list):
        raise SwiggyToolError('Swiggy returned invalid products')
    seen = set()
    candidates = []
    for product in products:
        if (not isinstance(product, dict) or type(product.get('inStock')) is not bool
                or type(product.get('isAvail')) is not bool):
            continue
        if not product['inStock'] or not product['isAvail']:
            continue
        name = product.get('displayName')
        variations = product.get('variations')
        if not isinstance(name, str) or not name.strip() or not isinstance(variations, list):
            continue
        for variant in variations:
            if not isinstance(variant, dict) or type(variant.get('isInStockAndAvailable')) is not bool:
                continue
            if not variant['isInStockAndAvailable']:
                continue
            spin_id = variant.get('spinId')
            if not isinstance(spin_id, str) or not spin_id.strip() or spin_id.strip() in seen:
                continue
            raw_sku = variant.get('skuId')
            if raw_sku is None or raw_sku == '':
                sku_id = None
            elif isinstance(raw_sku, str) and raw_sku.strip():
                sku_id = raw_sku.strip()
            else:
                continue
            pack, price = variant.get('quantityDescription'), variant.get('price')
            amount = price.get('offerPrice') if isinstance(price, dict) else None
            if (not isinstance(pack, str) or not pack.strip() or isinstance(amount, bool)
                    or type(amount) not in (int, float) or not math.isfinite(amount) or amount < 0):
                continue
            raw_max = variant.get('maxQuantity')
            max_quantity = raw_max if type(raw_max) is int and raw_max >= 1 else None
            seen.add(spin_id.strip())
            candidates.append(CartCandidate(
                spin_id=spin_id.strip(),
                sku_id=sku_id,
                name=sanitize_display_text(name, max_len=120),
                pack=sanitize_display_text(pack, max_len=60),
                price=amount,
                max_quantity=max_quantity,
            ))
    query_text = query.strip() if isinstance(query, str) and query.strip() else None
    if query_text is None:
        raw_query = data.get('query')
        if isinstance(raw_query, str) and raw_query.strip():
            query_text = raw_query.strip()
    if query_text is not None and len(candidates) > 1:
        query_packs, core_tokens = _parse_query_for_ranking(query_text)
        if query_packs or core_tokens:
            def _score(cand):
                cand_packs = _extract_packs(f'{cand.name} {cand.pack}')
                cand_name_tokens = _tokens(cand.name)
                cand_all_tokens = set(_tokens(f'{cand.name} {cand.pack}'))
                core_matches = sum(1 for tok in core_tokens if _matches_token(tok, cand_all_tokens))
                exact_pack = 1 if query_packs and query_packs <= cand_packs else 0
                partial_pack = len(query_packs & cand_packs) if query_packs else 0
                phrase_len = len(core_tokens)
                phrase_match = (
                    1
                    if phrase_len and any(
                        cand_name_tokens[i:i + phrase_len] == core_tokens
                        for i in range(len(cand_name_tokens) - phrase_len + 1)
                    )
                    else 0
                )
                return (core_matches, exact_pack, partial_pack, phrase_match)

            candidates.sort(key=_score, reverse=True)
    return candidates[:limit]


def cart_write_items(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise SwiggyToolError('Swiggy returned invalid cart')
    result = []
    for item in items:
        if not isinstance(item, dict):
            raise SwiggyToolError('Swiggy cart contains incomplete item information')
        spin_id = item.get('spinId')
        quantity = item.get('quantity')
        if (not isinstance(spin_id, str) or not spin_id.strip()
                or isinstance(quantity, bool) or type(quantity) is not int or quantity < 1):
            raise SwiggyToolError('Swiggy cart contains incomplete item information')
        raw_sku = item.get('skuId')
        if raw_sku is None or raw_sku == '':
            sku_id = None
        elif isinstance(raw_sku, str) and raw_sku.strip():
            sku_id = raw_sku.strip()
        else:
            raise SwiggyToolError('Swiggy cart contains incomplete item information')
        raw_max = item.get('maxQuantity')
        max_quantity = raw_max if type(raw_max) is int and raw_max >= 1 else None
        raw_name = item.get('itemName')
        raw_variant = item.get('itemVariant')
        result.append({
            'spinId': spin_id.strip(),
            'skuId': sku_id,
            'quantity': quantity,
            'maxQuantity': max_quantity,
            'itemName': sanitize_display_text(raw_name, max_len=120, fallback='item'),
            'itemVariant': sanitize_display_text(raw_variant, max_len=60, fallback=''),
        })
    return result


def cart_item_arg(spin_id, quantity, sku_id=None):
    entry = {'spinId': spin_id, 'quantity': quantity}
    if sku_id is not None:
        entry['skuId'] = sku_id
    return entry


def merge_cart_add_items(existing, ready_by_spin):
    existing_qty_by_spin = {}
    existing_max_by_spin = {}
    for item in existing:
        spin_id = item['spinId']
        existing_qty_by_spin[spin_id] = existing_qty_by_spin.get(spin_id, 0) + item['quantity']
        item_max = item.get('maxQuantity')
        if item_max is not None:
            prev_max = existing_max_by_spin.get(spin_id)
            existing_max_by_spin[spin_id] = item_max if prev_max is None else min(prev_max, item_max)
    checked = {}
    added_lines = []
    skipped_lines = []
    for spin_id, (cand, add_qty) in ready_by_spin.items():
        existing_qty = existing_qty_by_spin.get(spin_id, 0)
        max_q = cand.max_quantity or existing_max_by_spin.get(spin_id)
        if max_q is not None and existing_qty + add_qty > max_q:
            skipped_lines.append(
                f'- Cannot add {add_qty} of {cand.name} ({cand.pack}) — Swiggy allows at most {max_q}.'
            )
            continue
        checked[spin_id] = (cand, add_qty)
        added_lines.append(f'- Added {cand.name} ({cand.pack}) × {add_qty}.')
    payload_items = []
    handled = set()
    for item in existing:
        item_qty = item['quantity']
        if item['spinId'] in checked and item['spinId'] not in handled:
            item_qty += checked[item['spinId']][1]
            handled.add(item['spinId'])
        payload_items.append(cart_item_arg(item['spinId'], item_qty, item['skuId']))
    for spin_id, (cand, add_qty) in checked.items():
        if spin_id not in handled:
            payload_items.append(cart_item_arg(cand.spin_id, add_qty, cand.sku_id))
    return payload_items, added_lines, skipped_lines, bool(checked)


_PACK_OF_RE = re.compile(r'\bpacks?\s+of\s+(\d+)\b', re.IGNORECASE)
_PACK_UNIT_RE = re.compile(
    r'\b(\d+(?:\.\d+)?)\s*'
    r'(kilograms?|kgs?|kg|grams?|gms?|gm|g|litres?|liters?|ltrs?|ltr|l|ml|pieces?|pcs?|pc|packs?|pk|units?|count|ct)\b',
    re.IGNORECASE,
)


def _canonical_unit(raw_num, raw_unit):
    value = float(raw_num)
    if not math.isfinite(value) or value <= 0:
        return None
    unit = raw_unit.lower()
    if unit in ('l', 'ltr', 'ltrs', 'litre', 'litres', 'liter', 'liters'):
        return ('ml', round(value * 1000, 3))
    if unit == 'ml':
        return ('ml', round(value, 3))
    if unit in ('kg', 'kgs', 'kilogram', 'kilograms'):
        return ('g', round(value * 1000, 3))
    if unit in ('g', 'gm', 'gms', 'gram', 'grams'):
        return ('g', round(value, 3))
    return ('count', round(value, 3))


def _extract_packs(text):
    if not isinstance(text, str) or not text:
        return set()
    return _parse_query_for_ranking(text)[0]


def _parse_query_for_ranking(query_text):
    packs = set()

    def _collect_pack_of(match):
        value = float(match.group(1))
        if value > 0:
            packs.add(('count', round(value, 3)))
        return ' '

    def _collect_unit(match):
        canonical = _canonical_unit(match.group(1), match.group(2))
        if canonical is not None:
            packs.add(canonical)
        return ' '

    without_pack_of = _PACK_OF_RE.sub(_collect_pack_of, query_text)
    without_units = _PACK_UNIT_RE.sub(_collect_unit, without_pack_of)
    return packs, _tokens(without_units)


def _tokens(text):
    return re.findall(r'[a-z0-9]+', text.lower())


def _plural_forms(tok):
    if not tok.isalpha() or len(tok) < 3:
        return ()
    forms = [tok + 's', tok + 'es']
    if tok.endswith('y'):
        forms.append(tok[:-1] + 'ies')
    return tuple(forms)


def _matches_token(query_tok, item_tokens):
    if query_tok in item_tokens:
        return True
    for form in _plural_forms(query_tok):
        if form in item_tokens:
            return True
    for item_tok in item_tokens:
        if query_tok in _plural_forms(item_tok):
            return True
    return False


def match_cart_items(items, query):
    if not isinstance(query, str):
        return []
    query_tokens = _tokens(query)
    if not query_tokens:
        return []
    matches = []
    for item in items:
        label = f"{item.get('itemName', '')} {item.get('itemVariant', '')}".lower()
        item_tokens = set(_tokens(label))
        if all(_matches_token(tok, item_tokens) for tok in query_tokens):
            matches.append(item)
    return matches


_INVALID_BILL_STRINGS = frozenset({'null', 'none', 'nan', 'inf', '-inf', 'n/a', '-'})
_DISCOUNT_LABEL_RE = re.compile(
    r'\b(?:discount|coupon|offer|saving|savings|promo|cashback)\b',
    re.IGNORECASE,
)
_NEGATIVE_INR_RE = re.compile(
    r'^(?:-\s*(?:₹|rs\.?\s*|inr\s*)?|(?:₹|rs\.?\s*|inr\s*)-\s*)\d+(?:,\d{2,3})*(?:\.\d{1,2})?$',
    re.IGNORECASE,
)


def _verified_bill_value(value, *, allow_negative=False):
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return None
        if value < 0:
            if not allow_negative:
                return None
            return f'-₹{format_amount(abs(value))}'
        return f'₹{format_amount(value)}'
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 64:
            return None
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
            return None
        if cleaned.lower() in _INVALID_BILL_STRINGS:
            return None
        if cleaned.startswith('-') or '₹-' in cleaned:
            if allow_negative and _NEGATIVE_INR_RE.fullmatch(cleaned):
                return cleaned
            return None
        return cleaned
    return None


def _verified_item_price(value):
    if isinstance(value, bool) or type(value) not in (int, float):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return f'₹{format_amount(value)}'


def format_cart(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list):
        raise SwiggyToolError('Swiggy returned invalid cart')
    if not items:
        return 'Your Swiggy cart is empty.'

    lines = ['Your Swiggy cart:']
    for item in items:
        if not isinstance(item, dict):
            raise SwiggyToolError('Swiggy returned incomplete cart information')
        name = sanitize_display_text(item.get('itemName'), max_len=100)
        quantity = item.get('quantity')
        if not name or isinstance(quantity, bool) or type(quantity) is not int or quantity < 1:
            raise SwiggyToolError('Swiggy returned incomplete cart information')
        variant = sanitize_display_text(item.get('itemVariant'), max_len=60)
        label = f'{name} ({variant})' if variant else name
        line = f'- {label} × {quantity}'
        price_text = _verified_item_price(item.get('discountedFinalPrice'))
        if price_text is not None:
            line = f'{line} — {price_text}'
        if item.get('isInStockAndAvailable') is False:
            line = f'{line} (out of stock)'
        lines.append(line)

    bill = data.get('billBreakdown')
    if not isinstance(bill, dict):
        lines.append('')
        lines.append('Bill not available from Swiggy.')
        return cap_telegram_text('\n'.join(lines))

    lines.append('')
    bill_lines = bill.get('lineItems')
    missing_labels = []
    shown_any_bill_line = False
    if isinstance(bill_lines, list) and bill_lines:
        for entry in bill_lines:
            if not isinstance(entry, dict):
                missing_labels.append('unnamed charge')
                continue
            label = sanitize_display_text(entry.get('label'), max_len=80)
            if not label:
                missing_labels.append('unnamed charge')
                continue
            is_discount = bool(_DISCOUNT_LABEL_RE.search(label))
            value = _verified_bill_value(entry.get('value'), allow_negative=is_discount)
            if value is None:
                missing_labels.append(label)
                continue
            note = sanitize_display_text(entry.get('note'), max_len=100)
            bill_line = f'{label}: {value}'
            if note:
                bill_line = f'{bill_line} ({note})'
            lines.append(bill_line)
            shown_any_bill_line = True
    if not shown_any_bill_line and not missing_labels:
        lines.append('Bill breakdown: not returned by Swiggy.')

    to_pay = bill.get('toPay')
    if isinstance(to_pay, dict):
        pay_label = sanitize_display_text(to_pay.get('label'), max_len=40, fallback='To Pay')
        pay_value = _verified_bill_value(to_pay.get('value'))
        if pay_value is not None:
            lines.append(f'{pay_label}: {pay_value}')
        else:
            lines.append('Final total: not returned by Swiggy.')
    else:
        lines.append('Final total: not returned by Swiggy.')

    if missing_labels:
        lines.append('Unavailable bill lines: ' + ', '.join(missing_labels))
    return cap_telegram_text('\n'.join(lines))


def _clean_short_str(value, *, max_len=80):
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        return None
    return cleaned


def extract_orders(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    orders = data.get('orders') if isinstance(data, dict) else None
    if not isinstance(orders, list):
        raise SwiggyToolError('Swiggy returned invalid orders')
    result = []
    for entry in orders:
        if not isinstance(entry, dict):
            raise SwiggyToolError('Swiggy returned incomplete order information')
        result.append(entry)
    return result


def _order_field(order, keys):
    for key in keys:
        if key in order and order[key] is not None:
            return order[key]
    return None


def _parse_order_item_qty(raw_qty):
    if raw_qty is None:
        return None
    if type(raw_qty) is int and not isinstance(raw_qty, bool) and raw_qty >= 1:
        return raw_qty
    return _INVALID_QTY


def _format_epoch_timestamp(raw):
    if isinstance(raw, bool) or type(raw) not in (int, float):
        return None
    if not math.isfinite(raw) or raw <= 0:
        return None
    ts = raw / 1000.0 if raw >= 1e12 else float(raw)
    try:
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    if not (2000 <= dt.year <= 2100):
        return None
    return dt.strftime('%Y-%m-%d %H:%M UTC')


def _parse_eta_minutes(raw):
    if isinstance(raw, bool) or raw is None:
        return None
    if type(raw) is int:
        return raw if 0 <= raw <= 10_080 else None
    if type(raw) is float:
        if not math.isfinite(raw) or not (0 <= raw <= 10_080):
            return None
        return int(raw) if raw.is_integer() else round(raw, 1)
    if isinstance(raw, str):
        cleaned = raw.strip()
        if not cleaned or len(cleaned) > 16:
            return None
        try:
            value = float(cleaned)
        except ValueError:
            return None
        if not math.isfinite(value) or not (0 <= value <= 10_080):
            return None
        return int(value) if value.is_integer() else round(value, 1)
    return None


def _format_order_items(raw_items):
    if not isinstance(raw_items, list) or not raw_items:
        return None
    parts = []
    for entry in raw_items[:5]:
        if not isinstance(entry, dict):
            continue
        name = _clean_short_str(_order_field(entry, ('name', 'itemName', 'displayName', 'productName')), max_len=50)
        if not name:
            continue
        qty = _parse_order_item_qty(_order_field(entry, ('quantity', 'qty')))
        if qty is _INVALID_QTY:
            continue
        if qty is not None:
            parts.append(f'{name} × {qty}')
        else:
            parts.append(name)
    if not parts:
        return None
    extra = len(raw_items) - len(parts)
    summary = ', '.join(parts)
    if extra > 0:
        summary = f'{summary} (+{extra} more)'
    return summary


def format_orders(envelope, *, limit=3):
    orders = extract_orders(envelope)
    if not orders:
        return 'You have no past Swiggy Instamart orders.'

    shown = orders[:limit]
    lines = [f'Recent orders ({len(shown)}):']
    for idx, order in enumerate(shown, start=1):
        status = _clean_short_str(
            _order_field(order, ('orderStatus', 'status', 'deliveryStatus', 'state')),
            max_len=40,
        )
        raw_placed = _order_field(order, ('orderTime', 'orderedAt', 'createdAt', 'date'))
        placed = _clean_short_str(raw_placed, max_len=40)
        if placed is None:
            placed = _format_epoch_timestamp(raw_placed)
        raw_total = _order_field(order, ('orderTotal', 'totalAmount', 'total', 'amount', 'finalAmount'))
        total = _verified_bill_value(raw_total)
        item_summary = _format_order_items(_order_field(order, ('items', 'orderItems', 'lineItems')))

        parts = [f'{idx}.']
        if status:
            parts.append(status)
        if placed:
            parts.append(f'({placed})')
        if total:
            parts.append(f'— {total}')
        if len(parts) == 1:
            parts.append('Order details unavailable')
        line = ' '.join(parts)
        if item_summary:
            line = f'{line}\n   Items: {item_summary}'
        lines.append(line)
    return cap_telegram_text('\n'.join(lines))


def order_id(order):
    if not isinstance(order, dict):
        return None
    for key in ('orderId', 'order_id', 'id'):
        raw = order.get(key)
        if isinstance(raw, str):
            cleaned = strip_control_chars(raw, max_len=None)
            if cleaned and len(cleaned) <= 128:
                return cleaned
        if type(raw) is int and not isinstance(raw, bool):
            text = str(raw)
            if len(text) <= 128:
                return text
    return None


def format_delivery_status(envelope):
    data = envelope.get('data') if isinstance(envelope, dict) and envelope.get('success') is True else None
    if not isinstance(data, dict):
        raise SwiggyToolError('Swiggy returned invalid delivery status')

    status = _clean_short_str(
        _order_field(data, ('deliveryStatus', 'orderStatus', 'status', 'state')),
        max_len=60,
    )
    eta_raw = _order_field(data, ('eta', 'etaText', 'estimatedDeliveryTime'))
    eta_text = _clean_short_str(eta_raw, max_len=40)
    if eta_text is None:
        eta_mins = _parse_eta_minutes(_order_field(data, ('etaMinutes', 'etaInMinutes')))
        if eta_mins is not None:
            eta_text = f'{format_amount(eta_mins)} min'
    note = _clean_short_str(_order_field(data, ('message', 'subtitle', 'statusText')), max_len=120)

    lines = []
    if status:
        lines.append(f'Delivery status: {status}')
    else:
        lines.append('Delivery status: not available yet.')
    if eta_text:
        lines.append(f'ETA: {eta_text}')
    else:
        lines.append('ETA not available yet.')
    if note and note != status:
        lines.append(note)
    return cap_telegram_text('\n'.join(lines))


def extract_reorder_items(order, *, limit=3):
    if not isinstance(order, dict):
        return [], 0
    raw_items = _order_field(order, ('items', 'orderItems', 'lineItems'))
    if not isinstance(raw_items, list) or not raw_items:
        return [], 0
    parsed = []
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        name = _clean_short_str(_order_field(entry, ('name', 'itemName', 'displayName', 'productName')), max_len=80)
        if not name:
            continue
        raw_qty = _parse_order_item_qty(_order_field(entry, ('quantity', 'qty')))
        if raw_qty is _INVALID_QTY:
            continue
        qty = 1 if raw_qty is None else raw_qty
        parsed.append((name, qty))
    extra = max(0, len(parsed) - limit)
    return parsed[:limit], extra
