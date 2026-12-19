"""File the XNAS QQQ/TQQQ one-minute download into the desk's chartData folder.

One folder per instrument: chartData/qqq and chartData/tqqq. Each keeps the raw
Databento rows for that symbol and the desk's own one-minute cache
(databento-1m.csv: t,o,h,l,c,v), the same format historical_bars._read_cache reads.
"""
import csv, sys
from pathlib import Path
from datetime import datetime, timezone

SRC = Path(r"C:\Users\mrcsh\Downloads\chartData\XNAS-20261219-HCGCYBC6U3\xnas-itch-20211218-20261217.ohlcv-1m.csv")
CHARTS = Path(r"C:\develop\Python_practice\futuresTradingFund\chartData")
WANT = ("QQQ", "TQQQ")

raw_name = "xnas-itch-20211218-20261217.ohlcv-1m.csv"
folders = {}
raws = {}
writers = {}
rows = {s: {} for s in WANT}
for s in WANT:
    folder = CHARTS / s.lower()
    folder.mkdir(parents=True, exist_ok=True)
    folders[s] = folder
    handle = (folder / raw_name).open("w", encoding="utf-8", newline="")
    raws[s] = handle
    writers[s] = csv.writer(handle)

import calendar
_DAYS = {}

def epoch_of(text):
    """2021-12-18T00:00:00.000000000Z -> seconds. The day is cached; the clock is added."""
    day = text[:10]
    base = _DAYS.get(day)
    if base is None:
        base = calendar.timegm((int(day[0:4]), int(day[5:7]), int(day[8:10]), 0, 0, 0))
        _DAYS[day] = base
    return base + int(text[11:13]) * 3600 + int(text[14:16]) * 60 + int(text[17:19])

with SRC.open(encoding="utf-8", newline="") as handle:
    reader = csv.reader(handle)
    header = next(reader)
    for s in WANT:
        writers[s].writerow(header)
    i_ts = header.index("ts_event")
    i_o, i_h, i_l, i_c, i_v = (header.index(k) for k in ("open", "high", "low", "close", "volume"))
    i_sym = header.index("symbol")
    seen = 0
    for row in reader:
        symbol = row[i_sym]
        if symbol not in rows:
            continue
        seen += 1
        writers[symbol].writerow(row)
        try:
            epoch = epoch_of(row[i_ts])
            close = float(row[i_c])
            rows[symbol][epoch] = (float(row[i_o]), float(row[i_h]), float(row[i_l]), close, float(row[i_v] or 0))
        except (ValueError, IndexError):
            continue
        if seen % 500_000 == 0:
            print(f"  {seen:,} rows", flush=True)

for s in WANT:
    raws[s].close()

for s in WANT:
    path = folders[s] / "databento-1m.csv"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["t", "o", "h", "l", "c", "v"])
        for epoch in sorted(rows[s]):
            o, h, l, c, v = rows[s][epoch]
            writer.writerow([epoch, o, h, l, c, v])
    stamps = sorted(rows[s])
    first = datetime.fromtimestamp(stamps[0], timezone.utc)
    last = datetime.fromtimestamp(stamps[-1], timezone.utc)
    print(f"{s}: {len(stamps):,} minutes  {first:%Y-%m-%d %H:%M} -> {last:%Y-%m-%d %H:%M} UTC  -> {path}")
