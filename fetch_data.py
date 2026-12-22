"""Holt Kurse von Yahoo Finance und speichert sie im Ordner data/.

1. Märkte (Indizes, Rohstoffe, Krypto, Währungen, ETFs):
   je eine CSV mit Date,Open,Close  ->  data/<id>.csv
2. Aktien (S&P 500 und DAX 40):
   Veränderung über Tag/Woche/Monat/3 Monate/Jahresbeginn/1 Jahr  ->  data/movers.json
3. data/index.json sagt dem Dashboard, was es gibt.

Nur Python-Standardbibliothek, keine Installation nötig.
Neue Märkte: Zeile in MARKETS ergänzen (Gruppe, id, Anzeigename, Yahoo-Symbol).
"""
import csv
import datetime as dt
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

OUT = pathlib.Path(__file__).parent / "data"
UA = "Mozilla/5.0 (compatible; trading-dashboard)"
FIRST_DAY = "1995-01-01"  # ältere Daten werden abgeschnitten (spart Platz)

# (Gruppe, id, Anzeigename, Yahoo-Symbol)
MARKETS = [
    ("Indizes", "dax", "DAX", "^GDAXI"),
    ("Indizes", "mdax", "MDAX", "^MDAXI"),
    ("Indizes", "sx5e", "Euro Stoxx 50", "^STOXX50E"),
    ("Indizes", "spx", "S&P 500", "^GSPC"),
    ("Indizes", "dji", "Dow Jones", "^DJI"),
    ("Indizes", "ndx", "Nasdaq 100", "^NDX"),
    ("Indizes", "ixic", "Nasdaq Composite", "^IXIC"),
    ("Indizes", "rut", "Russell 2000", "^RUT"),
    ("Indizes", "ftse", "FTSE 100", "^FTSE"),
    ("Indizes", "cac", "CAC 40", "^FCHI"),
    ("Indizes", "smi", "SMI (Schweiz)", "^SSMI"),
    ("Indizes", "n225", "Nikkei 225", "^N225"),
    ("Indizes", "hsi", "Hang Seng", "^HSI"),
    ("ETFs", "world", "MSCI World (EUR)", "EUNL.DE"),
    ("ETFs", "vt", "Welt gesamt (VT)", "VT"),
    ("ETFs", "eem", "Schwellenländer (EEM)", "EEM"),
    ("ETFs", "tlt", "US-Staatsanleihen (TLT)", "TLT"),
    ("ETFs", "lqd", "Firmenanleihen (LQD)", "LQD"),
    ("Rohstoffe", "gold", "Gold", "GC=F"),
    ("Rohstoffe", "silber", "Silber", "SI=F"),
    ("Rohstoffe", "platin", "Platin", "PL=F"),
    ("Rohstoffe", "kupfer", "Kupfer", "HG=F"),
    ("Rohstoffe", "wti", "Öl (WTI)", "CL=F"),
    ("Rohstoffe", "brent", "Öl (Brent)", "BZ=F"),
    ("Rohstoffe", "gas", "Erdgas", "NG=F"),
    ("Rohstoffe", "weizen", "Weizen", "ZW=F"),
    ("Krypto", "btc", "Bitcoin", "BTC-USD"),
    ("Krypto", "eth", "Ethereum", "ETH-USD"),
    ("Krypto", "sol", "Solana", "SOL-USD"),
    ("Währungen", "eurusd", "Euro / US-Dollar", "EURUSD=X"),
    ("Währungen", "usdjpy", "US-Dollar / Yen", "USDJPY=X"),
    ("Währungen", "eurchf", "Euro / Franken", "EURCHF=X"),
]

DAX40 = [
    "ADS.DE", "AIR.DE", "ALV.DE", "BAS.DE", "BAYN.DE", "BEI.DE", "BMW.DE",
    "BNR.DE", "CBK.DE", "CON.DE", "DTG.DE", "DBK.DE", "DB1.DE", "DHL.DE",
    "DTE.DE", "EOAN.DE", "FRE.DE", "FME.DE", "HNR1.DE", "HEI.DE", "HEN3.DE",
    "IFX.DE", "MBG.DE", "MRK.DE", "MTX.DE", "MUV2.DE", "P911.DE", "PAH3.DE",
    "QIA.DE", "RHM.DE", "RWE.DE", "SAP.DE", "SRT3.DE", "SIE.DE", "ENR.DE",
    "SHL.DE", "SY1.DE", "VOW3.DE", "VNA.DE", "ZAL.DE",
]

