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
