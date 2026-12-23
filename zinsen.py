"""Holt Zinsen und Inflation von EZB und Bundesbank und speichert sie in data/zinsen.json.

Was geklappt hat, steht in data/zinsen_protokoll.txt.
Läuft getrennt vom Kurs-Skript: Fällt hier etwas aus, bleiben die Kurse davon unberührt, und umgekehrt.
Jede Reihe hat Ausweichquellen. Klappt keine, bleibt der letzte gespeicherte Stand stehen.
"""
import csv
import datetime as dt
import gzip
import io
import json
import pathlib
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

ZIEL = pathlib.Path("data/zinsen.json")
KENNUNG = "JPeaKMarkets/1.0 (https://github.com/JPK242527/Trading-Dashboard) python-urllib"
EZB = "https://data-api.ecb.europa.eu/service/data/{}?format=csvdata"
BBK = "https://api.statistiken.bundesbank.de/rest/data/{}?format=sdmx_csv&lang=en"


def mir(kennung):
    """Zinssätze der Banken in Deutschland für Privatkunden. Die Bundesbank antwortet deutlich schneller als die EZB."""
    return [("Bundesbank", f"BBIM1/M.DE.B.{kennung}.R.A.2250.EUR.N"), ("EZB", f"MIR/M.DE.B.{kennung}.R.A.2250.EUR.N")]


# Kennung: (Quellen der Reihe nach, kleinster und größter glaubhafter Wert, höchstens so viele Tage alt, Mindestzahl Werte)
REIHEN = {
    # Einlagesatz der EZB, nur an den Tagen der Änderung
    "leit": ([("EZB", "FM/B.U2.EUR.4F.KR.DFR.LEV"), ("EZB", "FM/D.U2.EUR.4F.KR.DFR.LEV"),
              ("Bundesbank", "BBIN1/M.D0.ECB.ECBFAC.EUR.ME")], -2, 15, 1200, 10),
    # Verbraucherpreisindex für Deutschland (2020 = 100)
    "vpi": ([("Bundesbank", "BBDP1/M.DE.N.VPI.C.A00000.I20.A"), ("Bundesbank", "BBDP1/M.DE.N.VPI.C.A00000.I20.L")], 40, 400, 100, 200),
    # Tägliche Rendite der jüngsten zehnjährigen Bundesanleihe
    "bund": ([("Bundesbank", "BBSSY/D.REN.EUR.A630.000000WT1010.A"),
              ("Bundesbank", "BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A")], -2, 15, 21, 200),
    "tg": (mir("L21.A"), -1, 15, 130, 100),      # täglich fällige Einlagen: Girokonto und Tagesgeld
    "fg1": (mir("L22.F"), -1, 15, 130, 100),     # Festgeld bis 1 Jahr
    "fg2": (mir("L22.G"), -1, 15, 130, 100),     # Festgeld über 1 bis 2 Jahre
    "fg3": (mir("L22.H"), -1, 15, 130, 100),     # Festgeld über 2 Jahre
    "bk0": (mir("A2C.A"), 0, 20, 130, 100),      # Baukredit, Durchschnitt aller Zinsbindungen
    "bk1": (mir("A2C.F"), 0, 20, 130, 100),      # Baukredit, variabel oder bis 1 Jahr fest
    "bk5": (mir("A2C.I"), 0, 20, 130, 100),      # Baukredit, über 1 bis 5 Jahre fest
    "bk10": (mir("A2C.O"), 0, 20, 130, 100),     # Baukredit, über 5 bis 10 Jahre fest
    "bk15": (mir("A2C.P"), 0, 20, 130, 100),     # Baukredit, über 10 Jahre fest
    "rk": (mir("A2B.A"), 0, 25, 130, 100),       # Ratenkredit
}
AB = {"vpi": "1991-01", "leit": "1999-01", "bund": "2000-01"}  # Bankzinsen: Die einheitliche Statistik beginnt 2003


SCHLUSS = time.monotonic() + 200  # danach wird nichts mehr abgerufen, damit das Erreichte sicher gespeichert wird
AUSFALL = {}  # Zahl der Reihen hintereinander, bei denen eine Quelle gar nicht geantwortet hat


