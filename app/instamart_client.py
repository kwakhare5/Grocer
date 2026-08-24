"""Minimal read-only client for Swiggy's Instamart MCP endpoint."""

import json
import threading
import time
from urllib.request import ProxyHandler, Request, build_opener

from app.instamart_results import SwiggyToolError, parse_tool_result
from app.telegram_polling import NoRedirect

_CALL_LOCK = threading.Lock()
_LAST_CALL = 0.0


class SwiggyAuthError(SwiggyToolError):
    pass


def parse_rpc_response(body, request_id):
    if len(body) > 1048576:
        raise SwiggyToolError('Swiggy response too large')
    try:
        result = json.loads(body)
    except (ValueError, UnicodeError):
        raise SwiggyToolError('Swiggy returned invalid data') from None
    if not isinstance(result, dict) or result.get('jsonrpc') != '2.0' or result.get('id') != request_id:
        raise SwiggyToolError('Swiggy request failed')
    error = result.get('error')
    if isinstance(error, dict) and error.get('code') == -32001:
        raise SwiggyAuthError('Swiggy authorization expired')
    if 'error' in result or not isinstance(result.get('result'), dict):
        raise SwiggyToolError('Swiggy request failed')
    return result['result']


class InstamartClient:
    def __init__(self, token):
        if not isinstance(token, str) or not token or not token.isascii() or not token.isprintable():
            raise ValueError('Invalid access token')
        self._token = token
        self._protocol = None
        self._tools = None

    def _request(self, method, params, request_id):
        payload = {'jsonrpc': '2.0', 'id': request_id, 'method': method, 'params': params}
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                   'Authorization': 'Bearer ' + self._token}
        if self._protocol is not None:
            headers['MCP-Protocol-Version'] = self._protocol
        request = Request('https://mcp.swiggy.com/im', data=json.dumps(payload).encode('utf-8'), headers=headers)
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=15) as response:
            body = response.read(1048577)
        return parse_rpc_response(body, request_id)

    def _initialized(self):
        headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream',
                   'Authorization': 'Bearer ' + self._token, 'MCP-Protocol-Version': self._protocol}
        body = json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}).encode('utf-8')
        request = Request('https://mcp.swiggy.com/im', data=body, headers=headers)
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=15) as response:
            if response.status not in (200, 202, 204):
                raise SwiggyToolError('Swiggy initialization failed')

    def call(self, name, arguments, *, before_dispatch=None):
        global _LAST_CALL
        if name not in ('get_addresses', 'search_products') or not isinstance(arguments, dict):
            raise ValueError('Only read-only product and address tools are supported')
        with _CALL_LOCK:
            delay = 25 - (time.monotonic() - _LAST_CALL)
            if _LAST_CALL and delay > 0:
                time.sleep(delay)
            if before_dispatch is not None:
                before_dispatch()
            _LAST_CALL = time.monotonic()
            if self._protocol is None:
                response = self._request('initialize', {'protocolVersion': '2025-03-26', 'capabilities': {},
                                                        'clientInfo': {'name': 'grocer', 'version': '1.0'}}, 1)
                version = response.get('protocolVersion')
                if version not in ('2025-03-26', '2024-11-05'):
                    raise SwiggyToolError('Unsupported Swiggy protocol')
                self._protocol = version
                self._initialized()
            if self._tools is None:
                listing = self._request('tools/list', {}, 2)
                tools = listing.get('tools')
                if not isinstance(tools, list):
                    raise SwiggyToolError('Invalid Swiggy tool list')
                self._tools = {tool['name'] for tool in tools if isinstance(tool, dict) and isinstance(tool.get('name'), str)}
            if name not in self._tools:
                raise SwiggyToolError('Swiggy tool is unavailable')
            if before_dispatch is not None:
                before_dispatch()
            return parse_tool_result(self._request('tools/call', {'name': name, 'arguments': arguments}, 3))
