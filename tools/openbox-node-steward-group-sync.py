#!/usr/bin/env python3
"""Keep Open-Box groups aligned with the current Node Steward output feed.

The output subscription deliberately has Open-Box rename disabled: its source
nodes already carry the canonical names from the original Open-Box sources.
This script only reconciles group members and never sends subscription data to
the groups endpoint.
"""
import fcntl
import copy
import re
import tempfile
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
ROUTE_GUARD = pathlib.Path('/root/scripts/openbox-lan-route-guard.sh')
PENDING = LOCK_FILE.with_suffix('.drop')
STEWARD_URL = os.environ.get('NODE_STEWARD_URL', 'http://192.168.3.1:8090').rstrip('/')
STEWARD_TOKEN_FILE = pathlib.Path(os.environ.get(
    'NODE_STEWARD_ENV', str(ROOT / 'config/node-steward.env')
))
RAW_PATTERNS = ('yoyapai', 'wulabing', 'spread-dev', 'ss-server', 'NodeSteward高可用 |')
OUTPUT = 'NodeSteward高可用'


def route_guard():
    # The dedicated guard owns table 52 and validates the current WAN MAC.
    try:
        return subprocess.run([str(ROUTE_GUARD), '--check'], timeout=8,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def validate(pub, now):
    if not isinstance(pub, dict):
        raise ValueError('not a publication')
    at, expiry, rev = pub.get('at'), pub.get('expires'), pub.get('revision')
    if not (type(at) is int and type(expiry) is int and 0 < at <= now + 30
            and now < expiry <= at + 1200 and isinstance(rev, str)
            and re.fullmatch('[0-9a-f]{16,64}', rev)):
        raise ValueError('stale or invalid publication')
    rows, groups, pools = pub.get('selection'), pub.get('policy_groups'), pub.get('policy_members')
    if not (isinstance(rows, list) and rows and type(pub.get('total')) is int
            and len(rows) == pub['total'] and isinstance(groups, dict) and isinstance(pools, dict)
            and set(groups) == set(pools) and groups.get('ALL') == '所有-自动' and pools['ALL']):
        raise ValueError('incomplete publication')
    names = set()
    for row in rows:
        name = row.get('name') if isinstance(row, dict) else None
        if not (isinstance(name, str) and name.strip() and name not in names
                and isinstance(row.get('verified_policies'), list)):
            raise ValueError('invalid node')
        names.add(name)
    seen = {'所有-手动', '直连', '拒绝', '专用-AI', 'DIRECT', 'REJECT'} | names
    for key, group in groups.items():
        if (not isinstance(key, str) or not key or key.upper() != key
                or not isinstance(group, str) or not group.strip() or group in seen
                or group.startswith('Steward-')):
            raise ValueError('invalid group')
        seen.add(group)
        expected = {r['name'] for r in rows if key in r['verified_policies']}
        pool = pools[key]
        if not (isinstance(pool, list) and all(isinstance(n, str) for n in pool)
                and len(pool) == len(expected) and set(pool) == expected):
            raise ValueError('unverified or duplicate policy member')
    return names


def display_name_map(pub):
    return {row['name']: row.get('openbox_name') or row['name'] for row in pub['selection']}


def panel_names(pub):
    mapping = display_name_map(pub)
    return {mapping[row['name']] for row in pub['selection']}


def wait_for_drop(pub, previous, now):
    # A single very small response is not enough to replace a working roster.
    # Confirm on a second tick, never by re-reading the same revision.
    if not previous or 2 * pub['total'] > len(previous):
        PENDING.unlink(missing_ok=True)
        return False
    try:
        p = json.loads(PENDING.read_text())
        if (p['previous'] == len(previous) and 0 <= now - p['seen'] <= 180
                and p['at'] <= pub['at']):
            return not (pub['at'] > p['at'] and pub['revision'] != p['rev'])
    except (OSError, KeyError, ValueError, TypeError):
        pass
    PENDING.write_text(json.dumps(dict(previous=len(previous), seen=now,
                                       at=pub['at'], rev=pub['revision'])))
    return True


def snapshot(before):
    # Snapshot before the first mutating request, not a reference to the edited list.
    BACKUP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    path = BACKUP_DIR / (stamp + '.json')
    body = json.dumps(before, ensure_ascii=False, separators=(',', ':')).encode()
    with tempfile.NamedTemporaryFile(dir=BACKUP_DIR, delete=False) as f:
        tmp = pathlib.Path(f.name)
        try:
            # Some NAS shares inherit owner execute bits even for mkstemp.
            os.fchmod(f.fileno(), 0o600)
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
            if tmp.read_bytes() != body or tmp.stat().st_mode & 0o777 != 0o600:
                raise OSError('backup mismatch')
            os.link(tmp, path)  # refuse to clobber an earlier same-second backup
        finally:
            tmp.unlink(missing_ok=True)
    return path


def roster(panel):
    return [item['name'] for item in panel.get('availableNodes', [])
            if item.get('subscription') == OUTPUT and item.get('name')]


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
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    last_error = None
    for attempt in range(3):
        try:
            with opener.open(request, timeout=12) as response:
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
        headers={'Content-Type': 'application/json', 'Origin': BASE, 'Referer': BASE + '/'},
        method='PUT',
    )
    with opener.open(request, timeout=120) as response:
        return response.status, response.read().decode('utf-8', 'replace')


