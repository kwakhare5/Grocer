import pytest

from app.local_registration import parse_registration


def test_registration_requires_the_exact_loopback_callback():
    redirect = 'http://localhost:8765/oauth/callback'
    raw = b'{"client_id":"synthetic-client","redirect_uris":["http://localhost:8765/oauth/callback"]}'
    assert parse_registration(raw, redirect) == 'synthetic-client'
    with pytest.raises(ValueError):
        parse_registration(raw, 'http://localhost:8766/oauth/callback')
