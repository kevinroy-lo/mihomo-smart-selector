#!/usr/bin/env python3
"""Keep Open-Box groups aligned with the current Node Steward output feed.

The output subscription deliberately has Open-Box rename disabled: its source
nodes already carry the canonical names from the original Open-Box sources.
This script only reconciles group members and never sends subscription data to
the groups endpoint.
"""
import fcntl
import json
import os
import pathlib
import subprocess
import time
import urllib.request
import http.cookiejar

ROOT = pathlib.Path('/vol1/1000/Docker/node-steward')
BASE = os.environ.get('OPENBOX_BASE_URL', 'http://192.168.3.1:3036').rstrip('/')
PASSWORD_FILE = pathlib.Path(os.environ.get('OPENBOX_PASSWORD_FILE', str(ROOT / 'private/openbox-password')))
LOCK_FILE = pathlib.Path('/run/openbox-node-steward-group-sync.lock')
BACKUP_DIR = ROOT / 'backups' / 'groups-auto-sync'
ROUTE_DEV = 'enp1s0-ovs'
ROUTE_GATEWAY = '192.168.1.50'
ROUTE_TABLE = '52'
ROUTE_TARGET = '192.168.3.1/32'
RAW_PATTERNS = ('yoyapai', 'wulabing', 'spread-dev', 'ss-server', 'NodeSteward高可用 |')
MANAGED = (
    'Steward-美国-自动', 'Steward-日本-自动', 'Steward-新加坡-自动',
    'Steward-香港-自动', 'Steward-YouTube-自动', 'Steward-Spotify-自动',
    'Steward-AI-通用', 'Steward-所有-自动', '所有-手动',
    'AI 通用', '常用-自动',
)


def route_guard():
    subprocess.run(
        ['/usr/sbin/ip', 'route', 'replace', ROUTE_TARGET, 'via', ROUTE_GATEWAY,
         'dev', ROUTE_DEV, 'table', ROUTE_TABLE],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
    )


def get_json(opener, path):
    with opener.open(BASE + path, timeout=30) as response:
        return json.load(response)


def put_groups(opener, groups):
    payload = json.dumps({'groups': groups}, ensure_ascii=False).encode()
    request = urllib.request.Request(
        BASE + '/api/openbox/groups', data=payload,
        headers={'Content-Type': 'application/json'}, method='PUT',
    )
    with opener.open(request, timeout=120) as response:
        return response.status, response.read().decode('utf-8', 'replace')


def set_members(by_name, name, members, valid):
    group = by_name.get(name)
    if group is None:
        return False
    desired = list(dict.fromkeys(member for member in members if member in valid))
    changed = group.get('mode') != 'static' or group.get('members') != desired or group.get('keywords') != []
    group['mode'] = 'static'
    group['members'] = desired
    group['keywords'] = []
    group.pop('subscriptionIds', None)
    return changed


