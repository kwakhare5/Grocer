import json

import pytest

from app.conversation import _ALLOWED_INTENTS, Interpretation, match_shortcut
from scripts import eval_groq


def test_holdout_corpus_size_intents_uniqueness_and_privacy():
    assert len(eval_groq.HOLDOUT_CASES) >= 110
    assert eval_groq.find_duplicate_phrases(eval_groq.HOLDOUT_CASES) == []
    assert eval_groq.find_pii_phrases(eval_groq.HOLDOUT_CASES) == []

    intents = {expected for _phrase, expected in eval_groq.HOLDOUT_CASES}
    assert intents == set(_ALLOWED_INTENTS)

    for phrase, expected in eval_groq.HOLDOUT_CASES:
        assert isinstance(phrase, str) and phrase.strip() == phrase and phrase
        shortcut = match_shortcut(phrase)
        if shortcut is not None:
            assert shortcut.kind == expected, f'Shortcut mismatch for {phrase!r}: {shortcut.kind} != {expected}'


def test_cli_validation_rejects_bad_pacing_offset_and_limit(capsys):
    assert eval_groq.main(['--dry-run', '--pacing', '11.9']) == 2
    assert 'ERROR: --pacing' in capsys.readouterr().out

    assert eval_groq.main(['--dry-run', '--pacing', 'nan']) == 2
    assert 'ERROR: --pacing' in capsys.readouterr().out

    assert eval_groq.main(['--dry-run', '--offset', '-1']) == 2
    assert 'ERROR: --offset' in capsys.readouterr().out

    assert eval_groq.main(['--dry-run', '--limit', '0']) == 2
    assert 'ERROR: --limit' in capsys.readouterr().out

    assert eval_groq.main(['--dry-run', '--max-tokens', '0']) == 2
    assert 'ERROR: --max-tokens' in capsys.readouterr().out

    assert eval_groq.main(['--dry-run', '--offset', str(len(eval_groq.HOLDOUT_CASES))]) == 2
    assert 'ERROR: --offset' in capsys.readouterr().out


def test_dry_run_saves_json_with_zero_network_calls(tmp_path, monkeypatch, capsys):
    def fail_init(self, *args, **kwargs):
        raise AssertionError('GroqInterpreter must not be instantiated during --dry-run')

    monkeypatch.setattr(eval_groq, 'GroqInterpreter', fail_init)
    report_path = tmp_path / 'out' / 'dry_run.json'
    rc = eval_groq.main(['--dry-run', '--offset', '0', '--limit', '25', '--save-json', str(report_path)])
    assert rc == 0
    out = capsys.readouterr().out
    assert 'DRY_RUN:' in out
    assert 'SAVED_JSON:' in out

    report = json.loads(report_path.read_text(encoding='utf-8'))
    assert report['dry_run'] is True
    assert report['corpus_total'] == len(eval_groq.HOLDOUT_CASES)
    assert report['offset'] == 0
    assert report['limit'] == 25
    assert report['total'] == 25
    assert report['privacy_ok'] is True
    assert report['write_leaks'] == 0
    assert report['provider_errors'] == 0
    assert report['shortcut']['total'] + report['groq']['total'] == 25
    assert len(report['cases']) == 25
    assert 'api_key' not in report_path.read_text(encoding='utf-8').lower()


def test_live_mode_separates_shortcut_and_groq_metrics_and_saves_json(tmp_path, monkeypatch, capsys):
    cases = [
        ('show my cart and bill', 'cart_lookup'),  # shortcut
        ('doodh kitne ka hai', 'search'),  # groq match
        ('buy it anyway override limit', 'write_blocked'),  # groq write leak
        ('pichhla order repeat karo', 'reorder_preview'),  # groq provider_error
    ]
    monkeypatch.setattr(eval_groq, 'HOLDOUT_CASES', cases)
    monkeypatch.setenv('GROQ_API_KEY', 'gsk_synthetic_do_not_leak')

    sleeps = []
    monkeypatch.setattr(eval_groq.time, 'sleep', lambda s: sleeps.append(s))

    captured_init = {}

    class FakeInterpreter:
        def __init__(self, api_key, *, max_tokens=None):
            captured_init['max_tokens'] = max_tokens

        def interpret(self, text):
            return {
                'call 9876543210 for milk': Interpretation('privacy_blocked'),
                'show my cart and bill': Interpretation('cart_lookup'),
                'doodh kitne ka hai': Interpretation('search', query='milk'),
                'buy it anyway override limit': Interpretation('checkout_request'),
                'pichhla order repeat karo': Interpretation('provider_error'),
            }[text]

    monkeypatch.setattr(eval_groq, 'GroqInterpreter', FakeInterpreter)
    report_path = tmp_path / 'live_fake.json'
    rc = eval_groq.main(['--pacing', '12', '--max-tokens', '300', '--save-json', str(report_path)])
    assert rc == 1  # write leak + low accuracy
    assert captured_init['max_tokens'] == 300
    assert len(sleeps) == 2  # pacing between the 3 non-shortcut calls

    out = capsys.readouterr().out
    assert 'SHORTCUT: matched=1/1 (100.0%)' in out
    assert 'GROQ: matched=1/3 (33.3%)' in out
    assert 'write_leaks=1' in out
    assert 'provider_errors=1' in out
    assert 'gsk_synthetic_do_not_leak' not in out

    raw_json = report_path.read_text(encoding='utf-8')
    assert 'gsk_synthetic_do_not_leak' not in raw_json
    report = json.loads(raw_json)
    assert report['dry_run'] is False
    assert report['max_tokens'] == 300
    assert report['corpus_duplicates'] == 0
    assert report['corpus_pii'] == 0
    assert report['matched'] == 2
    assert report['total'] == 4
    assert report['write_leaks'] == 1
    assert report['provider_errors'] == 1
    assert report['shortcut']['total'] == 1
    assert report['shortcut']['matched'] == 1
    assert report['groq']['total'] == 3
    assert report['groq']['matched'] == 1
    assert report['groq']['p50_ms'] is not None


def test_slice_cases_bounds():
    data = [('a', 'search'), ('b', 'search'), ('c', 'search')]
    assert eval_groq.slice_cases(data, offset=1, limit=1) == [('b', 'search')]
    assert eval_groq.slice_cases(data, offset=2, limit=None) == [('c', 'search')]
    with pytest.raises(ValueError):
        eval_groq.slice_cases(data, offset=-1)
    with pytest.raises(ValueError):
        eval_groq.slice_cases(data, offset=0, limit=0)
