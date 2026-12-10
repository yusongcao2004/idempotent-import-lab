# Idempotent import lab

English · [简体中文](README.zh-CN.md) · [Deutsch](README.de.md)

I use a SQLite ledger to check what happens when I import the same inventory receipts twice. Each receipt ID is unique across storage bins. If the bin, part and quantity match the stored receipt, I count it as a replay. If any value changes, I reject the whole batch. I also reject a receipt ID that appears twice in one CSV file, even when both rows agree.

## Try it

I use Python 3.9 or later with its standard `sqlite3` module, a POSIX shell and `mktemp`. From the repository root, I run four imports against a fresh database using the synthetic fixtures. The loop checks that each deliberately bad batch exits with status 2.

```sh
(
  set -e
  work=$(mktemp -d)
  python3 import.py "$work/receipts.db" fixtures/receipts.csv
  python3 import.py "$work/receipts.db" fixtures/receipts.csv
  for batch in fixtures/wrong-bin.csv fixtures/duplicate.csv
  do
    batch_status=0
    python3 import.py "$work/receipts.db" "$batch" || batch_status=$?
    test "$batch_status" -eq 2
  done
)
```

The first import inserts two receipts. The second reports two replays. In `wrong-bin.csv`, line 2 adds `slip-21`, then line 3 gives `slip-07` a different bin. SQLite rolls back the insert on line 2. In `duplicate.csv`, line 3 repeats the ID from line 2. After each rejection the ledger still contains the original two receipts.

## Input and results

I use the CSV header `receipt_id,bin,part,units` and UTF-8 text with an optional byte order mark. A header alone is a valid empty batch. Each of the first three fields must be nonempty and contain no NUL character or surrounding whitespace. I write the quantity as an integer from 1 to 9223372036854775807, using decimal digits with no sign or leading zeros.

For an accepted batch (exit 0) or rejected batch (exit 2), I print a JSON report with the row count and every receipt before and after the batch, sorted by receipt ID. Both the inserted and replayed counters are zero on rejection. A file, database or report-output error writes a diagnostic to standard error and exits with status 1. If writing the report fails after a successful import, the receipts have already been committed.

## Run the tests

I run the offline suite from the repository root.

```sh
tests/run.sh
```

I can set `PYTHON` to choose another interpreter. The import tests use temporary databases and reopen them to check which rows persisted.

I tested sequential imports. I have not tested concurrent imports, crash recovery or performance on large files. Printing the full ledger keeps the before and after states easy to compare in small examples.
