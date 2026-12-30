"""JPeaK Markets: aktuelle Kurse während des Handelstags für Märkte und Hauptwerte.

Je Wert: [Kurs, Eröffnungskurs, Schluss des Vortags, Zeitpunkt, Handelstag, 1 = Handelstag beendet]. Die Börsen liefern über Yahoo teils 15 bis 20 Minuten
verzögert. Abgefragt wird nur, was gerade handelt, dazu einmal kurz nach Börsenschluss der endgültige Schlusskurs.
Verlauf, Rechner und Strategien nutzen weiter die Schlusskurse aus fetch_data.py.

Aufruf:  python kurse_live.py alt.json neu.json
         python kurse_live.py --warten   (wartet auf Eröffnung oder Schluss, endet mit 3, wenn nichts ansteht)
"""
import datetime as dt
import json
import os
import pathlib
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from zoneinfo import ZoneInfo

import fetch_data as fd

UTC = dt.timezone.utc
# Gruppe: Zeitzone, Eröffnung, Handelsschluss, übliche Verzögerung der Kurse in Minuten
HANDEL = {
    "EU": ("Europe/Berlin", "09:00", "17:35", 16),
    "US": ("America/New_York", "09:30", "16:00", 1),
    "JP": ("Asia/Tokyo", "09:00", "15:30", 20),
    "HK": ("Asia/Hong_Kong", "09:30", "16:00", 16),
}
# Zu diesen Zeitpunkten soll möglichst genau abgefragt werden (Ortszeit): kurz nach Eröffnung und nach Schluss
ANKER = [("Asia/Tokyo", "15:52"), ("Europe/Berlin", "09:17"), ("Europe/Berlin", "17:53"),
         ("America/New_York", "09:33"), ("America/New_York", "16:03")]
FASSUNG = 2
NACHLAUF = 12  # Minuten nach Schluss wird noch einmal geprüft, manche Schlusskurse kommen etwas später
WARTEN = 52  # GitHub startet nicht jeden Lauf. Einer aus der knappen Stunde davor bleibt deshalb bis zum Zeitpunkt wach
SCHRITT = 15  # und holt bis dahin alle so viele Minuten neue Kurse


def gruppe_von(symbol):
    if symbol in ("^N225",):
        return "JP"
    if symbol in ("^HSI",):
        return "HK"
    if symbol.endswith(("=F", "=X", "-USD")):
        return "24"
    if symbol in fd.EUROPA_INDEX or ("." in symbol and symbol.rsplit(".", 1)[1] in fd.EUROPA):
        return "EU"
    return "US"


def um(zone, tag, uhr):
    h, m = map(int, uhr.split(":"))
    return dt.datetime(tag.year, tag.month, tag.day, h, m, tzinfo=ZoneInfo(zone))


def faellig(gruppe, jetzt, zuletzt):
    """Muss diese Gruppe jetzt abgefragt werden? zuletzt = Zeitpunkt der letzten erfolgreichen Abfrage"""
    if gruppe == "24":
        return True
    zone, auf, zu, spaet = HANDEL[gruppe]
    heute = jetzt.astimezone(ZoneInfo(zone)).date()
    if heute.weekday() < 5:
        start = um(zone, heute, auf) + dt.timedelta(minutes=spaet)
        ende = um(zone, heute, zu) + dt.timedelta(minutes=spaet + 1)
        if start <= jetzt <= ende + dt.timedelta(minutes=NACHLAUF):
            return True
    if not zuletzt:
        return True
    # Nach Börsenschluss genügt eine Abfrage, die den endgültigen Schlusskurs enthält
    for zurueck in range(8):
        tag = heute - dt.timedelta(days=zurueck)
        if tag.weekday() < 5:
            ende = um(zone, tag, zu) + dt.timedelta(minutes=spaet + 1)
            if ende <= jetzt:
                return zuletzt < ende + dt.timedelta(minutes=NACHLAUF)
    return False


