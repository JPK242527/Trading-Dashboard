"""Holt Tageskurse (Open/Close) und speichert sie als CSV im Ordner data/.

Nur Python-Standardbibliothek, keine Installation nötig.
Neue Märkte: Zeile in SERIES ergänzen (id, Anzeigename, Yahoo-Symbol).
"""
import csv, json, sys, time, pathlib, urllib.parse, urllib.request
import datetime as dt

SERIES = [
    ("dax", "DAX", "^GDAXI"),
    ("spx", "S&P 500", "^GSPC"),
    ("ndx", "Nasdaq Composite", "^IXIC"),
    ("world", "MSCI World ETF (EUNL)", "EUNL.DE"),
]
OUT = pathlib.Path(__file__).parent / "data"


def fetch(symbol):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(symbol) + "?range=max&interval=1d")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    res = data["chart"]["result"][0]
    quote = res["indicators"]["quote"][0]
    rows = {}
    for t, o, c in zip(res["timestamp"], quote["open"], quote["close"]):
        if o is None or c is None or o <= 0 or c <= 0:
            continue
        day = dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d")
        rows[day] = (day, round(o, 4), round(c, 4))
    return [rows[k] for k in sorted(rows)]


def main():
    OUT.mkdir(exist_ok=True)
    ok = []
    for sid, name, symbol in SERIES:
        for attempt in range(3):
            try:
                rows = fetch(symbol)
                if len(rows) < 100:
                    raise ValueError("zu wenige Zeilen")
                with open(OUT / f"{sid}.csv", "w", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(["Date", "Open", "Close"])
                    w.writerows(rows)
                print(f"OK  {name}: {len(rows)} Tage, letzter {rows[-1][0]}")
                break
            except Exception as e:
                print(f"FEHLER {name} (Versuch {attempt + 1}): {e}")
                time.sleep(3)
        if (OUT / f"{sid}.csv").exists():
            ok.append({"id": sid, "name": name, "file": f"{sid}.csv"})
    if not ok:
        sys.exit("Keine Daten verfügbar")
    with open(OUT / "index.json", "w") as f:
        json.dump({"updated": dt.date.today().isoformat(), "series": ok}, f, indent=1)


if __name__ == "__main__":
    main()
