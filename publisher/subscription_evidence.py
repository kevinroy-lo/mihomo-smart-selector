"""Stable Open-Box subscription provenance and base evidence helpers.

This module is deliberately independent of publication policy and transport
conversion.  It lets callers attach subscription IDs to pool rows and expose a
small, credential-free node evidence list for each Open-Box subscription.

The cache key is not used as a user-facing identity: it includes the source
identity and the display name.  ``connection_fingerprint`` removes the display
name and hashes the remaining connection material, so a rename does not change
identity while TLS/transport/auth changes do.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

try:  # package import
    from .pools import current_base, publish_tier
except ImportError:  # direct publisher/PYTHONPATH import
    from pools import current_base, publish_tier


_PRESENTATION_FIELDS = frozenset({"name"})


def _text_id(value: Any) -> str:
    """Return a trimmed ID string, rejecting empty and boolean values."""

    if value is None or isinstance(value, bool):
        return ""
    value = str(value).strip()
    return value


def subscription_ids(source: Mapping[str, Any] | None, key: Any) -> list[str]:
    """Return stable, deduplicated Open-Box subscription IDs for ``key``.

    ``subscription_nodes`` historically stored either one string or a list of
    owners.  A node can belong to several subscriptions after config
    fingerprint deduplication, so callers must retain every owner.  Sorting
    makes the result stable even if a refresh returns owners in a different
    order.  No node configuration or subscription URL is returned.
    """

    if not isinstance(source, Mapping):
        return []
    owners = (source.get("subscription_nodes") or {}).get(key)
    if isinstance(owners, (str, int)) and not isinstance(owners, bool):
        owners = [owners]
    if not isinstance(owners, (list, tuple, set, frozenset)):
        return []
    return sorted({_text_id(owner) for owner in owners if _text_id(owner)})


def connection_fingerprint(proxy: Mapping[str, Any]) -> str:
    """Hash connection material while ignoring the display name.

    The serialization matches ``pools.proxy_ident``.  It intentionally keeps
    TLS server name, certificate policy, transport, credentials and protocol
    fields in the hash; those fields are never returned by this helper, but a
    change in any of them must produce a different identity.
    """

    material = dict(proxy)
    for field in _PRESENTATION_FIELDS:
        material.pop(field, None)
    encoded = json.dumps(material, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _as_int(value: Any, default: int = 0) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return default
    return result


def _base_summary(evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    """Summarize the actual base probe state without trusting UI row fields.

    New state stores attempt counts at ``metrics.base.attempts`` while the
    compact ``base`` row only carries ``ms``, ``at``, ``fail`` and generation.
    Recent samples and the compact row are compatibility fallbacks for older
    state files.  The result is safe to serialize into a metrics response.
    """

    evidence = evidence if isinstance(evidence, Mapping) else {}
    metrics = evidence.get("metrics")
    base_metrics = metrics.get("base") if isinstance(metrics, Mapping) else None
    base_metrics = base_metrics if isinstance(base_metrics, Mapping) else {}
    recent_map = evidence.get("recent")
    recent = recent_map.get("base") if isinstance(recent_map, Mapping) else None
    recent = recent if isinstance(recent, list) else []
    samples = evidence.get("samples")
    samples = samples if isinstance(samples, list) else []
    base = evidence.get("base")
    base = base if isinstance(base, Mapping) else {}

    metric_attempts = base_metrics.get("attempts")
    if metric_attempts is not None:
        attempts = max(0, _as_int(metric_attempts))
        attempts_source = "metrics.base.attempts"
        # A bounded recent window may still contain a sample when a partially
        # written state row has not updated the metric yet. Never call that
        # node untested when the sample is present.
        attempts = max(attempts, len(recent), len(samples))
    elif recent:
        attempts = len(recent)
        attempts_source = "recent.base"
    elif samples:
        attempts = len(samples)
        attempts_source = "samples"
    elif base.get("at") is not None:
        # Compatibility for old snapshots that only had the compact row.
        attempts = 1
        attempts_source = "base"
    else:
        attempts = 0
        attempts_source = "none"

    metric_successes = base_metrics.get("successes")
    if metric_successes is not None:
        successes = max(0, _as_int(metric_successes))
    else:
        values = recent or samples
        successes = sum(
            isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
            for value in values
        )

    last_at = _as_int(base_metrics.get("last_at"), _as_int(base.get("at")))
    last_ms = _as_int(base_metrics.get("last_ms"), _as_int(base.get("ms")))
    consecutive_failures = max(
        0,
        _as_int(base_metrics.get("consecutive_failures"), _as_int(base.get("fail"))),
    )
    return {
        "tested": attempts > 0,
        "attempts": attempts,
        "attempts_source": attempts_source,
        "successes": successes,
        "last_at": last_at,
        "last_ms": last_ms,
        "consecutive_failures": consecutive_failures,
        "generation": _as_int(base.get("generation")),
    }


def _cache_item(source: Mapping[str, Any], key: str) -> tuple[Mapping[str, Any], str] | None:
    cache = source.get("cache")
    item = cache.get(key) if isinstance(cache, Mapping) else None
    if not isinstance(item, (list, tuple)) or len(item) < 3:
        return None
    proxy = item[1]
    if not isinstance(proxy, Mapping):
        return None
    return proxy, str(item[2] or "")


def _selection_index(selection: Any) -> dict[str, Mapping[str, Any]]:
    if isinstance(selection, Mapping):
        return {
            str(key): value
            for key, value in selection.items()
            if isinstance(value, Mapping)
        }
    if not isinstance(selection, Sequence) or isinstance(selection, (str, bytes, bytearray)):
        return {}
    result: dict[str, Mapping[str, Any]] = {}
    for row in selection:
        if not isinstance(row, Mapping) or not row.get("key"):
            continue
        result[str(row["key"])] = row
    return result


def _subscription_order(source: Mapping[str, Any]) -> list[str]:
    metadata = source.get("subscriptions")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    owners = source.get("subscription_nodes")
    owners = owners if isinstance(owners, Mapping) else {}
    all_ids = {_text_id(value) for value in metadata}
    for key in owners:
        all_ids.update(subscription_ids(source, key))
    all_ids.discard("")

    def sort_key(sub_id: str) -> tuple[str, str]:
        info = metadata.get(sub_id)
        name = info.get("name") if isinstance(info, Mapping) else ""
        return (str(name or ""), sub_id)

    return sorted(all_ids, key=sort_key)


def subscription_evidence_rows(
    source: Mapping[str, Any],
    state_nodes: Mapping[str, Any],
    now: int | float | None = None,
    subscription_id: str | None = None,
    selection: Any = None,
) -> list[dict[str, Any]]:
    """Return safe per-node evidence rows for one subscription.

    Rows are sourced from the current Open-Box-derived cache and the actual
    ``state.nodes`` evidence.  They include stable fingerprints, names,
    regions, all owner IDs, base metrics, tier and publication attribution;
    they never include proxy fields, URLs, passwords or other connection
    material.
    """

    if not isinstance(source, Mapping):
        return []
    if isinstance(state_nodes, Mapping) and isinstance(state_nodes.get("nodes"), Mapping):
        state_nodes = state_nodes["nodes"]
    if not isinstance(state_nodes, Mapping):
        state_nodes = {}
    now = int(time.time()) if now is None else int(now)
    wanted = _text_id(subscription_id) if subscription_id is not None else ""
    selected = _selection_index(selection)
    cache = source.get("cache")
    if not isinstance(cache, Mapping):
        return []

    rows: list[dict[str, Any]] = []
    for raw_key in sorted(cache, key=str):
        key = str(raw_key)
        owners = subscription_ids(source, raw_key)
        if wanted and wanted not in owners:
            continue
        item = _cache_item(source, raw_key)
        if item is None:
            continue
        proxy, region = item
        evidence = state_nodes.get(raw_key)
        if evidence is None:
            evidence = state_nodes.get(key, {})
        evidence = evidence if isinstance(evidence, Mapping) else {}
        base = _base_summary(evidence)
        try:
            healthy = not bool(source.get("level")) and bool(current_base(source, evidence, now))
        except (AttributeError, KeyError, TypeError, ValueError):
            healthy = False
        try:
            tier = int(publish_tier(source, evidence, now))
        except (AttributeError, KeyError, TypeError, ValueError):
            tier = 0
        selected_row = selected.get(key) or selected.get(str(raw_key))
        verified = sorted(
            {
                _text_id(value)
                for value in (selected_row.get("verified_policies", []) if selected_row else [])
                if _text_id(value)
            }
        )
        row: dict[str, Any] = {
            # Match the existing pool_view row identity without exposing the
            # full internal cache key or any proxy material.
            "id": key[:16],
            "fingerprint": connection_fingerprint(proxy),
            "name": str(proxy.get("name") or "")[:160],
            "region": region,
            "subscription_ids": owners,
            "base": base,
            "healthy": healthy,
            "tier": tier,
            "published": selected_row is not None,
            "verified_policies": verified,
        }
        if selected_row is not None and selected_row.get("output_name"):
            row["output_name"] = str(selected_row["output_name"])[:160]
        rows.append(row)
    rows.sort(key=lambda row: (row["fingerprint"], row["name"], row["region"]))
    return rows


def subscription_metrics(
    source: Mapping[str, Any],
    state_nodes: Mapping[str, Any],
    now: int | float | None = None,
    selection: Any = None,
    source_id: str = "",
) -> list[dict[str, Any]]:
    """Return per-subscription metrics with an attributed safe node list.

    ``tested`` counts nodes with at least one base attempt, using
    ``metrics.base.attempts`` when present.  ``healthy`` is the current base
    generation/freshness result, and ``tier2`` is the existing publication
    tier.  A node shared by subscriptions appears in each owner's list and
    keeps every owner in its ``subscription_ids`` field.
    """

    if not isinstance(source, Mapping):
        return []
    now = int(time.time()) if now is None else int(now)
    metadata = source.get("subscriptions")
    metadata = metadata if isinstance(metadata, Mapping) else {}
    result: list[dict[str, Any]] = []
    for sub_id in _subscription_order(source):
        info = metadata.get(sub_id)
        info = info if isinstance(info, Mapping) else {}
        nodes = subscription_evidence_rows(
            source,
            state_nodes,
            now=now,
            subscription_id=sub_id,
            selection=selection,
        )
        business = Counter(
            policy
            for node in nodes
            for policy in node.get("verified_policies", [])
            if _text_id(policy)
        )
        row: dict[str, Any] = {
            "id": sub_id,
            "name": str(info.get("name") or sub_id)[:160],
            "candidates": len(nodes),
            "tested": sum(bool(node["base"]["tested"]) for node in nodes),
            "healthy": sum(bool(node["healthy"]) for node in nodes),
            "tier2": sum(int(node["tier"]) >= 2 for node in nodes),
            "published": sum(bool(node["published"]) for node in nodes),
            "business": dict(sorted(business.items())),
            "nodes": nodes,
        }
        if source_id:
            row["source_id"] = str(source_id)
        source_name = source.get("label")
        if source_name:
            row["source_name"] = str(source_name)[:160]
        result.append(row)
    return result


__all__ = [
    "connection_fingerprint",
    "subscription_evidence_rows",
    "subscription_ids",
    "subscription_metrics",
]
