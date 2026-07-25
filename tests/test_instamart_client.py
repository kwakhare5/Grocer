import pytest

from app.instamart_client import InstamartClient, SwiggyAuthError, parse_rpc_response


def test_read_only_client_rejects_account_and_cart_writes():
    client = InstamartClient('synthetic-token')
    for name in ('update_cart', 'create_address', 'checkout', 'delete_address'):
        with pytest.raises(ValueError):
            client.call(name, {})


def test_json_rpc_auth_failure_is_identified_for_refresh():
    with pytest.raises(SwiggyAuthError):
        parse_rpc_response(b'{"jsonrpc":"2.0","id":1,"error":{"code":-32001,"message":"expired"}}', 1)
