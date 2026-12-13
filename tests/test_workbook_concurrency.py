from concurrent.futures import ThreadPoolExecutor
import importlib.util
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from openpyxl import Workbook, load_workbook


def load_writer():
    path = Path(__file__).resolve().parents[1] / "excel_writer.py"
    spec = importlib.util.spec_from_file_location("test_excel_writer", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def metrics(name):
    return {
        "info": {
            "test_name": name,
            "test_duration": 1,
            "test_started": 0,
            "test_finished": 1,
        },
        "node": {
            "name": name,
            "power_usage": 1,
            "down_time": {"minute": 0, "percent": 0},
            "cpu_usage": {"avg": 1, "max": 1},
            "cpu_usage_up": {"avg": 1, "max": 1},
            "memory_usage": {"avg": 1, "max": 1},
            "bw_usage": {"sent_mb": 1, "recv_mb": 1},
        },
        "scheduler": {
            "down_counter": {name: 1},
            "placements": {"sum": 1, "workers": {name: 1}, "functions": {}},
        },
    }


class WorkbookConcurrencyTests(unittest.TestCase):
    def setUp(self):
        self.writer = load_writer()
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "metrics.xlsx"
        workbook = Workbook()
        workbook.active.title = "nodes"
        workbook["nodes"].append(["test", "value"])
        workbook["nodes"].append(["existing", 10])
        workbook.create_sheet("scheduler").append(["test"])
        workbook.save(self.path)
        workbook.close()

    def overlap(self, first, second):
        first_loaded = threading.Event()
        second_started = threading.Event()
        second_loaded = threading.Event()
        release = threading.Event()

        def tracked_load(*args, **kwargs):
            workbook = load_workbook(*args, **kwargs)
            if threading.current_thread().name.startswith("first"):
                first_loaded.set()
                if not release.wait(timeout=5):
                    raise AssertionError("first writer was never released")
            else:
                second_loaded.set()
            return workbook

        def second_call():
            second_started.set()
            return second()

        with patch.object(self.writer, "load_workbook", side_effect=tracked_load):
            with (
                ThreadPoolExecutor(max_workers=1, thread_name_prefix="first") as a,
                ThreadPoolExecutor(max_workers=1, thread_name_prefix="second") as b,
            ):
                left = a.submit(first)
                self.assertTrue(first_loaded.wait(timeout=5))
                right = b.submit(second_call)
                try:
                    self.assertTrue(second_started.wait(timeout=5))
                    concurrent_load = second_loaded.wait(timeout=0.2)
                    if concurrent_load:
                        right.result(timeout=5)
                finally:
                    release.set()
                left.result(timeout=5)
                right.result(timeout=5)
        return concurrent_load

    def labels(self, sheet):
        workbook = load_workbook(self.path)
        try:
            return [
                row[0] for row in workbook[sheet].iter_rows(min_row=2, values_only=True)
            ]
        finally:
            workbook.close()

    def test_two_node_writes_retain_both_rows(self):
        first = metrics("first")
        second = metrics("second")
        first.pop("scheduler")
        second.pop("scheduler")
        concurrent = self.overlap(
            lambda: self.writer.write(first, self.path),
            lambda: self.writer.write(second, self.path),
        )
        self.assertCountEqual(self.labels("nodes"), ["existing", "first", "second"])
        self.assertFalse(concurrent)

    def test_scheduler_and_node_writes_retain_both_sheets(self):
        node = metrics("node")
        node.pop("scheduler")
        concurrent = self.overlap(
            lambda: self.writer.write_scheduler(metrics("scheduler"), self.path),
            lambda: self.writer.write(node, self.path),
        )
        self.assertEqual(self.labels("scheduler"), ["scheduler"])
        self.assertEqual(self.labels("nodes"), ["existing", "node"])
        self.assertFalse(concurrent)

    def test_average_and_node_write_do_not_overwrite_each_other(self):
        node = metrics("node")
        node.pop("scheduler")
        alias = Path(self.directory.name) / "alias.xlsx"
        os.symlink(self.path, alias)
        concurrent = self.overlap(
            lambda: self.writer.write_avg(1, self.path),
            lambda: self.writer.write(node, alias),
        )
        self.assertCountEqual(self.labels("nodes"), ["existing", "avg", "node"])
        self.assertFalse(concurrent)

    def test_combined_scheduler_and_node_write_completes(self):
        self.assertEqual(
            self.writer.write(metrics("combined"), self.path), ("success", 3)
        )
        self.assertEqual(self.labels("scheduler"), ["combined"])
        self.assertEqual(self.labels("nodes"), ["existing", "combined"])


if __name__ == "__main__":
    unittest.main()