def policy_group_keywords(policy_id, policy):
    builtins = {
        'ALL': [], 'AI': ['ai'], 'YOUTUBE': ['YouTube'], 'SPOTIFY': ['Spotify'],
        'US': ['us', 'united', '美国'], 'HK': ['hk', 'hong', '香港'],
        'JP': ['jp', 'japan', '日本'], 'SG': ['sg', 'singapore', '新加坡'],
        'TW': ['tw', 'taiwan', '台湾'],
    }
    if policy_id in builtins:
        return builtins[policy_id]
    label = str(policy.get('name') or policy_id).strip()
    return [label] if label else []


def standard_group(policy_id, group_name, policy):
    return dict(
        id='auto-policy-' + policy_id.lower(), name=group_name, type='urltest',
        kind=None, mode='dynamic', members=[], keywords=policy_group_keywords(policy_id, policy),
        testUrl='', expectedStatus='', interval='300s', tolerance=100, enabled=True,
    )


def checked_publication():
    try:
        pub = get_steward_json('/api/v1/publication')
        return pub, validate(pub, time.time())
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print('SKIP invalid-or-unavailable-publication error=%s' % type(exc).__name__, flush=True)
        return None, set()


def main():
    os.umask(0o077)
    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    with LOCK_FILE.open('a+') as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('SKIP lock-held', flush=True)
            return 0

        if not route_guard():
            print('SKIP route-not-verified', flush=True)
            return 1
        publication, published_names = checked_publication()
        if not publication:
            return 1
        name_map = display_name_map(publication)
        published_display = panel_names(publication)
        password = PASSWORD_FILE.read_text().strip()
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(jar))
        login = urllib.request.Request(
            BASE + '/api/auth/login', data=json.dumps({'password': password}).encode(),
            headers={'Content-Type': 'application/json', 'Origin': BASE, 'Referer': BASE + '/'},
        )
        opener.open(login, timeout=12).close()
        before = get_json(opener, '/api/openbox/groups')
        subscriptions = get_json(opener, '/api/openbox/subscriptions').get('subscriptions', [])
        outputs = [s for s in subscriptions if s.get('name') == OUTPUT]
        if (len(outputs) != 1 or outputs[0].get('enabled') is not True or not outputs[0].get('id')
                or (outputs[0].get('renameOptions') or {}).get('enabled')):
            print('SKIP unexpected-output-subscription', flush=True)
            return 1
        output = outputs[0]
        if not before.get('groups') or len(roster(before)) != len(set(roster(before))):
            print('SKIP incomplete-panel', flush=True)
            return 1
        backup = None
        previous = set(roster(before))
        if wait_for_drop(publication, previous, time.time()):
            print('HOLD confirming-drop previous=%d new=%d' % (len(previous), len(published_names)), flush=True)
            return 0
        if published_display != previous:
            backup = snapshot(before)
            try:
                validate(publication, time.time())
                refresh_request = urllib.request.Request(
                    BASE + '/api/openbox/subscriptions/' + str(output['id']) + '/refresh',
                    data=b'{}',
                    headers={'Content-Type': 'application/json', 'Origin': BASE, 'Referer': BASE + '/'},
                    method='POST',
                )
                with opener.open(refresh_request, timeout=180) as response:
                    refresh_result = json.load(response)
                before = get_json(opener, '/api/openbox/groups')
                publication, published_names = checked_publication()
                if not publication:
                    return 1
                name_map = display_name_map(publication)
                published_display = panel_names(publication)
                print('REFRESH output-subscription nodeCount=%s changed=%s' %
                      (refresh_result.get('nodeCount'), refresh_result.get('changed')), flush=True)
            except (OSError, ValueError, urllib.error.HTTPError) as exc:
                print('SKIP output-subscription-refresh error=%s' % type(exc).__name__, flush=True)
                return 1
        all_names = roster(before)
        if set(all_names) != published_display or len(all_names) != len(published_display):
            print('SKIP output-subscription-not-refreshed published=%d available=%d' %
                  (len(published_display), len(all_names)), flush=True)
            return 1
        groups = copy.deepcopy(before.get('groups') or [])
        by_name = {group.get('name'): group for group in groups}
        policy_groups = publication['policy_groups']
        policy_members = publication['policy_members']
        if (not groups or len(groups) != len(by_name) or '所有-手动' not in by_name
                or any(by_name[name].get('type') != 'urltest' for name in policy_groups.values()
                       if name in by_name)):
            print('SKIP unsafe-group-target', flush=True)
            return 1
        changed = False
        policy_specs = {str(item.get('id') or '').upper(): item for item in (publication.get('policies') or [])}
        for policy_id, group_name in policy_groups.items():
            if not isinstance(group_name, str) or not group_name or group_name.startswith('Steward-'):
                print('SKIP invalid-policy-group', flush=True)
                return 0
            if group_name not in by_name:
                group = standard_group(policy_id, group_name, policy_specs.get(policy_id, {}))
                groups.append(group)
                by_name[group_name] = group
                changed = True

        # Bind every managed auto group to the current publication roster.
        # Dynamic keyword groups otherwise re-expand stale/unrelated nodes and
        # make Open-Box probe the candidate directory instead of the feed.
        for policy_id, group_name in policy_groups.items():
            group = by_name[group_name]
            members = [name_map.get(name, name) for name in policy_members[policy_id]]
            # URLTest order alone must not force an apply and restart health checks.
            if sorted(group.get('members') or []) != sorted(members):
                group['members'] = members
                changed = True
            if group.get('mode') != 'static':
                group['mode'] = 'static'
                changed = True
            if group.get('keywords'):
                group['keywords'] = []
                changed = True
            if group.get('type') == 'urltest':
                test_url = (
                    'https://www.youtube.com/generate_204'
                    if policy_id == 'YOUTUBE'
                    else 'https://www.gstatic.com/generate_204'
                )
                for field, value in (
                    ('interval', '600s'), ('tolerance', 100),
                    ('testUrl', test_url), ('expectedStatus', '204'),
                ):
                    if group.get(field) != value:
                        group[field] = value
                        changed = True

        # The manual selector is a view of the same current publication.
        if by_name.get('所有-手动') is not None:
            if sorted(by_name['所有-手动'].get('members') or []) != sorted(all_names):
                by_name['所有-手动']['members'] = all_names
                changed = True

        if not changed:
            print('OK unchanged nodes=%d rename_enabled=%s gate=v2' % (len(all_names), (output.get('renameOptions') or {}).get('enabled')), flush=True)
            return 0

        # The panel PUT replaces all groups. Don't overwrite edits made since the GET.
        latest = get_json(opener, '/api/openbox/groups')
        if latest.get('groups') != before.get('groups') or sorted(roster(latest)) != sorted(all_names):
            print('SKIP concurrent-panel-change', flush=True)
            return 1
        current, current_names = checked_publication()
        if (current_names != published_names or current['policy_groups'] != policy_groups
                or current['policy_members'] != policy_members):
            print('SKIP publication-changed-during-sync', flush=True)
            return 1
        if backup is None:
            backup = snapshot(before)
        validate(current, time.time())
        status, _ = put_groups(opener, groups)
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
        expected = dict(zip(policy_groups.values(), (
            [name_map.get(name, name) for name in policy_members[k]] for k in policy_groups)))
        expected['所有-手动'] = all_names
        actual = {r['name']: r.get('members') or [] for r in after.get('groups', [])}
        mismatch = sum(k not in actual or sorted(actual[k]) != sorted(v) for k, v in expected.items())
        mismatch += sorted(roster(after)) != sorted(all_names)
        print('UPDATED status=%s nodes=%d dangling=%d raw=%d backup=%s mismatch=%d gate=v2'
              % (status, len(all_names), len(dangling), len(raw), backup, mismatch), flush=True)
        return 0 if status == 200 and not dangling and not raw and not mismatch else 1


if __name__ == '__main__':
    raise SystemExit(main())