def beendet(symbol, tag_, jetzt):
    """1, wenn der Handelstag dieses Kurses beim Abruf schon vorbei war (dann ist es der Schlusskurs)"""
    g = gruppe_von(symbol)
    if g == "24":
        return 0
    zone, _, zu, spaet = HANDEL[g]
    return int(jetzt >= um(zone, dt.date.fromisoformat(tag_), zu) + dt.timedelta(minutes=spaet + 1))


def naechste_pause(jetzt):
    """Minuten bis zur nächsten Abfrage in diesem Lauf. None: kein wichtiger Zeitpunkt in Sicht, der Lauf kann enden."""
    reste = []
    for zone, uhr in ANKER:
        tag = jetzt.astimezone(ZoneInfo(zone)).date()
        if tag.weekday() < 5:
            rest = (um(zone, tag, uhr) - jetzt).total_seconds() / 60
            if 0 < rest <= WARTEN:
                reste.append(rest)
    if not reste:
        return None
    rest = min(reste)
    return rest if rest <= SCHRITT * 1.6 else SCHRITT


def aus_kopf(meta):
    """[Kurs, None, Schluss des Vortags, Zeitpunkt, Handelstag] aus den Kopfdaten von Yahoo"""
    p, v, t = meta["regularMarketPrice"], meta["chartPreviousClose"], int(meta["regularMarketTime"])
    if meta.get("currency") in ("GBp", "GBX"):
        p, v = p / 100, v / 100
    if not (p > 0 and v > 0) or not 0.3 < p / v < 3:
        raise ValueError("Kurs unplausibel")
    return [fd.r5(p), None, fd.r5(v), t, fd.tag(t, fd.zone_von({"meta": meta}))]


def einzeln(symbol):
    """Tagesansicht eines Wertes, enthält auch den Eröffnungskurs"""
    letzter = None
    for s in filter(None, (symbol, fd.ALTERNATIV.get(symbol))):
        try:
            res = json.loads(fd.http(
                f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(s)}?range=1d&interval=1d",
                tries=2, timeout=20))["chart"]["result"][0]
            r = aus_kopf(res["meta"])
            pence = 100 if res["meta"].get("currency") in ("GBp", "GBX") else 1
            zone = fd.zone_von(res)
            for t, o in zip(res.get("timestamp") or [], res["indicators"]["quote"][0].get("open") or []):
                if o and fd.tag(t, zone) == r[4] and 0.5 < o / pence / r[0] < 2:
                    r[1] = fd.r5(o / pence)
            return r
        except Exception as e:
            letzter = e
    raise letzter


def letzte_schlusskurse(kennung):
    """{Tag: Schlusskurs} der letzten Tage aus den eigenen Daten"""
    try:
        zeilen = (fd.OUT / f"{kennung}.csv").read_text(encoding="utf-8").split("\n")
        return {z.split(",")[0]: float(z.split(",")[2]) for z in zeilen[-8:] if z.count(",") >= 2 and z[0].isdigit()}
    except Exception:
        return {}


def innertags(symbol):
    """Kurse der letzten fünf Tage in Schritten von 15 Minuten: {Tag: (erster, letzter)}"""
    res = json.loads(fd.http(
        f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range=5d&interval=15m&includePrePost=false",
        tries=2, timeout=20))["chart"]["result"][0]
    zone, q, tage = fd.zone_von(res), res["indicators"]["quote"][0], {}
    for t, o, c in zip(res.get("timestamp") or [], q["open"], q["close"]):
        if c:
            tag = fd.tag(t, zone)
            tage[tag] = (tage[tag][0] if tag in tage else o or c, c)
    return tage


