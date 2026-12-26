# Steward Publisher

`publisher/` is the standalone Python feed worker used by `node-steward-feed`.
It reads managed source definitions, probes a bounded candidate set with Mihomo,
and writes the public feed artifacts under the external feed directory.

## Module boundaries

- `worker.py` — scheduler, source refresh, Open-Box preview/node-share bridge,
  probe execution, batch handoff, and feed publication.
- `pools.py` — node validation, health evidence, ranking, policy selection, and
  the redacted pool view.
- `formats.py` — Clash, sing-box, and share-link payload parsing.
- `subgate_codec.py` — conversion of validated proxies to client subscription
  links.
- `test_*.py` — parser, scheduler, publication, and Open-Box integration tests.

Open-Box canonical node names are preserved at the preview `tag` boundary.
The worker must never publish an upstream raw node name after preview or
node-share failure. Local content subscriptions and URL subscriptions use the
same preview/share path.

## Guarded first probes (HA V2, phase 1)

`STEWARD_EXPLORATION` affects only automatic scheduling, after the manual batch.

- `off` (default, also unknown values): original scheduler and state format.
- `shadow`: calculate proposed swaps, execute only the original jobs. No second probe batch.
- `on`: replace at most two successful service rechecks with previously untested
  connections. Never remove a base job. Leave at least four service jobs when
  borrowing, and only lend results with at least 30 minutes of validity left.

Additional jobs exclude tested or already scheduled connection aliases, cooling
and recovering sources, and sources too close to the failure breaker. Prefer
sources with fewer first probes this tick, rotate ties by minute, and prefer
underrepresented regions. Every fifth minute the first opportunity prefers an
unclassified candidate in the selected source. Existing failure backoff,
probe budget, workers, evidence expiry and publication gates are unchanged.

In shadow/on, `state.json` → `scheduler.exploration` and the aggregate `scheduler:`
log line show `mode`, `proposed`, `applied` and optionally an error class. Applied
swaps are counted in `discovery`, not added to it again. They count scheduled
attempts, not successes. Compare service availability, source breaker trips,
actual first probes and worker duration before enabling. To revert, set `off`
in the Feed environment and restart only that worker. With Docker Compose,
quote `"off"` and recreate just the Feed service (`up -d --no-deps --no-build
--pull never --force-recreate <feed-service>`); `restart` alone keeps the old
environment. Verify the next publication; never restore stale probe state.

## HA V2 phases 2 and 3

`STEWARD_HA_PHASES=on` enables both ranking and diversity. The existing tier and policy gates still apply. Within each tier, prefer the least represented source, then the least represented dial server, then lower HA scores (recent success, cumulative success, median latency, P90 and a Wilson lower bound). Reusing a server is allowed when necessary. A normalized server address does not establish exit IP or ASN independence. Tier-1 nodes remain top-up only under the existing `PUBLISH_MIN_FILL` rule (default 2): after tier-2 selection, they are considered only while fewer than 2 nodes are selected. They do not fill a larger deficit to configured `keep` after tier-2 candidates are exhausted. Changing `STEWARD_HA_PHASES` requires recreating the Feed.

The phase 2 grade (S, A, B, C, D) is audit metadata. It does not turn a node into a published node and does not lower any publication gate. Recreate the Feed after changing the variable, then verify a fresh publication, policy member equality and the three consumer endpoints.

## Local verification

Run from the repository root with the compatible Mihomo binary:

```bash
STEWARD_CORE="$PWD/.tools/mihomo" \
  python3 -m unittest discover -s publisher -p 'test_*.py' -q
```

The feed service reads runtime configuration and credentials from the external
`/vol1/1000/Docker/node-steward` deployment directory. Do not copy runtime
`state.json`, subscription keys, passwords, or generated feed files into this
repository.