def main():
    route_guard()
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open('a+') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('SKIP lock-held', flush=True)
            return 0

        password = PASSWORD_FILE.read_text().strip()
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))
        login = urllib.request.Request(
            BASE + '/api/auth/login', data=json.dumps({'password': password}).encode(),
            headers={'Content-Type': 'application/json'},
        )
        opener.open(login, timeout=12).close()
        before = get_json(opener, '/api/openbox/groups')
        subscriptions = get_json(opener, '/api/openbox/subscriptions').get('subscriptions', [])
        output = next((item for item in subscriptions if item.get('name') == 'NodeSteward高可用'), None)
        if output is None:
            print('SKIP output-subscription-missing', flush=True)
            return 0

        nodes = [
            item for item in before.get('availableNodes', [])
            if item.get('subscription') == 'NodeSteward高可用' and item.get('name')
        ]
        all_names = list(dict.fromkeys(item['name'] for item in nodes))
        all_name_set = set(all_names)
        groups = before.get('groups', [])
        by_name = {group.get('name'): group for group in groups}
        group_names = set(by_name)
        valid = all_name_set | group_names
        changed = False

        for group in groups:
            members = group.get('members')
            if isinstance(members, list):
                clean = [member for member in members if member in valid]
                if clean != members:
                    group['members'] = clean
                    changed = True

        regions = {
            'US': [item['name'] for item in nodes if item.get('region') == '美国'],
            'JP': [item['name'] for item in nodes if item.get('region') == '日本'],
            'SG': [item['name'] for item in nodes if item.get('region') == '新加坡'],
            'HK': [item['name'] for item in nodes if item.get('region') == '香港'],
        }
        pool_path = ROOT / 'feed' / 'pool.json'
        verified_all_names = None
        try:
            pool = json.loads(pool_path.read_text())
            feed_rows_by_name = {}
            for item in pool.get('nodes', []):
                if item.get('name'):
                    feed_rows_by_name.setdefault(item['name'], []).append(item)
            verified_all_names = {
                name for name, items in feed_rows_by_name.items()
                if items and all('ALL' in (item.get('verified_policies') or []) for item in items)
            }
            # Regional/service groups intentionally retain candidate fill-ins;
            # only the aggregate ALL group is restricted to verified evidence.
            youtube = [
                name for name in all_names
                if any('YOUTUBE' in (item.get('policies') or [])
                       for item in feed_rows_by_name.get(name, []))
            ]
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            youtube = []

        # ``current.json`` also carries regional candidates used to keep each
        # regional policy at its requested size. They are not high-availability
        # evidence. The aggregate automatic group must contain only nodes that
        # passed the ALL policy. If the audit artifact is unavailable, do not
        # touch the aggregate group; an incomplete audit must never widen it.
        all_auto = (
            [name for name in all_names if name in verified_all_names]
            if verified_all_names is not None else None
        )
        if verified_all_names is not None and not all_auto:
            print('SKIP no verified ALL nodes', flush=True)
            return 0

        managed_members = [
            ('Steward-美国-自动', regions['US']),
            ('Steward-日本-自动', regions['JP']),
            ('Steward-新加坡-自动', regions['SG']),
            ('Steward-香港-自动', regions['HK']),
            ('Steward-AI-通用', regions['US'] + regions['JP']),
            ('所有-手动', all_names),
            ('AI 通用', regions['US'] + regions['JP']),
        ]
        if all_auto is not None:
            managed_members.insert(5, ('Steward-所有-自动', all_auto))

        for name, members in managed_members:
            changed = set_members(by_name, name, members, valid) or changed
        if youtube:
            changed = set_members(by_name, 'Steward-YouTube-自动', youtube, valid) or changed
            changed = set_members(by_name, 'Steward-Spotify-自动', youtube, valid) or changed

        # These two legacy business groups duplicate the Steward groups and are
        # intentionally removed. Spotify must remain a direct leaf list on its
        # Steward group so mobile clients can select the nodes themselves.
        before_count = len(groups)
        groups[:] = [group for group in groups if group.get('name') not in ('YouTube 可用', 'Spotify 可用')]
        if len(groups) != before_count:
            changed = True
        by_name = {group.get('name'): group for group in groups}
        group_names = set(by_name)
        valid = all_name_set | group_names
        changed = set_members(by_name, 'Steward-Spotify-自动', youtube, valid) or changed
        if '常用-自动' in by_name and 'Steward-所有-自动' in by_name:
            changed = set_members(by_name, '常用-自动', ['Steward-所有-自动'], valid) or changed

        # Use the same probe target and expected status as Steward's base
        # evidence. Open-Box otherwise tests a different HTTP variant and can
        # report a different health result for the same node.
        aggregate = by_name.get('Steward-所有-自动')
        if aggregate is not None:
            for field, value in (
                ('testUrl', 'https://www.gstatic.com/generate_204'),
                ('expectedStatus', '204'),
            ):
                if aggregate.get(field) != value:
                    aggregate[field] = value
                    changed = True

        if not changed:
            print('OK unchanged nodes=%d rename_enabled=%s' % (len(all_names), (output.get('renameOptions') or {}).get('enabled')), flush=True)
            return 0

        BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
        stamp = time.strftime('%Y%m%d-%H%M%S')
        backup = BACKUP_DIR / (stamp + '.json')
        backup.write_text(json.dumps(before, ensure_ascii=False, indent=2))
        os.chmod(backup, 0o600)
        status, body = put_groups(opener, groups)
        after = get_json(opener, '/api/openbox/groups')
        valid_after = {item.get('name') for item in after.get('availableNodes', [])}
        group_names_after = {item.get('name') for item in after.get('groups', [])}
        dangling = [
            (group.get('name'), member)
            for group in after.get('groups', [])
            for member in group.get('members', [])
            if member not in valid_after and member not in group_names_after
        ]
        raw = [
            item.get('name') for item in after.get('availableNodes', [])
            if any(pattern in str(item.get('name')) for pattern in RAW_PATTERNS)
        ]
        print(
            'UPDATED status=%s nodes=%d dangling=%d raw=%d backup=%s body=%s'
            % (status, len(all_names), len(dangling), len(raw), backup, body[:300]),
            flush=True,
        )
        return 0 if status == 200 and not dangling and not raw else 1


if __name__ == '__main__':
    raise SystemExit(main())
