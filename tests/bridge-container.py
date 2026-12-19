#!/usr/bin/env python3
"""Smoke-test Assistant bridge installation and authorization with Docker."""
import secrets
import subprocess
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def docker(*args, check=True):
    result = subprocess.run(['docker', *args], text=True, capture_output=True)
    if check and result.returncode:
        raise RuntimeError(f'docker {args[0]} failed: {result.stderr or result.stdout}')
    return result


for major in (32, 35):
    name = f'wekan-bridge-test-{major}-{secrets.token_hex(5)}'
    created = False
    try:
        docker('run', '-d', '--name', name, '--network', 'none', f'nextcloud:{major}-apache')
        created = True
        deadline = time.monotonic() + 180
        while True:
            result = docker('exec', '--user', 'www-data', name, 'php', 'occ', 'status', '--output=json', check=False)
            if result.returncode == 0:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError(f'Nextcloud {major} startup timed out: {result.stderr or result.stdout}')
            time.sleep(2)
        docker('exec', '--user', 'www-data', name, 'php', 'occ', 'maintenance:install',
               '--database', 'sqlite', '--admin-user', 'acceptance_admin',
               '--admin-pass', secrets.token_urlsafe(24))
        docker('exec', '--user', 'www-data', name, 'php', 'occ', 'config:system:set',
               'trusted_domains', '1', '--value=127.0.0.1')
        docker('exec', name, 'mkdir', '-p', '/var/www/html/custom_apps')
        docker('cp', str(root / 'nextcloud-app/wekan_assistant'), f'{name}:/var/www/html/custom_apps/')
        enabled = docker('exec', '--user', 'www-data', name, 'php', 'occ',
                         'app:enable', 'wekan_assistant', check=False)
        if major == 32:
            if enabled.returncode:
                raise RuntimeError(f'Nextcloud 32 bridge failed to enable: {enabled.stderr or enabled.stdout}')
        else:
            if enabled.returncode == 0 or 'not compatible' not in (enabled.stdout + enabled.stderr):
                raise RuntimeError('Nextcloud 35 unexpectedly accepted the bridge version range')
            docker('exec', name, 'php', '-r',
                   '$p="/var/www/html/custom_apps/wekan_assistant/appinfo/info.xml";'
                   'file_put_contents($p,str_replace(\'max-version="32"\',\'max-version="35"\',file_get_contents($p)));')
            docker('exec', '--user', 'www-data', name, 'php', 'occ', 'app:enable', 'wekan_assistant')
        for forged in (False, True):
            headers = ['-H', 'EX-APP-ID: context_agent', '-H', 'AUTHORIZATION-APP-API: forged'] if forged else []
            status = docker('exec', name, 'curl', '-sS', '-o', '/dev/null', '-w', '%{http_code}',
                            '-X', 'POST', '-H', 'OCS-APIRequest: true', '-H', 'Content-Type: application/json',
                            *headers, '--data', '{"operation":"catalog","payload":{}}',
                            'http://127.0.0.1/ocs/v2.php/apps/wekan_assistant/api/v1/request?format=json').stdout.strip()
            if status != '401':
                raise RuntimeError(f'Nextcloud {major} returned {status} for an unauthorized bridge request')
        print(f'PASS Nextcloud {major}: bridge version guard and unauthorized/forged requests', flush=True)
    finally:
        if created:
            docker('rm', '-f', '-v', name)
