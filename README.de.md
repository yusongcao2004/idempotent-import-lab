# Idempotent import lab

[English](README.md) · [简体中文](README.zh-CN.md) · Deutsch

Mit einem SQLite-Ledger prüfe ich, was passiert, wenn ich dieselben Lagereingangsbelege zweimal importiere. Jede Receipt-ID ist über alle Lagerplätze hinweg eindeutig. Stimmen Lagerplatz, Teil und Menge mit dem gespeicherten Beleg überein, zähle ich das als Replay. Ändert sich irgendein Wert, lehne ich den ganzen Batch ab. Ich lehne auch eine Receipt-ID ab, die in einer CSV-Datei zweimal vorkommt, selbst wenn beide Zeilen übereinstimmen.

## Ausprobieren

Ich nutze Python 3.9 oder neuer mit dem Standardmodul `sqlite3`, eine POSIX-Shell und `mktemp`. Im Wurzelverzeichnis des Repositorys führe ich mit den synthetischen Fixtures vier Importe gegen eine frische Datenbank aus. Die Schleife prüft, dass jeder absichtlich fehlerhafte Batch mit Status 2 endet.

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

Der erste Import fügt zwei Belege ein. Der zweite meldet zwei Replays. In `wrong-bin.csv` fügt Zeile 2 `slip-21` hinzu, dann gibt Zeile 3 `slip-07` einen anderen Lagerplatz. SQLite rollt das Einfügen aus Zeile 2 zurück. In `duplicate.csv` wiederholt Zeile 3 die ID aus Zeile 2. Nach jeder Ablehnung enthält der Ledger weiterhin die ursprünglichen zwei Belege.

## Eingabe und Ergebnisse

Ich verwende die CSV-Kopfzeile `receipt_id,bin,part,units` und UTF-8-Text mit optionalem Byte Order Mark. Eine Datei nur mit Kopfzeile ist ein gültiger leerer Batch. Jedes der ersten drei Felder darf nicht leer sein und weder ein NUL-Zeichen noch umgebende Leerzeichen enthalten. Die Menge schreibe ich als ganze Zahl von 1 bis 9223372036854775807, in Dezimalziffern ohne Vorzeichen und ohne führende Nullen.

Für einen angenommenen Batch (Exit 0) oder einen abgelehnten Batch (Exit 2) gebe ich einen JSON-Bericht mit der Zeilenzahl und allen Belegen vor und nach dem Batch aus, sortiert nach Receipt-ID. Bei einer Ablehnung sind die Zähler für eingefügte und für wiederholte Belege beide null. Ein Fehler bei Datei, Datenbank oder Berichtsausgabe schreibt eine Diagnose auf Standard Error und endet mit Status 1. Schlägt das Schreiben des Berichts nach einem erfolgreichen Import fehl, sind die Belege bereits committet.

## Die Tests ausführen

Ich führe die Offline-Testsuite im Wurzelverzeichnis des Repositorys aus.

```sh
tests/run.sh
```

Mit `PYTHON` lässt sich ein anderer Interpreter wählen. Die Import-Tests verwenden temporäre Datenbanken und öffnen sie erneut, um zu prüfen, welche Zeilen dauerhaft gespeichert wurden.

Ich habe sequentielle Importe getestet. Nebenläufige Importe, Wiederherstellung nach einem Absturz und die Performance bei großen Dateien habe ich nicht getestet. Weil der ganze Ledger ausgegeben wird, lassen sich Vorher- und Nachher-Zustand in kleinen Beispielen leicht vergleichen.
