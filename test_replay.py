import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path


ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
SEED = [
    {"receipt_id": "slip-07", "bin": "rack-reed", "part": "pin", "units": 6},
    {"receipt_id": "slip-12", "bin": "rack-fog", "part": "spacer", "units": 4},
]


class ReplayTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.work = Path(scratch.name).resolve()
        self.db = self.work / "receipts.db"

    def stored_rows(self):
        if not self.db.exists():
            return []
        with closing(sqlite3.connect(self.db)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM receipts ORDER BY receipt_id")]

    def run_import(self, batch, *, database=None, stdout=subprocess.PIPE):
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "import.py"),
             str(self.db if database is None else database), str(batch)],
            cwd=self.work, stdout=stdout, stderr=subprocess.PIPE, text=True, timeout=10,
        )

    def assert_file_error(self, proc):
        self.assertEqual(proc.returncode, 1, proc)
        self.assertTrue(proc.stderr.strip())
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(proc.stdout, "")

    def attempt(self, batch, status, expected, inserted=0, replayed=0):
        before = self.stored_rows()
        proc = self.run_import(batch)
        self.assertEqual(proc.returncode, 0 if status == "accepted" else 2, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertEqual(report["status"], status)
        self.assertEqual((report["inserted"], report["replayed"]), (inserted, replayed))
        self.assertEqual(report["before"], {"count": len(before), "rows": before})
        self.assertEqual(report["after"], {"count": len(expected), "rows": expected})
        self.assertEqual(self.stored_rows(), expected)
        return report.get("error")

    def seed(self):
        self.attempt(FIXTURES / "receipts.csv", "accepted", SEED, inserted=2)

    def test_exact_replay(self):
        self.seed()
        self.attempt(FIXTURES / "receipts.csv", "accepted", SEED, replayed=2)

    def test_bin_conflict_rolls_back_first_insert(self):
        self.seed()
        error = self.attempt(FIXTURES / "wrong-bin.csv", "rejected", SEED)
        self.assertEqual(error, "line 3: slip-07 belongs to rack-reed, received rack-fog")

    def test_duplicate_within_file(self):
        error = self.attempt(FIXTURES / "duplicate.csv", "rejected", [])
        self.assertEqual(error, "line 3: duplicate receipt slip-19 in batch")

    def write_batch(self, body):
        batch = self.work / "batch.csv"
        batch.write_text("receipt_id,bin,part,units\n" + body, encoding="utf-8")
        return batch

    def test_old_and_new_receipts_in_one_batch(self):
        self.seed()
        batch = self.write_batch("slip-12,rack-fog,spacer,4\nslip-19,rack-fog,clip,3\n")
        new = {"receipt_id": "slip-19", "bin": "rack-fog", "part": "clip", "units": 3}
        self.attempt(batch, "accepted", SEED + [new], inserted=1, replayed=1)

    def test_changed_payload_is_rejected(self):
        self.seed()
        for part, units in [("pin", 7), ("clip", 6)]:
            with self.subTest(part=part, units=units):
                batch = self.write_batch(f"slip-07,rack-reed,{part},{units}\n")
                error = self.attempt(batch, "rejected", SEED)
                self.assertIn("slip-07 has different part or units", error)

    def test_invalid_quantity_rolls_back(self):
        for invalid in ["0", "-1", "1.5", str(2**63)]:
            with self.subTest(units=invalid):
                batch = self.write_batch(f"slip-19,rack-fog,clip,3\nslip-21,rack-reed,pin,{invalid}\n")
                error = self.attempt(batch, "rejected", [])
                self.assertIn("line 3: units", error)

    def test_unavailable_batch_leaves_destination_untouched(self):
        for batch in (self.work / "missing.csv", self.work):
            with self.subTest(batch=batch.name):
                self.assert_file_error(self.run_import(batch))
                self.assertFalse(self.db.exists())

    def test_unreadable_schema_leaves_destination_untouched(self):
        script = self.work / "import.py"
        shutil.copyfile(ROOT / "import.py", script)
        for contents in (None, b"\xff"):
            with self.subTest(contents=contents):
                if contents is not None:
                    (self.work / "schema.sql").write_bytes(contents)
                proc = subprocess.run(
                    [sys.executable, "-B", str(script), str(self.db), str(FIXTURES / "receipts.csv")],
                    cwd=self.work, capture_output=True, text=True, timeout=10,
                )
                self.assert_file_error(proc)
                self.assertFalse(self.db.exists())

    def test_input_cannot_be_database_or_sqlite_work_file(self):
        for suffix in ("", "-journal", "-wal", "-shm"):
            with self.subTest(suffix=suffix):
                folder = self.work / ("case" + suffix)
                folder.mkdir()
                self.db = folder / "ledger"
                batch = folder / "input file.csv"
                candidate = self.db.with_name(self.db.name + suffix)
                original = (FIXTURES / "receipts.csv").read_bytes() if suffix else b""
                candidate.write_bytes(original)
                batch.symlink_to(candidate)
                self.assert_file_error(self.run_import(batch))
                self.assertEqual(candidate.read_bytes(), original)
                if suffix:
                    self.assertFalse(self.db.exists())

    def test_database_argument_is_a_literal_filename(self):
        for name in (":memory:", "file:ledger"):
            with self.subTest(name=name):
                self.db = self.work / name
                proc = self.run_import(FIXTURES / "receipts.csv", database=name)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(self.stored_rows(), SEED)
                self.assertFalse((self.work / "ledger").exists())

    def test_utf8_signature_and_quoted_identifiers(self):
        batch = self.work / "parts list.csv"
        batch.write_bytes(('receipt_id,bin,part,units\r\n'
                           '"box,1","a""b",零件,9223372036854775807\r\n').encode("utf-8-sig"))
        row = {"receipt_id": "box,1", "bin": 'a"b', "part": "零件", "units": 2**63 - 1}
        self.attempt(batch, "accepted", [row], inserted=1)
        self.attempt(batch, "accepted", [row], replayed=1)

    def test_empty_and_malformed_batches(self):
        self.seed()
        batch = self.write_batch("")
        self.attempt(batch, "accepted", SEED)
        for contents in (b"", b"bad header\n"):
            batch.write_bytes(contents)
            self.assertTrue(self.attempt(batch, "rejected", SEED))
        for body in (b'slip-21,"unfinished', b"too,few,fields", b"slip-21,bin,\xff,1",
                     b"slip-21,rack\x00one,pin,1"):
            with self.subTest(body=body):
                self.write_batch("slip-20,bin,pin,1\n")
                with batch.open("ab") as stream:
                    stream.write(body)
                self.assertTrue(self.attempt(batch, "rejected", SEED))

    def test_invalid_ledger_fails_before_batch_is_committed(self):
        self.seed()
        batch = self.write_batch("slip-20,bin,pin,1\n")
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE receipts SET part = ? WHERE receipt_id = 'slip-07'", (b"pin",))
        before = self.stored_rows()
        self.assert_file_error(self.run_import(batch))
        self.assertEqual(self.stored_rows(), before)

    def test_invalid_stored_type_during_import_rolls_back(self):
        self.seed()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("""
                CREATE TRIGGER change_part AFTER INSERT ON receipts BEGIN
                    UPDATE receipts SET part = CAST(part AS BLOB) WHERE receipt_id = NEW.receipt_id;
                END
            """)
        self.assert_file_error(self.run_import(self.write_batch("slip-20,bin,pin,1\n")))
        self.assertEqual(self.stored_rows(), SEED)

    def test_closed_output_pipe_reports_committed_import(self):
        read_end, write_end = os.pipe()
        os.close(read_end)
        with os.fdopen(write_end, "wb") as writer:
            proc = self.run_import(FIXTURES / "receipts.csv", stdout=writer)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("accepted", proc.stderr)
        self.assertNotIn("Traceback", proc.stderr)
        self.assertEqual(self.stored_rows(), SEED)

    def test_runner_from_another_directory(self):
        copy = self.work / "public files"
        (copy / "tests").mkdir(parents=True)
        shutil.copy(ROOT / "tests/run.sh", copy / "tests/run.sh")
        (copy / "test_replay.py").write_text("raise SystemExit(17)\n", encoding="utf-8")
        (self.work / "-linked checkout").symlink_to(copy, target_is_directory=True)

        proc = subprocess.run(
            ["-linked checkout/tests/run.sh"], cwd=self.work,
            env={**os.environ, "PYTHON": sys.executable}, capture_output=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 17, proc.stderr)

    def test_readme_example_detects_an_unexpected_acceptance(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        example = readme.split("```sh\n", 1)[1].split("\n```", 1)[0]
        for name in ("import.py", "schema.sql"):
            shutil.copyfile(ROOT / name, self.work / name)
        fixtures = self.work / "fixtures"
        shutil.copytree(FIXTURES, fixtures)
        (self.work / "python3").symlink_to(sys.executable)
        env = {**os.environ, "PATH": str(self.work) + os.pathsep + os.environ["PATH"],
               "TMPDIR": str(self.work)}

        def run_example():
            return subprocess.run(
                ["/bin/sh", "-ec", example], cwd=self.work, env=env,
                capture_output=True, text=True, timeout=10,
            )

        valid = run_example()
        self.assertEqual(valid.returncode, 0, valid.stderr)
        for name in ("wrong-bin.csv", "duplicate.csv"):
            with self.subTest(name=name):
                shutil.copyfile(fixtures / "receipts.csv", fixtures / name)
                self.assertNotEqual(run_example().returncode, 0)
                shutil.copyfile(FIXTURES / name, fixtures / name)


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReplayTests)
    result = unittest.TestResult()
    suite.run(result)
    for _, detail in result.failures + result.errors:
        print(detail, file=sys.stderr)
    status = "PASS" if result.wasSuccessful() else "FAIL"
    print(f"{status}: {result.testsRun} tests, {len(result.failures)} failures, {len(result.errors)} errors")
    sys.exit(0 if result.wasSuccessful() else 1)
