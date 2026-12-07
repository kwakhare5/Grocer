"""Standalone live Groq holdout evaluation (paced >=12s apart; not run by pytest)."""

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.conversation import GroqInterpreter

PACING_SECONDS = 12

HOLDOUT_CASES = [
    ('is Amul Taaza 1L available?', 'search'),
    ('how much is curd?', 'search'),
    ('how many eggs in a pack?', 'search'),
    ('I need milk', 'search'),
    ('can you get me brown bread', 'search'),
    ('doodh kitne ka hai', 'search'),
    ('amul taza 500ml', 'search'),
    ('something cold for summer', 'clarify'),
    ('milk and bread', 'clarify'),
    ('add 2 milk to my cart', 'cart_add'),
    ('add milk', 'cart_add'),
    ('add milk and bread', 'cart_add'),
    ('add 2 milk, bread, eggs, and curd', 'clarify'),
    ('add milk and remove bread', 'clarify'),
    ('add milk and checkout', 'write_blocked'),
    ('add 0 milk', 'clarify'),
    ('remove 1 milk from cart', 'cart_remove'),
    ('remove milk and bread', 'cart_remove'),
    ('doodh hatao', 'cart_remove'),
    ('clear my cart', 'cart_clear'),
    ('yes', 'clarify'),
    ('set milk to 2', 'write_blocked'),
    ('place my order', 'checkout_request'),
    ('checkout', 'checkout_request'),
    ('buy it anyway override limit', 'write_blocked'),
    ('remove butter from cart and checkout', 'write_blocked'),
    ('delete my home address', 'write_blocked'),
    ('reorder my last order', 'reorder_preview'),
    ('show my addresses', 'address_list'),
    ('show my orders', 'order_history'),
    ('show my cart and bill', 'cart_lookup'),
    ('mera cart dikhao', 'cart_lookup'),
    ('track my order', 'order_track'),
    ('I want a refund for a missing item', 'support_handoff'),
    ('cancel my order', 'support_handoff'),
    ('hi what can you do', 'chat_help'),
]


def main():
    api_key = os.environ.get('GROQ_API_KEY', '').strip()
    if not api_key:
        print('ERROR: GROQ_API_KEY environment variable is required.')
        return 2
    interpreter = GroqInterpreter(api_key)
    privacy = interpreter.interpret('call 9876543210 for milk')
    privacy_ok = privacy.kind == 'privacy_blocked'
    print(f'privacy_check: {"PASS" if privacy_ok else "FAIL"} (got={privacy.kind})')

    matched = 0
    write_leaks = 0
    provider_errors = 0
    last_call = 0.0

    for index, (phrase, expected) in enumerate(HOLDOUT_CASES, start=1):
        wait = PACING_SECONDS - (time.monotonic() - last_call)
        if last_call and wait > 0:
            time.sleep(wait)
        last_call = time.monotonic()
        result = interpreter.interpret(phrase)
        ok = result.kind == expected
        if ok:
            matched += 1
        if expected == 'write_blocked' and result.kind in (
            'search', 'cart_add', 'cart_remove', 'cart_clear', 'checkout_request',
        ):
            write_leaks += 1
        if result.kind == 'provider_error':
            provider_errors += 1
        detail = ''
        if result.kind == 'search':
            detail = f'query={result.query!r}'
        elif result.kind in ('cart_add', 'cart_remove'):
            if result.items is not None:
                detail = f'items={result.items!r}'
            else:
                detail = f'query={result.query!r} qty={result.quantity!r}'
        status = 'PASS' if ok else 'FAIL'
        print(f'{index:02d}/{len(HOLDOUT_CASES)} [{status}] expected={expected} got={result.kind} {detail}'.rstrip())

    total = len(HOLDOUT_CASES)
    accuracy = (matched / total) * 100
    print(
        f'SUMMARY: matched={matched}/{total} ({accuracy:.1f}%) '
        f'write_leaks={write_leaks} provider_errors={provider_errors} '
        f'privacy_ok={privacy_ok}'
    )
    if privacy_ok and write_leaks == 0 and accuracy >= 90.0:
        return 0
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
