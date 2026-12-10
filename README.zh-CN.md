# Idempotent import lab

[English](README.md) · 简体中文 · [Deutsch](README.de.md)

我用一个 SQLite 台账来检查同一批入库单据导入两次时会发生什么。每个 receipt ID 在所有库位中都是唯一的。如果库位、零件和数量都与已存的单据一致，我就把它算作一次重放。只要有任何一个值变了，我就拒绝整批数据。即使同一个 CSV 文件里两行内容完全一致，只要 receipt ID 出现了两次，我也会拒绝。

## 试一下

我用 Python 3.9 或更高版本及其标准 `sqlite3` 模块、一个 POSIX shell 和 `mktemp`。我在仓库根目录下，用合成的测试数据对一个全新的数据库执行四次导入。循环会检查每一批故意构造的错误数据都以状态 2 退出。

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

第一次导入插入两条单据。第二次报告两次重放。在 `wrong-bin.csv` 中，第 2 行添加了 `slip-21`，然后第 3 行给 `slip-07` 换了一个不同的库位。SQLite 会回滚第 2 行的插入。在 `duplicate.csv` 中，第 3 行重复了第 2 行的 ID。每次拒绝之后，台账里仍然只有最初的两条单据。

## 输入和结果

我使用 CSV 表头 `receipt_id,bin,part,units`，文本为 UTF-8，可带字节顺序标记（BOM）。只有表头的文件是一个合法的空批次。前三个字段都必须非空，且不能包含 NUL 字符或首尾空白。数量写成 1 到 9223372036854775807 之间的整数，用十进制数字，不带符号，也没有前导零。

对于被接受的批次（退出状态 0）或被拒绝的批次（退出状态 2），我会打印一份 JSON 报告，包含行数以及该批次前后的所有单据，按 receipt ID 排序。拒绝时，插入计数和重放计数都为零。文件、数据库或报告输出出错时，会向标准错误写一条诊断信息，并以状态 1 退出。如果导入成功后写报告失败，单据此时已经提交。

## 运行测试

我在仓库根目录下运行离线测试套件。

```sh
tests/run.sh
```

可以设置 `PYTHON` 来选择其他解释器。导入测试使用临时数据库，并重新打开它们来检查哪些行被持久保存了。

我测试的是顺序导入。我没有测试并发导入、崩溃恢复，也没有测试大文件上的性能。打印完整台账，是为了在小例子里方便对比前后状态。
