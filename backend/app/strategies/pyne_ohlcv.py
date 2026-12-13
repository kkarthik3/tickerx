"""Write PyneCore's ``.ohlcv`` file from a platform CSV, with the timeframe given rather than guessed.

Runs inside the PyneCore runtime (``runtimes/pyne``), not the platform: it imports only PyneCore and the
standard library. ``pyne data convert-from`` guesses the period from the gaps between bars, and NSE
sessions end with a short bar (60m bars 09:15 … 15:15, the last one 15 minutes long), so it would read
hourly data as 15-minute data.

Usage: python pyne_ohlcv.py <in.csv> <out.ohlcv> <TradingView period, e.g. 60 or 1D>
CSV columns: time (Unix seconds), open, high, low, close, volume. No tick grid is stamped: adjusted Yahoo prices
are off the NSE 0.05 grid, and PyneCore 6.12.1 then writes a file it cannot read back.
"""
import csv
import sys

from pynecore.core.ohlcv import OHLCVWriter
from pynecore.types.ohlcv import OHLCV


def main(src: str, dst: str, period: str) -> int:
    n = 0
    with OHLCVWriter(dst, period, truncate=True, timezone="Asia/Kolkata") as w, w.batched():
        with open(src, newline="", encoding="utf-8") as fh:
            for r in csv.DictReader(fh):
                w.write(OHLCV(int(r["time"]) * 1000, float(r["open"]), float(r["high"]), float(r["low"]),
                              float(r["close"]), float(r["volume"])))
                n += 1
    print(n)
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:4]))
