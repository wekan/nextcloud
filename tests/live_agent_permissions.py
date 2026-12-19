import asyncio
import json
import sys

from nc_py_api import AsyncNextcloudApp

from ex_app.lib.all_tools.wekan import _api
from ex_app.lib.nc_clients import _close_async


async def main(user_name, admin_name):
    if not user_name.startswith('wekan-agent-test-') or user_name == admin_name:
        raise ValueError('Use a uniquely created temporary wekan-agent-test- user')
    admin = AsyncNextcloudApp()
    user = AsyncNextcloudApp()
    boards = []
    user_id = None
    try:
        await admin.set_user(admin_name)
        await user.set_user(user_name)
        user_id = (await _api(user, 'GET', '/api/user'))['_id']
        admin_id = (await _api(admin, 'GET', '/api/user'))['_id']
        forged = await user.ocs('POST', '/ocs/v2.php/apps/wekan_assistant/api/v1/request', json={
            'operation': 'api', 'userId': admin_name,
            'payload': {'method': 'GET', 'path': '/api/user', 'userId': admin_name},
        }, timeout=100)
        assert json.loads(forged['body'])['body']['_id'] == user_id, 'Model-supplied identity was trusted'
        for path in ('/api/boards', '/api/users/' + admin_id):
            try:
                await _api(user, 'GET', path)
            except ValueError as error:
                assert 'HTTP 403' in str(error) or 'HTTP 401' in str(error), str(error)
            else:
                raise AssertionError('Ordinary user was allowed an administrative operation')
        board_id = (await _api(user, 'POST', '/api/boards', {
            'title': 'Assistant permission test', 'permission': 'private',
        }))['_id']
        boards.append((user, board_id))
        board = await _api(user, 'GET', '/api/boards/' + board_id)
        assert any(member.get('userId') == user_id and member.get('isAdmin')
                   for member in board['members']), 'User did not own board'
        other_id = (await _api(admin, 'POST', '/api/boards', {
            'title': 'Assistant isolation test', 'permission': 'private',
        }))['_id']
        boards.append((admin, other_id))
        try:
            await _api(user, 'GET', '/api/boards/' + other_id)
        except ValueError as error:
            assert 'HTTP 403' in str(error) or 'HTTP 404' in str(error), str(error)
        else:
            raise AssertionError('User accessed another user’s private board')
        print('PASS: board ownership, administrator denial, and private-board isolation')
    finally:
        cleanup_errors = []
        for owner, board_id in boards:
            try:
                await _api(owner, 'DELETE', '/api/boards/' + board_id)
            except Exception as error:
                cleanup_errors.append(f'board {board_id}: {error}')
        if user_id:
            try:
                await _api(admin, 'DELETE', '/api/users/' + user_id)
            except Exception as error:
                cleanup_errors.append(f'user {user_id}: {error}')
        await _close_async(user)
        await _close_async(admin)
        if cleanup_errors:
            raise RuntimeError('Test cleanup failed: ' + '; '.join(cleanup_errors))


if __name__ == '__main__':
    asyncio.run(main(sys.argv[1], sys.argv[2]))
