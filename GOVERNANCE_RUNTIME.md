# Runtime layout and controlled handover

Environment (only these values are read by the governance package):

- `OPENBOX_BASE_URL` — exact panel origin, normally `http://192.168.1.52:3036`
- `OPENBOX_PASSWORD_FILE` — file containing the panel password, mounted read-only, mode 600
- `GOVERNANCE_DATA_DIR` — persistent state directory on `/vol1/1000/Docker/node-steward/state`
- `GOVERNANCE_BIND` — loopback listen address for the standalone governance service (optional when embedded)
- `OPENBOX_ALLOW_CONTROLLER_WRITE` — defaults false. Leave false while Open-Box native groups own routing.

## Responsibility boundary

| Layer | Owner while observe mode |
|---|---|
| Subscribe and parse subscriptions | Open-Box |
| All member health probes for existing groups | Open-Box |
| Candidate verification of a bounded shortlist | governance (shared rolling budget) |
| Routing decisions and failover | Open-Box native url-test |
| Production group rewrite | nobody; governance reports recommendations only |

When the user later approves group handover, the governance process becomes the only writer of specific `steward-*` groups. Open-Box native probe groups for the same business must then be removed or changed to manual, otherwise two probes and two routing controllers compete. The default deployment must not be described as "automatic routing management" until that handover has passed failure tests.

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
