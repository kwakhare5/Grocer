from concurrent.futures import ThreadPoolExecutor
from secrets import randbits

from app.telegram_inbox import TelegramInbox


def test_claim_is_durable_and_single_winner(local_test_dsn):
    update_id = randbits(62)
    inbox = TelegramInbox(local_test_dsn)
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: inbox.claim(update_id), range(8)))
    assert results.count(True) == 1
    assert TelegramInbox(local_test_dsn).claim(update_id) is False


def test_sending_is_recorded_before_external_action_and_never_reclaimed(local_test_dsn):
    update_id = randbits(62)
    inbox = TelegramInbox(local_test_dsn)
    assert inbox.claim(update_id)
    assert inbox.begin_send(update_id)
    assert not TelegramInbox(local_test_dsn).begin_send(update_id)
    assert not TelegramInbox(local_test_dsn).claim(update_id)
    assert inbox.mark_sent(update_id)
    assert not inbox.begin_send(update_id)

