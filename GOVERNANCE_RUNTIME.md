# Runtime layout and controlled handover

## Node Steward build and subscription service

Use this repository's `node-steward` branch. The Vue application lives in `web/`. Vite writes the tracked Go embed tree in `internal/api/static/`. Commit regenerated assets alongside changes in `web/`. The API and download handler live in `internal/api/` and `internal/feed/`. The separate Python service lives in `publisher/`.

Build from the repository root with Go 1.27.4, Node 22.23.1, the pnpm version specified in `web/package.json`, Python 3.11 and PyYAML. Use a resource-limited build environment on shared hosts. Set `STEWARD_CORE` to the absolute path to a compatible Mihomo executable for the integration tests.

```sh
(cd web && pnpm install --frozen-lockfile && node build/test.mjs && ./node_modules/.bin/vue-tsc --noEmit && ./node_modules/.bin/vite build)
export CGO_ENABLED=0 GOMAXPROCS=1
go build -p 1 -buildvcs=false -trimpath -ldflags '-s -w' -o bin/node-steward ./cmd/mihomo-smart-selector
go test -p 1 ./...
python3 -B -m unittest discover -s publisher -p 'test_*.py'
```

The NAS Compose file uses external paths under `/vol1/1000/Docker/node-steward`. Building does not deploy. The panel mounts `bin/node-steward`. The feed service mounts `feed/publisher/` containing `worker.py`, `pools.py` and `subgate_codec.py` from `publisher/`. Keep configuration, source links, feed keys, snapshots and state outside Git. The panel reads `/feed` and writes only `/feed/managed`. Preserve `managed/sources.json`, `openbox.key` and `sr.key` on upgrades.

Provision `config/node-steward.env` and `config/governance-share.env` privately before validating `docker compose -p node-steward -f docker-compose.steward.yml config --quiet`. The latter supplies `GOVERNANCE_SHARE_TOKEN` and should be readable only by the Compose operator. Never commit the expanded configuration.

The standalone publisher includes a codec adapted from `subweb/deploy/gateway/app.py` (source SHA-256 prefix `81c1e3ad6028`). See `publisher/COPYING` for the GPLv3 terms for the publisher. The Go and Vue application retains its existing license.

## Governance configuration

Environment (only these values are read by the governance package):

- `OPENBOX_BASE_URL` — exact panel origin, normally `http://iStoreOS:3036`（iStore WAN 是光猫 DHCP，IP 会漂，用主机名）
- `OPENBOX_PASSWORD_FILE` — file containing the panel password, mounted read-only, mode 600
- `GOVERNANCE_DATA_DIR` — persistent state directory on `/vol1/1000/Docker/node-steward/state`
- `GOVERNANCE_BIND` — loopback listen address for the standalone governance service (optional when embedded)
- `OPENBOX_ALLOW_CONTROLLER_WRITE` — defaults false. Leave false while Open-Box native groups own routing.
- `OPENBOX_DISABLED_SOURCE_REFRESH` — host-side scheduler setting; original Open-Box source subscriptions can remain `enabled=false` so their nodes stay out of the kernel while `/root/scripts/openbox-disabled-subscription-refresh.py` calls the official refresh endpoint and keeps their cached content current for Steward.
- `OPENBOX_GROUP_SYNC` — `/root/scripts/openbox-node-steward-group-sync.py` reconciles managed groups from the current `NodeSteward高可用` catalog. `Steward-所有-自动` is a high-availability group and only accepts names whose every matching `pool.json` row has `verified_policies` containing `ALL`; regional groups may retain candidate fill-ins while they are being replenished.

## Disabled source subscriptions and automatic updates

Open-Box's `enabled` flag controls kernel loading, not whether Steward may read the subscription record. Keep original upstream subscriptions disabled to protect the router from loading the full catalog, but refresh them from the host scheduler:

```text
*/10 * * * * sleep 35; /root/scripts/openbox-disabled-subscription-refresh.py >> /var/log/openbox-disabled-subscription-refresh.log 2>&1
```

The scheduler preserves `enabled=false`, fills a conservative six-hour `autoUpdate` schedule for disabled URL sources that have no schedule, refreshes at most four sources per run, records success/error state in `/vol1/1000/Docker/node-steward/state/openbox-subscription-refresh.json`, and backs up the subscription snapshot before schedule changes. Local `content` subscriptions are skipped because they have no remote URL. Upstream HTTP 403/410 responses are recorded as source errors and retried with a ten-minute backoff; they do not disable or delete the source.

The publisher continues to read the refreshed disabled records through Open-Box preview/node-share. Verify both layers after changing the scheduler: the source `updatedAt/nodeCount`, then Feed `state.json/current.json` and the Open-Box canonical-name scan. Do not enable all original subscriptions as a workaround; that reintroduces the full upstream catalog into the Open-Box kernel.

## High-availability boundary

`candidate_policies` means the node is a regional or service replacement candidate. It is not a successful health result. `verified_policies` records a fresh successful probe for the named policy. The one-minute group reconciler copies candidates into regional groups while each pool is being replenished, but it filters `Steward-所有-自动` to strict `ALL` verification. The aggregate group also uses `https://www.gstatic.com/generate_204` with expected status `204`, matching Steward's base probe. After each Feed rotation, verify the group member count, `alive` state, group delay response, and `NON_STRICT=[]` before treating the group as high availability.

## Responsibility boundary

| Layer | Owner while observe mode |
|---|---|
| Subscribe and parse subscriptions | Open-Box |
| All member health probes for existing groups | Open-Box |
| Candidate verification of a bounded shortlist | governance (shared rolling budget) |
| Managed Steward group membership | `/root/scripts/openbox-node-steward-group-sync.py` from Feed evidence; only the managed groups are written |
| Routing decisions and failover | Open-Box native url-test |
| Subscription/profile rewrite | nobody; the group reconciler does not rewrite subscriptions or routing policies |

The host reconciler is limited to the managed Steward static groups. It removes dangling members, keeps canonical names, applies the strict `ALL` verification boundary to `Steward-所有-自动`, and aligns that group's probe target. Open-Box remains the component that runs url-test and chooses the active node.


## Bounded operation

- At most one candidate probe at a time; new requests deduplicated; pending limited to 32.
- Rolling budget default 12 probes per minute, shared by discovery, manual retry and policy maintenance.
- If Open-Box background queue is high, discovery is deferred and marked deferred — never interpreted as node failure.
- Failure backoff with jitter; recovery probing half-open. Source failure keeps the last valid catalog.
- Every result has a timestamp; "healthy" means a fresh successful probe, not `alive` default.

## API

Base `/api/v1/governance`; see `GOVERNANCE_CONTRACT.md`. The panel is read-only about routing. `POST /reconcile` triggers directory reconciliation. `POST /probe` re-verifies one candidate within the same budget. Settings and policy choices are recommendations; production group writes are not exposed in this build.

## Verification and rollback

Test against an isolated fake Open-Box endpoint for add/remove/failure/empty/rename/budget/pause/restart. For real deployment, verify the dashboard numbers against direct Open-Box snapshots. To roll back, stop the `node-steward` container; no Open-Box group or subscription is modified by this phase. Preserve `/vol1/1000/Docker/node-steward/config` backup before any later production handover.
