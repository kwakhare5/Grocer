import time

from app.shopping import Shopping


def test_stale_address_tap_does_not_discard_new_choice():
    shopping = Shopping(None)
    shopping._choices['a_new'] = (time.monotonic() + 600, 'milk', 'synthetic-address')
    assert shopping.choose('a_old') == 'That choice expired. Please search again.'
    assert 'a_new' in shopping._choices
