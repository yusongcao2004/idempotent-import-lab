"""Import one inventory receipt batch and report its effect on the ledger."""

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path


FIELDS = ("receipt_id", "bin", "part", "units")
SCHEMA = Path(__file__).with_name("schema.sql")


class BatchError(ValueError):
    """The input batch violates a receipt rule."""


def snapshot(db):
    result = db.execute(
        "SELECT receipt_id, bin, part, units FROM receipts ORDER BY receipt_id"
    )
    rows = []
    for row in result:
        if any(not isinstance(row[name], str) for name in FIELDS[:3]):
            raise sqlite3.DatabaseError("receipt identifiers must be stored as text")
        if not isinstance(row["units"], int):
            raise sqlite3.DatabaseError("receipt quantities must be stored as integers")
        rows.append(dict(row))
    return {"count": len(rows), "rows": rows}


def receipts(stream):
    reader = csv.reader(stream, strict=True)
    if next(reader, None) != list(FIELDS):
        raise BatchError("expected header: " + ",".join(FIELDS))
    for fields in reader:
        line = reader.line_num
        if len(fields) != len(FIELDS):
            raise BatchError(f"line {line}: expected four fields")
        receipt_id, bin_id, part, raw_units = fields
        if any("\x00" in value for value in fields):
            raise BatchError(f"line {line}: fields cannot contain NUL")
        if any(not value or value.strip() != value for value in fields[:3]):
            raise BatchError(f"line {line}: expected nonempty, unpadded identifiers")
        if (not re.fullmatch(r"[1-9][0-9]{0,18}", raw_units)
                or int(raw_units) > 2**63 - 1):
            raise BatchError(f"line {line}: units must be a positive SQLite integer")
        yield line, (receipt_id, bin_id, part, int(raw_units))


def apply_batch(db, stream):
    seen = set()
    inserted = replayed = 0
    for line, receipt in receipts(stream):
        receipt_id, bin_id, part, units = receipt
        if receipt_id in seen:
            raise BatchError(f"line {line}: duplicate receipt {receipt_id} in batch")
        seen.add(receipt_id)

        old = db.execute(
            "SELECT bin, part, units FROM receipts WHERE receipt_id = ?", (receipt_id,)
        ).fetchone()
        if old is None:
            db.execute(
                "INSERT INTO receipts (receipt_id, bin, part, units) VALUES (?, ?, ?, ?)",
                receipt,
            )
            inserted += 1
        elif old["bin"] != bin_id:
            raise BatchError(
                f"line {line}: {receipt_id} belongs to {old['bin']}, received {bin_id}"
            )
        elif (old["part"], old["units"]) != (part, units):
            raise BatchError(f"line {line}: {receipt_id} has different part or units")
        else:
            replayed += 1
    return inserted, replayed


def import_batch(db, stream):
    before = snapshot(db)
    try:
        with db:
            inserted, replayed = apply_batch(db, stream)
            after = snapshot(db)
    except (BatchError, csv.Error, UnicodeError) as error:
        report = {"status": "rejected", "error": str(error), "inserted": 0, "replayed": 0}
        after = snapshot(db)
    else:
        report = {"status": "accepted", "inserted": inserted, "replayed": replayed}
    report["before"] = before
    report["after"] = after
    return report


def import_file(database, batch):
    # An absolute filename also keeps SQLite from interpreting special names as URIs.
    database = os.path.realpath(database)
    with batch.open(encoding="utf-8-sig", newline="") as stream:
        # SQLite can rewrite or unlink its journal files as soon as the database opens.
        for suffix in ("", "-journal", "-wal", "-shm"):
            candidate = database + suffix
            if os.path.exists(candidate) and os.path.samefile(candidate, stream.fileno()):
                raise OSError("the input CSV overlaps the database or one of its journal files")
        schema = SCHEMA.read_text(encoding="utf-8")
        with closing(sqlite3.connect(database)) as db:
            db.row_factory = sqlite3.Row
            db.execute(schema)
            return import_batch(db, stream)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path)
    parser.add_argument("batch", type=Path)
    args = parser.parse_args()
    try:
        report = import_file(args.database, args.batch)
    except (OSError, sqlite3.Error, UnicodeError) as error:
        print(f"import failed: {error}", file=sys.stderr)
        return 1
    try:
        print(json.dumps(report, indent=2), flush=True)
    except OSError as error:
        # Prevent the interpreter from retrying a failed buffered write at shutdown.
        with open(os.devnull, "wb") as sink:
            os.dup2(sink.fileno(), sys.stdout.fileno())
        print(f"batch {report['status']}, could not write report: {error}", file=sys.stderr)
        return 1
    return 0 if report["status"] == "accepted" else 2


if __name__ == "__main__":
    sys.exit(main())
