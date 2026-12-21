#!/usr/bin/env python3
"""Keep Open-Box groups aligned with the current Node Steward output feed.

The output subscription deliberately has Open-Box rename disabled: its source
nodes already carry the canonical names from the original Open-Box sources.
This script only reconciles group members and never sends subscription data to
the groups endpoint.
"""
import fcntl
import copy
import json
import os
import pathlib
import subprocess
import time
import urllib.request
import urllib.error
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
STEWARD_URL = os.environ.get('NODE_STEWARD_URL', 'http://192.168.3.1:8090').rstrip('/')
STEWARD_TOKEN_FILE = pathlib.Path(os.environ.get(
    'NODE_STEWARD_ENV', str(ROOT / 'config/node-steward.env')
))
RAW_PATTERNS = ('yoyapai', 'wulabing', 'spread-dev', 'ss-server', 'NodeSteward高可用 |')
MANAGED = (
    'Steward-美国-自动', 'Steward-日本-自动', 'Steward-新加坡-自动',
    'Steward-香港-自动', 'Steward-台湾-自动', 'Steward-YouTube-自动', 'Steward-Spotify-自动',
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


def steward_token():
    for line in STEWARD_TOKEN_FILE.read_text().splitlines():
        if line.startswith('NODE_STEWARD_TOKEN='):
            return line.split('=', 1)[1].strip()
    raise RuntimeError('NODE_STEWARD_TOKEN missing')


def get_steward_json(path):
    request = urllib.request.Request(
        STEWARD_URL + path,
        headers={'Authorization': 'Bearer ' + steward_token(), 'Accept': 'application/json'},
    )
    last_error = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code != 503 or attempt == 2:
                raise
            time.sleep(attempt + 1)
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            if attempt == 2:
                raise
            time.sleep(attempt + 1)
    raise last_error or RuntimeError('Steward API read failed')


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

        groups = before.get('groups', [])
        if not any(group.get('name') == 'Steward-台湾-自动' for group in groups):
            template = next((group for group in groups if group.get('name') == 'Steward-香港-自动'), None)
            if template:
                taiwan = copy.deepcopy(template)
                taiwan['id'] = 'steward-auto-tw-urltest-' + str(int(time.time() * 1000))
                taiwan['name'] = 'Steward-台湾-自动'
                taiwan['members'] = []
                groups.append(taiwan)

        nodes = [
            item for item in before.get('availableNodes', [])
            if item.get('subscription') == 'NodeSteward高可用' and item.get('name')
        ]
        available_names = {item['name'] for item in nodes}
        try:
            publication = get_steward_json('/api/v1/publication')
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 503):
                print('SKIP publication-unavailable status=%s' % exc.code, flush=True)
                return 0
            raise
        except (urllib.error.URLError, TimeoutError) as exc:
            print('SKIP steward-unreachable error=%s' % type(exc).__name__, flush=True)
            return 0
        published_rows = [item for item in publication.get('selection', [])
                          if isinstance(item, dict) and item.get('name')]
        if not published_rows:
            print('SKIP publication-empty', flush=True)
            return 0
        policy_groups = publication.get('policy_groups')
        policy_members = publication.get('policy_members')
        if policy_groups is None or policy_members is None:
            # Older manifests expose only selection rows; retain a safe bridge
            # until the publisher emits the explicit roster fields.
            policy_groups = {
                'ALL': 'Steward-所有-自动', 'AI': 'Steward-AI-通用',
                'YOUTUBE': 'Steward-YouTube-自动', 'SPOTIFY': 'Steward-Spotify-自动',
                'US': 'Steward-美国-自动', 'HK': 'Steward-香港-自动',
                'JP': 'Steward-日本-自动', 'SG': 'Steward-新加坡-自动',
                'TW': 'Steward-台湾-自动',
            }
            policy_members = {policy_id: [] for policy_id in policy_groups}
            for row in published_rows:
                verified = set(row.get('verified_policies') or [])
                for policy_id in policy_groups:
                    if policy_id in verified or (policy_id == 'AI' and row.get('region') in ('US', 'JP')):
                        policy_members[policy_id].append(row['name'])
        if not isinstance(policy_groups, dict) or not isinstance(policy_members, dict):
            print('SKIP invalid-policy-membership', flush=True)
            return 0
        published_names = {row['name'] for row in published_rows}
        if any(name not in available_names for name in published_names):
            try:
                refresh_request = urllib.request.Request(
                    BASE + '/api/openbox/subscriptions/' + str(output['id']) + '/refresh',
                    data=b'{}', headers={'Content-Type': 'application/json'}, method='POST',
                )
                with opener.open(refresh_request, timeout=180) as response:
                    refresh_result = json.load(response)
                before = get_json(opener, '/api/openbox/groups')
                groups = before.get('groups', [])
                nodes = [
                    item for item in before.get('availableNodes', [])
                    if item.get('subscription') == 'NodeSteward高可用' and item.get('name')
                ]
                available_names = {item['name'] for item in nodes}
                print('REFRESH output-subscription nodeCount=%s changed=%s' %
                      (refresh_result.get('nodeCount'), refresh_result.get('changed')), flush=True)
            except (OSError, ValueError, urllib.error.HTTPError) as exc:
                print('SKIP output-subscription-refresh error=%s' % type(exc).__name__, flush=True)
                return 0
        if any(name not in available_names for name in published_names):
            print('SKIP output-subscription-not-refreshed published=%d available=%d' %
                  (len(published_names), len(available_names)), flush=True)
            return 0
        nodes = [item for item in nodes if item['name'] in published_names]
        all_names = list(dict.fromkeys(item['name'] for item in nodes))
        all_name_set = set(all_names)
        for policy_id, group_name in policy_groups.items():
            if not isinstance(group_name, str) or not group_name.startswith('Steward-'):
                print('SKIP invalid-policy-group', flush=True)
                return 0
            if not any(group.get('name') == group_name for group in groups):
                template = next((group for group in groups
                                 if group.get('name') == 'Steward-香港-自动'
                                 or (group.get('type') == 'urltest' and group.get('mode') in ('static', 'dynamic'))), None)
                if template:
                    managed_group = copy.deepcopy(template)
                    managed_group['id'] = 'steward-policy-' + str(policy_id).lower()
                    managed_group['name'] = group_name
                    managed_group['members'] = []
                    groups.append(managed_group)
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

        row_by_name = {item['name']: item for item in published_rows}
        regions = {
            code: [name for name in all_names if row_by_name[name].get('region') == code]
            for code in ('US', 'JP', 'SG', 'HK', 'TW')
        }
        policy_groups = {str(key).upper(): value for key, value in policy_groups.items()}
        member_names = {}
        for policy_id, members in policy_members.items():
            if policy_id not in policy_groups or not isinstance(members, list):
                continue
            member_names[policy_id.upper()] = [name for name in members if name in all_name_set]
        if 'ALL' in policy_groups and not member_names.get('ALL'):
            print('SKIP no verified ALL nodes', flush=True)
            return 0

        for policy_id, group_name in policy_groups.items():
            members = member_names.get(policy_id, [])
            if policy_id == 'AI' and not members:
                members = regions['US'] + regions['JP']
            changed = set_members(by_name, group_name, members, valid) or changed

        managed_members = [
            ('所有-手动', all_names),
            ('AI 通用', regions['US'] + regions['JP']),
        ]
        for name, members in managed_members:
            changed = set_members(by_name, name, members, valid) or changed

        # Keep legacy business groups aligned with their corresponding policy ID.
        if 'YOUTUBE' in policy_groups and 'SPOTIFY' not in policy_groups:
            changed = set_members(by_name, 'Steward-Spotify-自动', member_names.get('YOUTUBE', []), valid) or changed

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
