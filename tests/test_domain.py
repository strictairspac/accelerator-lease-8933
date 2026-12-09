from unittest import TestCase

from app.domain.contracts import POLICY, RECORDS
from app.domain.engine import evaluate
from app.domain.workflow import apply

CONTEXT = {"actor": "demo-viewer", "role": "viewer", "generation": 1, "revision": 1}


class WorkflowTests(TestCase):
    def result(self, query, records=RECORDS, policy=POLICY):
        return evaluate(query, records, policy, CONTEXT)

    def test_live_change_recomputes_result(self):
        query = {'model': 'bert-tiny', 'compiler': '7.2', 'nodes': 2, 'memory': 40, 'earliest': 110, 'minutes': 70}
        change = apply('book_compute', {'receipt': 'GP-BOOK-17',
 'pool': 'GP-T1',
 'version': 1,
 'job': {'model': 'bert-tiny',
         'compiler': '7.2',
         'nodes': 2,
         'memory': 40,
         'earliest': 110,
         'minutes': 70},
 'expected_start': 110}, RECORDS, POLICY, CONTEXT)
        by_id = {row["id"]: row for row in RECORDS}
        for record in change.get("changes", []):
            if record.get("withdrawn"):
                by_id.pop(record["id"], None)
            else:
                by_id[record["id"]] = record
        before = self.result(query)["items"]
        after = self.result(query, list(by_id.values()), change.get("policy", POLICY))["items"]
        key = lambda matches: matches[0]["id"] if matches else None
        self.assertEqual(key(after), 'GP-F2')
        self.assertNotEqual(key(before), key(after))

    def test_migration_consumes_allocated_minutes(self):
        query = {'model': 'bert-tiny', 'compiler': '7.2', 'nodes': 2, 'memory': 40, 'earliest': 110, 'minutes': 70}
        result = self.result(query)
        self.assertEqual(result["items"][1]["migration_minutes"], 10)

    def test_topology_is_capacity_constraint(self):
        query = {'model': 'bert-tiny', 'compiler': '7.2', 'nodes': 5, 'memory': 40, 'earliest': 110, 'minutes': 70}
        result = self.result(query)
        self.assertEqual(result["items"], [])

    def test_one_way_compiler_migration(self):
        query = {'model': 'bert-tiny', 'compiler': '8.0', 'nodes': 2, 'memory': 40, 'earliest': 110, 'minutes': 70}
        result = self.result(query)
        self.assertEqual(len(result["items"]), 1)

    def test_preexisting_lease_moves_start(self):
        query = {'model': 'bert-tiny', 'compiler': '7.2', 'nodes': 2, 'memory': 40, 'earliest': 88, 'minutes': 70}
        result = self.result(query)
        self.assertEqual(next(row["reserve_start"] for row in result["items"] if row["id"]=="GP-T1"), 105)

    def test_full_execution_must_fit(self):
        query = {'model': 'bert-tiny', 'compiler': '7.2', 'nodes': 2, 'memory': 40, 'earliest': 320, 'minutes': 70}
        result = self.result(query)
        self.assertEqual(result["items"], [])

    def test_reject_non_numeric_memory(self):
        query = {'model': 'bert-tiny', 'compiler': '7.2', 'nodes': 2, 'memory': '32', 'earliest': 110, 'minutes': 70}
        with self.assertRaises(ValueError):
            self.result(query)

    def test_single_card_memory_requirement_excludes_small_pool(self):
        query = {'model': 'bert-tiny', 'compiler': '7.2', 'nodes': 2, 'memory': 40, 'earliest': 110, 'minutes': 70}
        result = self.result(query)
        self.assertEqual(len(result["items"]), 2)

    def test_book_requires_preview_start(self):
        payload = {'receipt': 'GP-BOOK-17',
 'pool': 'GP-T1',
 'version': 1,
 'job': {'model': 'bert-tiny',
         'compiler': '7.2',
         'nodes': 2,
         'memory': 40,
         'earliest': 110,
         'minutes': 70},
 'expected_start': 105}
        with self.assertRaisesRegex(ValueError, '时窗'):
            apply('book_compute', payload, RECORDS, POLICY, CONTEXT)