# Notlösung, falls die S&P-500-Liste nicht geladen werden kann
SP_FALLBACK = (
    "AAPL MSFT NVDA AMZN GOOGL META TSLA BRK-B AVGO LLY JPM V UNH XOM MA COST "
    "HD PG JNJ ORCL ABBV BAC KO MRK CVX NFLX CRM AMD PEP ADBE TMO WMT LIN MCD "
    "CSCO ACN ABT DIS GE TXN QCOM INTU IBM CAT VZ AMGN PFE AMAT ISRG NOW GS "
    "SPGI MS UBER BKNG RTX HON NEE LOW UNP T PGR AXP BLK SYK ELV DE BA SCHW "
    "COP LMT PLD TJX MDT ADP VRTX C MMC FI CB MU LRCX PANW GILD BMY SBUX INTC "
    "ADI KLAC MO ETN ZTS CI CME SO DUK NKE UPS PYPL"
).split()


def get_json(symbol, rng):
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.parse.quote(symbol)
        + f"?range={rng}&interval=1d"
    )
    last = None
    for attempt in range(4):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": UA, "Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            last = e
        except Exception as e:  # Netzwerkfehler
            last = e
        time.sleep(2 * (attempt + 1))
    raise last


def day(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d")


def fetch_market(symbol):
    res = get_json(symbol, "max")["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    rows = {}
    for t, o, c in zip(res["timestamp"], q["open"], q["close"]):
        if o is None or c is None or o <= 0 or c <= 0:
            continue
        d = day(t)
        if d >= FIRST_DAY:
            rows[d] = (d, round(o, 4), round(c, 4))
    return [rows[k] for k in sorted(rows)]


def do_market(m):
    group, sid, name, symbol = m
    try:
        rows = fetch_market(symbol)
        if len(rows) < 100:
            raise ValueError("zu wenige Zeilen")
        with open(OUT / f"{sid}.csv", "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Date", "Open", "Close"])
            w.writerows(rows)
        print(f"OK     {name}: {len(rows)} Tage, letzter {rows[-1][0]}")
    except Exception as e:
        print(f"FEHLER {name} ({symbol}): {e}")
    return (OUT / f"{sid}.csv").exists()


def sp500_list():
    try:
        req = urllib.request.Request(
            "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
            headers={"User-Agent": UA},
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            html = r.read().decode("utf-8", "replace")
        html = html.split('id="Selected_changes')[0]
        syms = re.findall(
            r'<td><a[^>]*class="external text"[^>]*>([A-Za-z.\-]{1,6})</a>',
            html,
            re.S,
        )
        syms = [s.replace(".", "-") for s in syms]
        syms = list(dict.fromkeys(syms))
        if len(syms) >= 400:
            print(f"S&P-500-Liste: {len(syms)} Werte")
            return syms
    except Exception as e:
        print("S&P-500-Liste nicht ladbar:", e)
    print("Nutze Notliste für die US-Aktien")
    return SP_FALLBACK


def stock_changes(symbol):
    res = get_json(symbol, "2y")["chart"]["result"][0]
    meta = res.get("meta", {})
    rows = [
        (day(t), c)
        for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"])
        if c is not None and c > 0
    ]
    if len(rows) < 30:
        raise ValueError("zu wenige Daten")
    last_date, last = rows[-1]

    def back(n):
        return round(last / rows[-1 - n][1] - 1, 5) if len(rows) > n else None

    prev = [r for r in rows if r[0][:4] < last_date[:4]]
    ytd = round(last / prev[-1][1] - 1, 5) if prev else None
    return {
        "s": symbol,
        "n": meta.get("shortName") or meta.get("longName") or symbol,
        "r": "DE" if symbol.endswith(".DE") else "US",
        "c": meta.get("currency", ""),
        "p": round(last, 2),
        "date": last_date,
        "d1": back(1),
        "w1": back(5),
        "m1": back(21),
        "m3": back(63),
        "ytd": ytd,
        "y1": back(252),
    }


def do_stock(symbol):
    try:
        return stock_changes(symbol)
    except Exception:
        return None


def main():
    OUT.mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=5) as ex:
        ok = list(ex.map(do_market, MARKETS))
    series = [
        {"id": m[1], "name": m[2], "group": m[0], "file": f"{m[1]}.csv"}
        for m, good in zip(MARKETS, ok)
        if good
    ]
    if not series:
        sys.exit("Keine Marktdaten verfügbar")

    symbols = list(dict.fromkeys(sp500_list() + DAX40))
    with ThreadPoolExecutor(max_workers=6) as ex:
        stocks = [s for s in ex.map(do_stock, symbols) if s]
    print(f"Aktien: {len(stocks)} von {len(symbols)} geladen")
    index = {"updated": dt.date.today().isoformat(), "series": series}
    if len(stocks) >= 20:
        newest = max(s["date"] for s in stocks)
        limit = (dt.date.fromisoformat(newest) - dt.timedelta(days=10)).isoformat()
        stocks = [s for s in stocks if s["date"] >= limit]  # ausgelistete raus
        with open(OUT / "movers.json", "w") as f:
            json.dump({"updated": index["updated"], "asof": newest, "stocks": stocks}, f)
        index["movers"] = "movers.json"
    with open(OUT / "index.json", "w") as f:
        json.dump(index, f, indent=1, ensure_ascii=False)


if __name__ == "__main__":
    main()
