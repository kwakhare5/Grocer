"""Interpret read-only Instamart tool results without inventing product details."""

import json
import math


class SwiggyToolError(Exception):
    pass


def parse_tool_result(result):
    if not isinstance(result, dict) or result.get('isError') is True:
        raise SwiggyToolError('Swiggy tool failed')
    envelope = result.get('structuredContent')
    if (isinstance(envelope, dict) and 'success' not in envelope and 'error' not in envelope
            and (isinstance(envelope.get('addresses'), list) or isinstance(envelope.get('products'), list))):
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
        choices.append((address_id, label.strip()))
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
            return f'{name.strip()} — {pack.strip()} — ₹{amount:g}'
    if incomplete:
        raise SwiggyToolError('Swiggy returned incomplete product information')
    return None