def vortag_waehlen(symbol, tag_, kopf, eigene, tage):
    """Schlusskurs des Vortags. Yahoo nennt bei manchen Indizes einen zu alten, deshalb die Gegenprobe.

    kopf = Angabe von Yahoo, eigene = gespeicherte Schlusskurse, tage = Verlauf der letzten Tage.
    Ergebnis: (Schlusskurs, Herkunft)
    """
    rund = gruppe_von(symbol) == "24"
    frueher = sorted(t for t in tage if t < tag_)
    davor = frueher[-1] if frueher else None
    if len(frueher) > 1 and fd.eingefroren(symbol, *map(fd.r5, tage[davor]), fd.r5(tage[frueher[-2]][1])) \
            and davor not in eigene and abs(kopf / tage[davor][1] - 1) < 0.03:
        return kopf, "yahoo"  # der Verlauf des Vortags ist eingefroren und taugt nicht zur Gegenprobe
    # An halben Handelstagen (24. und 31. Dezember) fehlt der Verlauf mancher Indizes. Kennen unsere Daten einen neueren
    # Handelstag vor heute, gilt dessen Schlusskurs.
    eigener = max((t for t in eigene if t < tag_), default="")
    if not rund and davor and eigener > davor and abs(eigene[eigener] / tage[davor][1] - 1) < 0.1:
        return eigene[eigener], "eigene"
    if davor is None:  # kein Verlauf: dann muss der letzte Werktag in den eigenen Daten stehen
        d = dt.date.fromisoformat(tag_) - dt.timedelta(days=1)
        while d.weekday() > 4 and not rund:
            d -= dt.timedelta(days=1)
        eigen = eigene.get(d.isoformat())
        return (eigen, "eigene") if eigen and not rund else (kopf, "yahoo?")
    probe = tage[davor][1]
    if not rund and davor in eigene and abs(eigene[davor] / probe - 1) < 0.01:
        return eigene[davor], "eigene"
    if abs(kopf / probe - 1) < (0.02 if rund else 0.003):
        return kopf, "yahoo"
    # Rohstoffe: Springt Yahoo auf den nächsten Terminkontrakt, passt der Verlauf nicht mehr zum Kurs. Dann gilt der Vortag
    # des neuen Kontrakts, außer die Angabe ist nur ein alter Schlusskurs aus unseren Daten.
    if symbol.endswith("=F") and not any(
            abs(kopf / e - 1) < 0.001 for t, e in eigene.items() if t < davor):
        return kopf, "kontraktwechsel"
    return fd.r5(probe), "verlauf"


def vortage_pruefen(werte, maerkte):
    """Prüft bei allen Märkten den Schlusskurs des Vortags und berichtigt ihn. {Kennung: Herkunft}"""
    dran_ = {k: s for k, s in maerkte.items() if s in werte}
    tage, _ = viele(innertags, list(dran_.values()), 6)
    woher = {}
    for k, s in dran_.items():
        r = werte[s]
        r[2], woher[k] = vortag_waehlen(s, r[4], r[2], letzte_schlusskurse(k), tage.get(s, {}))
        if woher[k] == "kontraktwechsel":
            r[1] = None  # der erste Kurs des Tages gehört noch zum alten Kontrakt
        elif not r[1] and r[4] in tage.get(s, {}):
            r[1] = fd.r5(tage[s][r[4]][0])
    return woher


def vortag_aktien(werte, aktien, tage):
    """Am Ex-Tag zieht Yahoo die Dividende vom Schlusskurs des Vortags ab. Die Seite rechnet mit dem echten Schlusskurs.

    aktien = gespeicherte Schlusskurse, tage = Handelstage dazu. Passt der gespeicherte Kurs bei fast allen Werten einer
    Börse zur Angabe von Yahoo, ist es der Schlusskurs des Vortags und gilt für alle. Ergebnis: Zahl der Berichtigungen
    """
    gruppen, zahl = {}, 0
    for s, r in werte.items():
        if aktien.get(s) and tage.get(s) and tage[s] < r[4]:
            gruppen.setdefault((s.rsplit(".", 1)[1] if "." in s else "US", tage[s], r[4]), []).append(s)
    for liste in gruppen.values():
        ab = {s: abs(werte[s][2] / aktien[s] - 1) for s in liste}
        if len(liste) >= 4 and sum(a < 0.0005 for a in ab.values()) >= 0.7 * len(liste):
            for s, a in ab.items():
                if 0.0005 <= a < 0.13:  # größere Abstände können ein Aktiensplit sein
                    werte[s][2] = fd.r5(aktien[s])
                    zahl += 1
    return zahl