def laden(url):
    fehler, quelle = None, url.split("/")[2]
    if AUSFALL.get(quelle, 0) >= 3:
        raise ConnectionError("Quelle antwortet heute nicht")
    for versuch in range(1 if AUSFALL.get(quelle) else 3):
        if time.monotonic() > SCHLUSS:
            raise fehler or TimeoutError("Zeit ist um")
        try:
            anfrage = urllib.request.Request(url, headers={
                "User-Agent": KENNUNG, "Accept": "*/*", "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(anfrage, timeout=30) as r:
                roh = r.read(30_000_000)
            AUSFALL[quelle] = 0
            return (gzip.decompress(roh) if roh[:2] == b"\x1f\x8b" else roh).decode("utf-8-sig", "replace")
        except Exception as e:
            fehler = e
            if getattr(e, "code", 0) in (400, 401, 403, 404, 406):
                break  # die Quelle antwortet, hat aber diese Reihe nicht
            time.sleep(2 * (versuch + 1))
    if not hasattr(fehler, "code"):
        AUSFALL[quelle] = AUSFALL.get(quelle, 0) + 1
    raise fehler


def lesen(text):
    """Liest SDMX-CSV (Komma oder Semikolon getrennt) in {Zeitraum: Wert}"""
    kopf = text.lstrip().split("\n", 1)[0]
    trenner = ";" if kopf.count(";") > kopf.count(",") else ","
    werte = {}
    for z in csv.DictReader(io.StringIO(text.lstrip()), delimiter=trenner):
        tag, wert = (z.get("TIME_PERIOD") or "").strip(), (z.get("OBS_VALUE") or "").strip()
        if not tag or not wert or wert.lower() in ("nan", ".", "-"):
            continue
        if trenner == ";" and "," in wert:
            wert = wert.replace(".", "").replace(",", ".")
        werte[tag] = float(wert)
    return werte


def als_tag(zeitraum):
    """Monate zählen bis zum Monatsende"""
    if len(zeitraum) == 7:
        j, m = int(zeitraum[:4]), int(zeitraum[5:])
        return dt.date(j + m // 12, m % 12 + 1, 1) - dt.timedelta(days=1)
    return dt.date.fromisoformat(zeitraum)


def pruefen(werte, kleinst, groesst, alter, anzahl, heute):
    if len(werte) < anzahl:
        raise ValueError(f"nur {len(werte)} Werte")
    falsch = [t for t, v in werte.items() if not kleinst <= v <= groesst]
    if falsch:
        raise ValueError(f"unglaubwürdiger Wert am {falsch[-1]}: {werte[falsch[-1]]}")
    if (heute - als_tag(max(werte))).days > alter:
        raise ValueError(f"letzter Wert ist vom {max(werte)}")


def ausduennen(kennung, werte, heute):
    tage = sorted(werte)
    if kennung == "leit":  # nur die Tage, an denen sich etwas ändert
        return [t for i, t in enumerate(tage) if i == 0 or werte[t] != werte[tage[i - 1]]]
    if kennung == "bund":  # ältere Tageswerte wöchentlich, das reicht für das Diagramm
        grenze = (heute - dt.timedelta(days=400)).isoformat()
        woche = {als_tag(t).isocalendar()[:2]: t for t in tage if t < grenze}
        return sorted(woche.values()) + [t for t in tage if t >= grenze]
    return tage


def hole(kennung, alt, heute):
    quellen, kleinst, groesst, alter, anzahl = REIHEN[kennung]
    fehler = []
    for quelle, schluessel in quellen:
        try:
            werte = lesen(laden((EZB if quelle == "EZB" else BBK).format(schluessel)))
            werte = {t: v for t, v in werte.items() if t >= AB.get(kennung, "2003-01")}
            pruefen(werte, kleinst, groesst, alter, anzahl, heute)
            if alt and alt["t"] and max(werte) < alt["t"][-1]:
                raise ValueError("älter als der gespeicherte Stand")
            tage = ausduennen(kennung, werte, heute)
            return {"t": tage, "v": [round(werte[t], 4) for t in tage], "q": quelle, "k": schluessel.replace("/", ".", 1)}, fehler
        except Exception as e:
            fehler.append(f"{quelle} {schluessel}: {type(e).__name__} {str(e)[:120]}")
    return alt, fehler


def inflation(vpi):
    """Inflationsrate aus dem Index: Veränderung zum Vorjahresmonat, auf eine Stelle gerundet wie beim Statistischen Bundesamt"""
    w = dict(zip(vpi["t"], vpi["v"]))
    vor = lambda t: f"{int(t[:4]) - 1}{t[4:]}"
    tage = [t for t in vpi["t"] if vor(t) in w]
    return {"t": tage, "v": [round((w[t] / w[vor(t)] - 1) * 100 + 1e-9, 1) for t in tage], "q": vpi["q"], "k": vpi["k"]}


def hauptprogramm(ziel=ZIEL, heute=None):
    zeilen = [dt.datetime.now(dt.timezone.utc).strftime("Lauf vom %d.%m.%Y %H:%M UTC")]

    def melde(*teile):
        zeilen.append(" ".join(t for t in teile if t).rstrip())
        print(zeilen[-1], flush=True)

    try:
        return arbeite(ziel, heute, melde)
    finally:
        ziel.parent.mkdir(exist_ok=True)
        (ziel.parent / "zinsen_protokoll.txt").write_text("\n".join(zeilen) + "\n", encoding="utf-8")


def arbeite(ziel, heute, melde):
    heute = heute or dt.datetime.now(dt.timezone.utc).date()
    try:
        alt = json.loads(ziel.read_text(encoding="utf-8"))["r"]
    except Exception:
        alt = {}
    reihen, offen, neu = {}, {}, 0
    with ThreadPoolExecutor(4) as gleichzeitig:
        ergebnis = dict(zip(REIHEN, gleichzeitig.map(lambda k: hole(k, alt.get(k), heute), REIHEN)))
    for kennung, (reihe, fehler) in ergebnis.items():
        if reihe:
            reihen[kennung] = reihe
        frisch = reihe is not None and reihe is not alt.get(kennung)
        neu += frisch
        if not frisch:
            offen[kennung] = fehler
        melde(("OK    " if frisch else "FEHLT ") + kennung.ljust(5),
              f"{len(reihe['t'])} Werte, zuletzt {reihe['t'][-1]}: {reihe['v'][-1]} ({reihe['q']})" if reihe else "",
              " | ".join(fehler))
    if "vpi" in reihen:
        reihen["infl"] = inflation(reihen["vpi"])
        melde("      Inflation zuletzt", reihen["infl"]["t"][-1], str(reihen["infl"]["v"][-1]))
    if not neu:
        melde("Nichts Neues bekommen, der letzte Stand bleibt")
        return 1
    ziel.write_text(json.dumps({"stand": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "r": reihen,
                                "offen": offen}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    melde(f"Fertig: {neu} von {len(REIHEN)} Reihen geholt")
    return 0


if __name__ == "__main__":
    sys.exit(hauptprogramm())
