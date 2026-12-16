"""Repeat existing booking, transfer and rollback assertions with race telemetry."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
from threading import Barrier, Event, Thread
from time import perf_counter
import unittest

import django

os.environ["DJANGO_SETTINGS_MODULE"] = "benchmark_settings"
django.setup()

from django.db import connection, connections
from django.test.runner import DiscoverRunner

from apps.assignments import tests as allocation_tests
from apps.bookings import tests as booking_tests
from apps.core.exceptions import ConflictError

OUTCOMES = []


class RecordRace:
    def race(self, *operations):
        barrier = Barrier(len(operations) + 1, timeout=10)
        finished = Event()
        pids = [None] * len(operations)
        attempts = [None] * len(operations)
        wait_observations = []

        def invoke(index, operation):
            queries = []
            def record(execute, sql, params, many, context):
                start = perf_counter()
                try:
                    return execute(sql, params, many, context)
                finally:
                    queries.append((perf_counter() - start) * 1000)
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT pg_backend_pid()")
                    pids[index] = cursor.fetchone()[0]
                barrier.wait()
                start = perf_counter()
                outcome = "returned"
                try:
                    with connection.execute_wrapper(record):
                        return operation()
                except ConflictError:
                    outcome = "expected_conflict"
                    return "conflict"
                except Exception:
                    outcome = "unexpected_error"
                    raise
                finally:
                    attempts[index] = {"outcome": outcome, "operation_ms": (perf_counter() - start) * 1000,
                                       "sql_ms": sum(queries), "queries": len(queries)}
            finally:
                connections.close_all()

        def observe():
            try:
                with connection.cursor() as cursor:
                    barrier.wait()
                    start = perf_counter()
                    while not finished.is_set():
                        cursor.execute(
                            "SELECT pid FROM pg_stat_activity WHERE pid = ANY(%s) AND wait_event_type = 'Lock'",
                            [pids],
                        )
                        wait_observations.append({"time_ms": (perf_counter() - start) * 1000,
                                                  "clients_waiting": [pids.index(pid) for (pid,) in cursor.fetchall()]})
                        finished.wait(.005)
            finally:
                connections.close_all()

        observer = Thread(target=observe)
        observer.start()
        start = perf_counter()
        try:
            with ThreadPoolExecutor(max_workers=len(operations)) as pool:
                futures = [pool.submit(invoke, i, operation) for i, operation in enumerate(operations)]
                return [future.result() for future in futures]
        finally:
            elapsed = (perf_counter() - start) * 1000
            finished.set()
            observer.join()
            self.race_data = {"race_wall_ms": elapsed, "attempts": attempts, "lock_samples": wait_observations}


class BookingRace(RecordRace, booking_tests.BookingContentionTests):
    pass


class TransferRace(RecordRace, allocation_tests.HousingLifecycleContentionTests):
    pass


class Result(unittest.TextTestResult):
    def startTest(self, test):
        self.started = perf_counter()
        super().startTest(test)

    def stopTest(self, test):
        failed = any(instance is test for instance, _ in self.errors + self.failures)
        OUTCOMES.append({"scenario": test._testMethodName, "assertions_passed": not failed,
                         "test_wall_ms": (perf_counter() - self.started) * 1000,
                         **getattr(test, "race_data", {})})
        super().stopTest(test)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    cases = [
        (BookingRace, "test_two_solo_submissions_for_the_same_bed_do_not_substitute"),
        (BookingRace, "test_last_acceptance_competes_with_solo_and_admin_for_same_room"),
        (TransferRace, "test_competing_direct_transfers_reserve_the_exact_bed_once"),
        (TransferRace, "test_transfer_approval_and_allocation_contend_for_exact_destination"),
        (booking_tests.BookingWorkflowTests, "test_group_reservation_failure_rolls_back_approval_and_all_holds"),
        (allocation_tests.AllocationWorkflowTests, "test_failed_second_reservation_rolls_back_group_and_request"),
        (allocation_tests.HousingLifecycleTests, "test_direct_transfer_failed_reservation_rolls_back_the_request"),
    ]
    suite = unittest.TestSuite(cls(name) for _ in range(args.repeats) for cls, name in cases)
    runner = DiscoverRunner(interactive=False)
    databases = runner.setup_databases()
    try:
        results = unittest.TextTestRunner(resultclass=Result, verbosity=2).run(suite)
        args.output.write_text(json.dumps({"repeats": args.repeats, "results": OUTCOMES}, indent=2) + "\n",
                               encoding="utf-8")
    finally:
        runner.teardown_databases(databases)
    if not results.wasSuccessful():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