def sammelabruf(symbole):
    """Kopfdaten für bis zu 20 Werte in einer Anfrage: {Symbol: [...]}"""
    raw = fd.http("https://query1.finance.yahoo.com/v7/finance/spark?symbols=" + urllib.parse.quote(",".join(symbole), safe=",")
                  + "&range=1d&interval=1d&indicators=close&includeTimestamps=true&includePrePost=false", tries=2, timeout=25)
    out = {}
    for z in json.loads(raw)["spark"]["result"]:
        try:
            out[z["symbol"]] = aus_kopf(z["response"][0]["meta"])
        except Exception:
            continue
    return out


def viele(fn, liste, helfer=8):
    """Führt fn für alle Einträge aus. {Eintrag: Ergebnis}, Fehler werden gezählt."""
    fehler, gut = {}, []

    def eins(x):
        if fd.BREMSE["zahl"] > 3 or (not gut and sum(fehler.values()) > 25):  # gebremst oder ganz gesperrt
            return x, None
        try:
            r = fn(x)
            gut.append(1)
            return x, r
        except Exception as e:
            k = str(e)[:60]
            fehler[k] = fehler.get(k, 0) + 1
            return x, None

    with ThreadPoolExecutor(max_workers=helfer) as ex:
        out = {x: r for x, r in ex.map(eins, liste) if r}
    return out, fehler


def holen(symbole, vorher):
    """Aktuelle Kurse. Zuerst als Sammelabruf, sonst Wert für Wert. Eröffnungskurse werden je Tag nur einmal geholt."""
    werte, weg, fehler = {}, "einzeln", {}
    if len(symbole) > 25:
        probe = [s for s in ("^GDAXI", "SAP.DE", "AAPL", "GC=F", "EURUSD=X", "NESN.SW") if s in symbole]
        try:
            a = sammelabruf(probe)
            b, _ = viele(einzeln, probe)
            gut = [s for s in probe if s in a and s in b and a[s][4] == b[s][4]
                   and abs(a[s][0] / b[s][0] - 1) < 0.015 and abs(a[s][2] / b[s][2] - 1) < 0.001]
            if len(probe) >= 2 and len(gut) >= len(probe) - 1:
                pakete = [tuple(symbole[i:i + 20]) for i in range(0, len(symbole), 20)]
                teile, fehler = viele(sammelabruf, pakete, 4)
                for t in teile.values():
                    werte.update(t)
                weg = "sammel"
            else:
                fehler = {f"Sammelabruf passt nicht ({len(gut)} von {len(probe)})": 1}
        except Exception as e:
            fehler = {f"Sammelabruf: {str(e)[:60]}": 1}
    rest = []
    for s in symbole:
        r, a = werte.get(s), vorher.get(s)
        if r and a and a[4] == r[4] and a[1]:
            r[1] = a[1]  # Eröffnung des Tages ist schon bekannt
        elif not r or time.time() - r[3] < 86400:
            rest.append(s)
    neu, f2 = viele(einzeln, rest)
    werte.update(neu)
    fehler.update(f2)
    return werte, weg, fehler


