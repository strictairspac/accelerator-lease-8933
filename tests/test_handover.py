import time
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app import inventory, releases
from app.errors import BusinessError, Conflict
from tests.support import CatalogCase, PUBLISHER


class HandoverTests(CatalogCase):
    ITEMS = '["GP-T1","GP-F2","GP-N5"]'

    def setUp(self):
        super().setUp()
        self.old = self.seed()
        with self.catalog.store.transaction(write=True) as db:
            inventory.ingest(db, [{"id": "handover-doc", "sequence": 1, "record": {"title": "handover"}}])
            self.new = releases.publish(db, 1, self.old, "handover")["generation"]
        self.assertGreater(self.new, self.old)

    def expose(self, generation, count, prefix):
        with self.catalog.store.transaction(write=True) as db:
            db.executemany(
                "INSERT INTO impressions(id,actor,generation,ids) VALUES (?,?,?,?)",
                [(f"{prefix}{index}", "bench-viewer", generation, self.ITEMS) for index in range(count)])

    def complete(self, impression, item="GP-T1"):
        self.catalog.add_feedback(
            type(PUBLISHER)("bench-viewer", "viewer"),
            {"impression_id": impression, "item_id": item, "event": "completed"})

    def test_new_leads_before_late_old_receipt_and_old_overtakes_after(self):
        self.expose(self.new, 1200, "new")
        self.expose(self.old, 1201, "old")
        self.complete("new0")
        self.complete("old0")
        before = self.catalog.handover(PUBLISHER, self.new, self.old)
        self.assertEqual(before["leader"], "new")
        self.assertEqual((before["new"]["queries"], before["old"]["queries"]), (1200, 1201))
        self.assertEqual((before["new"]["completed"], before["old"]["completed"]), (1, 1))
        self.assertEqual(before["difference_exact"], "1/1441200")
        self.assertGreater(before["difference"], 0)

        self.complete("old1", "GP-F2")
        after = self.catalog.handover(PUBLISHER, self.new, self.old)
        self.assertEqual(after["leader"], "old")
        self.assertEqual(after["old"]["completed"], 2)
        self.assertEqual(after["old"]["completion_rate_exact"], "2/1201")
        self.assertEqual(after["difference_exact"], "-1199/1441200")
        self.assertLess(after["difference"], 0)

    def test_measurements_delta_does_not_round_a_one_count_gap_to_a_tie(self):
        self.expose(self.new, 1200, "new")
        self.expose(self.old, 1201, "old")
        self.complete("new0")
        self.complete("old0")
        # Hand a second receipt to the old side so the delta is a real, if small, difference.
        self.complete("old1", "GP-F2")
        measured = self.catalog.measurements(PUBLISHER, self.new)
        self.assertNotEqual(measured["delta"]["event_impression_rates"]["completed"], 0)

    def test_duplicate_receipt_counts_once_and_keeps_one_timestamp(self):
        self.expose(self.new, 2, "new")
        self.complete("new0", "GP-T1")
        once = self.catalog.handover(PUBLISHER, self.new, self.old)
        self.assertEqual(once["new"]["completed"], 1)
        self.assertEqual(once["new"]["receipts"], 1)
        # A retried receipt is idempotent: same impression, item and event are stored once.
        self.complete("new0", "GP-T1")
        twice = self.catalog.handover(PUBLISHER, self.new, self.old)
        self.assertEqual((twice["new"]["completed"], twice["new"]["receipts"]), (1, 1))
        with self.catalog.store.transaction() as db:
            rows = db.execute("SELECT COUNT(*) FROM responses").fetchone()[0]
        self.assertEqual(rows, 1)

    def test_settle_window_catches_a_receipt_scheduled_after_the_first_read(self):
        self.expose(self.new, 1200, "new")
        self.expose(self.old, 1201, "old")
        self.complete("new0")
        self.complete("old0")

        def late():
            time.sleep(0.040)
            self.complete("old1", "GP-F2")

        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(late)
            settled = self.catalog.handover(PUBLISHER, self.new, self.old, settle_ms=70)
        self.assertEqual(settled["settled_ms"], 70)
        self.assertEqual(settled["old"]["completed"], 2)
        self.assertEqual(settled["leader"], "old")

    def test_leader_and_counts_agree_at_one_instant(self):
        self.expose(self.new, 1200, "new")
        self.expose(self.old, 1201, "old")
        self.complete("new0")
        stop = False

        def writer():
            index = 0
            while not stop:
                self.complete(f"old{index}")
                index += 1

        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(writer)
            try:
                for _ in range(20):
                    result = self.catalog.handover(PUBLISHER, self.new, self.old)
                    self.assertConsistent(result)
            finally:
                stop = True

    def assertConsistent(self, result):
        new, old = result["new"], result["old"]
        self.assertLessEqual(new["completed"], new["queries"])
        self.assertLessEqual(old["completed"], old["queries"])
        expected = ("new" if new["completion_rate"] > old["completion_rate"]
                    else "old" if old["completion_rate"] > new["completion_rate"] else "tie")
        self.assertEqual(result["leader"], expected)
        observed = new["completion_rate"] - old["completion_rate"]
        self.assertAlmostEqual(result["difference"], observed, places=12)

    def test_rejects_unknown_and_identical_generations(self):
        self.expose(self.new, 1, "new")
        with self.assertRaises(Conflict):
            self.catalog.handover(PUBLISHER, self.new, self.new)
        with self.assertRaises(BusinessError):
            self.catalog.handover(PUBLISHER, self.new, 999)

    def test_settle_window_is_bounded(self):
        with self.assertRaises(BusinessError):
            self.catalog.handover(PUBLISHER, self.new, self.old, settle_ms=201)

    def test_eight_concurrent_readers_meet_the_latency_budget(self):
        self.expose(self.new, 1200, "new")
        self.expose(self.old, 1201, "old")
        self.complete("new0")
        self.complete("old0")
        self.complete("old1", "GP-F2")
        gate = Barrier(8)

        def read(_):
            gate.wait(timeout=10)
            started = time.perf_counter()
            self.catalog.handover(PUBLISHER, self.new, self.old, settle_ms=50)
            return time.perf_counter() - started

        with ThreadPoolExecutor(max_workers=8) as pool:
            samples = sorted(pool.map(read, range(8)))
        self.assertLess(samples[int(len(samples) * 0.95) - 1], 0.080)
