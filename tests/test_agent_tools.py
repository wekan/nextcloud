import json
import unittest

from ex_app.lib.all_tools.lib.impulse import is_always_confirmed
from ex_app.lib.all_tools.wekan import _api, get_tools
from nc_py_api import NextcloudException


class Client:
    def __init__(self, user='alice', response=None):
        self.username = user
        self.response = response
        self.requests = []

    @property
    async def user(self):
        return self.username

    async def ocs(self, method, path, *, json, timeout):
        assert timeout == 100
        self.requests.append((method, path, json))
        return self.response


class AgentToolsTest(unittest.IsolatedAsyncioTestCase):
    async def test_creation_uses_caller_and_requires_confirmation(self):
        nc = Client(response={'status_code': 200, 'body': '{"status":200,"body":{"_id":"board"}}'})
        create, search, generic = await get_tools(nc)
        self.assertTrue(is_always_confirmed(create))
        self.assertFalse(is_always_confirmed(search))
        self.assertTrue(is_always_confirmed(generic))
        self.assertEqual(json.loads(await create.ainvoke({'title': 'Test'})), {'_id': 'board'})
        method, path, body = nc.requests[0]
        self.assertEqual(method, 'POST')
        self.assertTrue(path.endswith('/apps/wekan_assistant/api/v1/request'))
        self.assertEqual(body, {'operation': 'api', 'payload': {
            'method': 'POST', 'path': '/api/boards',
            'body': {'title': 'Test', 'permission': 'private'},
        }})
        with self.assertRaisesRegex(ValueError, 'title'):
            await create.ainvoke({'title': '  '})

    async def test_missing_user_and_api_errors_are_not_success(self):
        nc = Client(user='', response={'status_code': 200, 'body': '{}'})
        with self.assertRaisesRegex(ValueError, 'signed-in'):
            await _api(nc, 'GET', '/api/user')
        self.assertEqual(nc.requests, [])
        nc.username = 'alice'
        nc.response = {'status_code': 200, 'body': '{"status":403,"body":{"error":"denied"}}'}
        with self.assertRaisesRegex(ValueError, 'HTTP 403'):
            await _api(nc, 'GET', '/api/boards')
        nc.response = {'status_code': 200, 'body': '{"status":200,"body":{"error":"invalid-field"}}'}
        with self.assertRaisesRegex(ValueError, 'invalid-field'):
            await _api(nc, 'PUT', '/api/teams/example')
        nc.response = {'status_code': 200, 'body': 'not JSON'}
        with self.assertRaisesRegex(ValueError, 'invalid response'):
            await _api(nc, 'GET', '/api/user')

    async def test_api_discovery_filters_operations(self):
        nc = Client(response={'status_code': 200, 'body': '''
paths:
  /api/boards:
    get:
      summary: List boards
  /api/users:
    get:
      summary: List users
'''})
        _, search, _ = await get_tools(nc)
        result = json.loads(await search.ainvoke({'query': 'boards'}))
        self.assertEqual([item['path'] for item in result['operations']], ['/api/boards'])
        self.assertEqual(nc.requests[0][2], {'operation': 'catalog', 'payload': {}})

    async def test_failed_write_warns_against_blind_retry(self):
        class FailingClient(Client):
            async def ocs(self, method, path, *, json, timeout):
                raise NextcloudException(408)

        with self.assertRaisesRegex(ValueError, 'may have completed.*before retrying'):
            await _api(FailingClient(), 'POST', '/api/boards', {'title': 'Test'})


if __name__ == '__main__':
    unittest.main()