def hauptprogramm(alt, maerkte, aktien, jetzt, tage=None, alles=False):
    """maerkte: {Kennung: Symbol}, aktien: {Symbol: letzter Schlusskurs}, tage: {Symbol: Handelstag dazu}

    alles = auch Börsen abfragen, die heute schon ihren Schlusskurs haben
    """
    if alt.get("fassung") != FASSUNG:  # nach einer Änderung am Verfahren alles neu holen
        alt = {}
    zuletzt = {g: dt.datetime.fromisoformat(z.replace("Z", "+00:00")) for g, z in alt.get("g", {}).items()}
    m_alt, w_alt = alt.get("m", {}), alt.get("w", {})
    if alles:
        zuletzt = {}
    dran = {g for g in (*HANDEL, "24") if faellig(g, jetzt, zuletzt.get(g))}
    vorher = {**w_alt, **{sy: m_alt[k] for k, sy in maerkte.items() if k in m_alt}}
    symbole = list(dict.fromkeys(s for s in [*maerkte.values(), *aktien] if gruppe_von(s) in dran))
    werte, weg, fehler = holen(symbole, vorher)
    woher = vortage_pruefen(werte, maerkte)
    ex = vortag_aktien(werte, aktien, tage or {})
    print(f"Vortag bei Aktien: {ex} Mal um die Dividende berichtigt")
    print("Vortag:", ", ".join(f"{k} {w}" for k, w in woher.items() if w != "eigene") or "alle aus eigenen Daten")
    for k, s in maerkte.items():  # Yahoo führt den Kurs nicht weiter: dann gilt der letzte Schlusskurs aus unseren Daten
        for quelle, name in ((werte, s), (vorher, s)):
            r = quelle.get(name)
            if r and fd.eingefroren(s, r[1], r[0], r[2]):
                del quelle[name]
                print(f"{k}: eingefrorener Kurs nicht übernommen")
    for s, p in aktien.items():  # zum Beispiel bei einem Aktiensplit oder falschen Daten
        if s in werte and p and not 0.4 < werte[s][0] / p < 2.5:
            del werte[s]
    for s, r in werte.items():
        r[5:] = [beendet(s, r[4], jetzt)]
    gruppen = dict(alt.get("g", {}))
    stempel = jetzt.strftime("%Y-%m-%dT%H:%MZ")
    for g in dran:
        ganz = [s for s in symbole if gruppe_von(s) == g]
        if ganz and sum(s in werte for s in ganz) >= 0.6 * len(ganz):
            gruppen[g] = stempel
        print(f"{g}: {sum(s in werte for s in ganz)} von {len(ganz)} Werten, mit Eröffnung {sum(bool(werte.get(s, [0, 0])[1]) for s in ganz)}")
    neu = {**vorher, **werte}
    print(f"Weg: {weg}, Gruppen: {', '.join(sorted(dran)) or 'keine'}, Fehler: {fehler or 'keine'}")
    # Ohne die eigenen Schlusskurse ließe sich der Vortag nicht prüfen, dann zeigt die Seite diese Kurse nicht an
    geprueft = any(letzte_schlusskurse(k) for k in maerkte)
    return {"fassung": FASSUNG if geprueft else 0, "stand": stempel if werte else alt.get("stand", ""), "weg": weg, "g": gruppen, "vortag": {**alt.get("vortag", {}), **woher},
            "fehler": dict(sorted(fehler.items(), key=lambda x: -x[1])[:4]),
            "m": {k: neu[s] for k, s in maerkte.items() if s in neu}, "w": {s: neu[s] for s in aktien if s in neu}}


def main():
    if sys.argv[1:] == ["--warten"]:
        pause = naechste_pause(dt.datetime.now(UTC))
        if pause is None:
            sys.exit(3)
        print(f"Warte {pause:.0f} Minuten", flush=True)
        time.sleep(pause * 60 + 2)
        return
    alt_pfad, neu_pfad = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    try:
        alt = json.loads(alt_pfad.read_text(encoding="utf-8"))
        assert isinstance(alt.get("w"), dict)
    except Exception:
        alt = {}
    eintraege = [e for e in fd.lies_uebersicht("aktien.json").values() if not e.get("fo")]  # Fonds haben nur einen Preis am Tag
    aktien = {e["s"]: e["p"] for e in eintraege}
    tage = {e["s"]: e.get("d") or "" for e in eintraege}
    maerkte = {m[1]: m[3] for m in fd.MARKETS}
    neu = hauptprogramm(alt, maerkte, aktien, dt.datetime.now(UTC), tage,
                        os.environ.get("GITHUB_EVENT_NAME") == "push")  # nach einem Upload alles frisch holen
    neu_pfad.write_text(json.dumps(neu, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main()
