import unittest

from subscription_evidence import (
    connection_fingerprint,
    subscription_evidence_rows,
    subscription_ids,
    subscription_metrics,
)


NOW = 1_800_000_000


def evidence(attempts=5, successes=5, ms=120, generation=1):
    return {
        "base": {"at": NOW - 30, "ms": ms, "fail": 0, "generation": generation},
        "metrics": {
            "base": {
                "attempts": attempts,
                "successes": successes,
                "last_at": NOW - 30,
                "last_ms": ms,
                "consecutive_failures": 0,
            }
        },
        "recent": {"base": [ms] * min(attempts, 5)},
    }


class SubscriptionEvidenceTests(unittest.TestCase):
    def make_source(self):
        return {
            "label": "Open-Box 自有订阅",
            "generation": 1,
            "level": 0,
            "cache": {
                "k1": ("source", {
                    "name": "为爱发电 | 香港-01",
                    "type": "http",
                    "server": "edge.example",
                    "port": 443,
                    "tls": True,
                    "servername": "edge.example",
                    "username": "secret-user",
                    "password": "secret-password",
                }, "HK"),
                "k2": ("source", {
                    "name": "为爱发电 | 香港-02",
                    "type": "http",
                    "server": "edge2.example",
                    "port": 443,
                    "tls": True,
                    "servername": "edge2.example",
                }, "HK"),
            },
            "subscription_nodes": {
                "k1": ["sub-b", "sub-a", "sub-a"],
                "k2": "sub-b",
            },
            "subscriptions": {
                "sub-a": {"name": "甲"},
                "sub-b": {"name": "乙"},
            },
        }

    def test_subscription_ids_keeps_all_owners_and_is_stable(self):
        source = self.make_source()
        self.assertEqual(subscription_ids(source, "k1"), ["sub-a", "sub-b"])
        self.assertEqual(subscription_ids(source, "k2"), ["sub-b"])
        self.assertEqual(subscription_ids(source, "missing"), [])

    def test_fingerprint_ignores_name_but_keeps_connection_material(self):
        first = {"name": "old", "type": "http", "server": "edge", "port": 443,
                 "tls": True, "servername": "sni.example"}
        renamed = dict(first, name="new")
        changed_sni = dict(first, servername="other.example")
        self.assertEqual(connection_fingerprint(first), connection_fingerprint(renamed))
        self.assertNotEqual(connection_fingerprint(first), connection_fingerprint(changed_sni))

    def test_rows_use_metrics_attempts_and_include_provenance(self):
        source = self.make_source()
        state_nodes = {
            # There is no attempts field on the compact base row. The metrics
            # counter is the source of truth for tested state.
            "k1": evidence(),
            "k2": evidence(attempts=0, successes=0, ms=0),
        }
        rows = subscription_evidence_rows(
            source, state_nodes, now=NOW, subscription_id="sub-a",
            selection=[{"key": "k1", "output_name": "自有-香港-01",
                        "verified_policies": ["ALL"]}],
        )
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row["subscription_ids"], ["sub-a", "sub-b"])
        self.assertEqual(row["base"]["attempts"], 5)
        self.assertEqual(row["base"]["attempts_source"], "metrics.base.attempts")
        self.assertTrue(row["base"]["tested"])
        self.assertTrue(row["healthy"])
        self.assertEqual(row["tier"], 2)
        self.assertTrue(row["published"])
        self.assertEqual(row["verified_policies"], ["ALL"])
        self.assertEqual(row["output_name"], "自有-香港-01")
        self.assertNotIn("password", row)
        self.assertNotIn("server", row)

    def test_metrics_are_per_subscription_and_shared_node_is_retained(self):
        source = self.make_source()
        state_nodes = {"k1": evidence(), "k2": evidence(attempts=0, successes=0, ms=0)}
        rows = subscription_metrics(
            source, state_nodes, now=NOW,
            selection=[{"key": "k1", "verified_policies": ["ALL"]}],
            source_id="source",
        )
        self.assertEqual({row["id"] for row in rows}, {"sub-a", "sub-b"})
        by_id = {row["id"]: row for row in rows}
        self.assertEqual(by_id["sub-a"]["candidates"], 1)
        self.assertEqual(by_id["sub-a"]["tested"], 1)
        self.assertEqual(by_id["sub-a"]["healthy"], 1)
        self.assertEqual(by_id["sub-a"]["tier2"], 1)
        self.assertEqual(by_id["sub-a"]["published"], 1)
        self.assertEqual(by_id["sub-a"]["nodes"][0]["subscription_ids"], ["sub-a", "sub-b"])
        self.assertEqual(by_id["sub-b"]["candidates"], 2)
        self.assertEqual(by_id["sub-b"]["tested"], 1)
        self.assertEqual(by_id["sub-b"]["source_id"], "source")


if __name__ == "__main__":
    unittest.main(verbosity=2)
