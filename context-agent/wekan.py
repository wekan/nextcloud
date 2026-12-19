import json
from typing import Optional

import yaml
from langchain_core.tools import tool
from nc_py_api import NextcloudException
from niquests import ConnectionError, Timeout

from ex_app.lib.all_tools.lib.impulse import always_confirm, read_only

BRIDGE_REQUEST = '/ocs/v2.php/apps/wekan_assistant/api/v1/request'


async def _request(nc, operation, payload=None):
    user = await nc.user
    if not isinstance(user, str) or not user:
        raise ValueError('A signed-in Nextcloud user is required')
    result = await nc.ocs('POST', BRIDGE_REQUEST, json={
        'operation': operation, 'payload': payload or {},
    }, timeout=100)
    if not isinstance(result, dict) or result.get('status_code') != 200:
        raise ValueError('The WeKan ExApp request failed; verify any requested action before retrying')
    return result.get('body')


async def _api(nc, method, path, body=None):
    payload = {'method': method, 'path': path}
    if body is not None:
        payload['body'] = body
    try:
        raw = await _request(nc, 'api', payload)
    except (NextcloudException, ConnectionError, Timeout) as error:
        if method != 'GET':
            raise ValueError('The WeKan action may have completed; verify it before retrying') from error
        raise
    try:
        result = json.loads(raw)
    except (ValueError, TypeError) as error:
        raise ValueError('The WeKan API returned an invalid response') from error
    if not isinstance(result, dict) or not isinstance(result.get('status'), int):
        raise ValueError('The WeKan API returned an invalid response')
    if result['status'] >= 300:
        raise ValueError(f"WeKan API returned HTTP {result['status']}: {result.get('body')}")
    if isinstance(result.get('body'), dict) and result['body'].get('error'):
        raise ValueError(f"WeKan API returned an error: {result['body']['error']}")
    return result['body']


async def get_tools(nc):
    @tool
    @always_confirm
    async def create_wekan_board(title: str) -> str:
        """Create a private WeKan board with this title, owned by the current user."""
        if not title.strip():
            raise ValueError('A board title is required')
        return json.dumps(await _api(nc, 'POST', '/api/boards', {
            'title': title, 'permission': 'private',
        }))

    @tool
    @read_only
    async def search_wekan_api(query: str) -> str:
        """Find WeKan REST API operations by words such as cards, boards, or users."""
        words = query.lower().split()
        if not words:
            raise ValueError('Enter words to search for')
        raw = await _request(nc, 'catalog')
        if not isinstance(raw, str) or len(raw) > 1024 * 1024:
            raise ValueError('The WeKan API schema is unavailable or too large')
        schema = yaml.safe_load(raw)
        if not isinstance(schema, dict) or not isinstance(schema.get('paths'), dict):
            raise ValueError('The WeKan API schema is invalid')
        matches = []
        for path, methods in schema['paths'].items():
            if not isinstance(path, str) or not path.startswith('/api/') or not isinstance(methods, dict):
                continue
            for method, operation in methods.items():
                if method.upper() not in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE') or not isinstance(operation, dict):
                    continue
                text = ' '.join([path, method, str(operation.get('operationId', '')),
                                 str(operation.get('summary', '')), ' '.join(operation.get('tags') or [])]).lower()
                if all(word in text for word in words):
                    matches.append({'method': method.upper(), 'path': path,
                                    'summary': operation.get('summary', ''),
                                    'parameters': operation.get('parameters', [])})
                    if len(matches) == 20:
                        return json.dumps({'operations': matches, 'truncated': True})
        return json.dumps({'operations': matches, 'truncated': False})

    @tool
    @always_confirm
    async def call_wekan_api(method: str, path: str, body: Optional[dict] = None) -> str:
        """Call a WeKan REST API path as the current user. Search the API first. Never include a token."""
        return json.dumps(await _api(nc, method.upper(), path, body))

    return [create_wekan_board, search_wekan_api, call_wekan_api]


async def is_available(nc):
    return bool(await nc.user)


def get_category_name():
    return 'WeKan'
