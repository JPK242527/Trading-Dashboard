"""JPeaK Markets: sammelt amtliche Meldungen für die Lasche "News".

Quellen sind die RSS-Angebote von EZB, Bundesbank, US-Notenbank Fed und Statistischem Bundesamt.
Übernommen werden nur Überschrift, Datum und Link, keine Texte und keine Bilder.

Aufruf:  python news.py alt.json neu.json
alt.json darf fehlen. Fällt eine Quelle aus, bleiben ihre letzten Meldungen stehen.
Nur Python-Standardbibliothek, keine Installation nötig.
"""
import datetime as dt
import email.utils
import gzip
import html
import json
import os
import pathlib
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

UTC, BERLIN = dt.timezone.utc, ZoneInfo("Europe/Berlin")
KENNUNG = "JPeaK-Markets/1.0 (privates Hobbyprojekt; +https://github.com/JPK242527/Trading-Dashboard)"
TAGE, HOECHSTENS = 30, 160

# Kürzel, Name auf der Seite, Adresse, Sprache, Themenbereich
QUELLEN = [
    ("destatis", "Statistisches Bundesamt",
     "https://www.destatis.de/SiteGlobals/Functions/RSSFeed/DE/RSSNewsfeed/Aktuell.xml", "de", "daten"),
    ("bbk", "Bundesbank", "https://www.bundesbank.de/service/rss/de/633286/feed.rss", "de", "zins"),
    ("ezbde", "EZB", "https://www.bundesbank.de/service/rss/de/633278/feed.rss", "de", "zins"),
    ("ezb", "EZB", "https://www.ecb.europa.eu/rss/press.html", "en", "zins"),
    ("fed", "US-Notenbank Fed", "https://www.federalreserve.gov/feeds/press_all.xml", "en", "zins"),
]
ERLAUBT = re.compile(r"^https://([a-z0-9-]+\.)*(ecb\.europa\.eu|bundesbank\.de|destatis\.de|federalreserve\.gov)/")

# Vom Statistischen Bundesamt nur, was mit Wirtschaft und Geld zu tun hat
WIRTSCHAFT = re.compile(
    r"preis|inflation|bruttoinland|\bBIP\b|wirtschaft|konjunktur|produktion|auftrag|umsatz|umsätz|einzelhandel|"
    r"großhandel|export|import|außenhandel|industrie|gewerbe|insolvenz|erwerbst|arbeitsmarkt|arbeitskosten|lohn|"
    r"löhne|verdienst|baugenehm|bauhaupt|schulden|defizit|überschuss|steuer|zins|konsum|investition|energie", re.I)
WICHTIG = re.compile(
    r"inflationsrate|verbraucherpreis|bruttoinlandsprodukt|\bBIP\b|geldpolitische beschlüsse|zinsentscheid|leitzins", re.I)

# Feststehende englische Titel, die regelmäßig vorkommen: (Muster, deutsche Bezeichnung, wichtig)
DEUTSCH = [
    (r"^monetary policy decisions$", "Zinsentscheid der EZB", 1),
    (r"monetary policy statement", "Pressekonferenz der EZB zum Zinsentscheid", 1),
    (r"^(account of the monetary policy meeting|meeting of \d)", "Protokoll der letzten EZB-Zinssitzung", 0),
    (r"^decisions taken by the governing council", "Weitere Beschlüsse des EZB-Rats", 0),
    (r"^consolidated financial statement of the eurosystem", "Wochenausweis des Eurosystems", 0),
    (r"^monetary developments in the euro area", "Geldmenge und Kredite im Euroraum", 0),
    (r"^euro area bank interest rate statistics", "Bankzinsen im Euroraum", 0),
    (r"^euro area bank lending survey|bank lending survey", "EZB-Umfrage zur Kreditvergabe der Banken", 0),
    (r"consumer expectations survey", "EZB-Umfrage: Was Verbraucher erwarten", 0),
    (r"survey of professional forecasters", "EZB-Umfrage: Prognosen von Fachleuten", 0),
    (r"wage tracker", "EZB-Lohnbarometer für den Euroraum", 0),
    (r"macroeconomic projections", "Wirtschaftsprognosen der EZB", 0),
    (r"issues fomc statement|^fomc statement", "Zinsentscheid der US-Notenbank Fed", 1),
    (r"^minutes of the (federal open market committee|fomc)|releases? minutes.*federal open market|fomc minutes",
     "Protokoll der letzten Fed-Zinssitzung", 0),
    (r"economic projections.*(fomc|federal open market)|(fomc|federal open market).*economic projections",
     "Wirtschaftsprognosen der Fed", 0),
    (r"discount rate meeting", "Protokoll der Fed zum Diskontsatz", 0),
    (r"beige book", "Konjunkturbericht der Fed (Beige Book)", 0),
    (r"stress test", "Banken-Stresstest der Fed", 0),
]
# Gibt es dieselbe EZB-Meldung am selben Tag auch auf Deutsch, entfällt die englische
DOPPELT = {
    "Zinsentscheid der EZB": r"geldpolitische beschlüsse",
    "Pressekonferenz der EZB zum Zinsentscheid": r"erklärung zur geldpolitik|geldpolitische erklärung|pressekonferenz",
    "Protokoll der letzten EZB-Zinssitzung": r"zusammenfassung der geldpolitischen sitzung|geldpolitische sitzung",
    "Weitere Beschlüsse des EZB-Rats": r"beschlüsse des (ezb|rats)",
    "Wochenausweis des Eurosystems": r"ausweis des eurosystems",
}
REDE = re.compile(r"interview|speech|remarks|^rede |vortrag|blog", re.I)
NAME = re.compile(r"^[A-Z][^:]{4,60}: ")  # Reden der EZB heißen "Vorname Nachname: Thema"
ENGLISCH = re.compile(r"\b(the|of|and|for|as|to|in)\b.*\b(the|of|and|for|as|to|on)\b", re.I)
LANGWEILIG = re.compile(r"^tägliche rendite|^renditen? |tenderergebnis|^kurswerte", re.I)  # kommt jeden Tag
# Auktionen von Bundeswertpapieren werden jeweils mehrfach gemeldet. Gezeigt wird nur die Ankündigung einer neuen Anleihe.
AUKTION = re.compile(r"/bundeswertpapiere/|/federal-securities/")
NEUE_ANLEIHE = re.compile(r"^ankündigung\b.*\bneue\b.*\banleihe", re.I)
STATISTIK = re.compile(r"zahlungsbilanz|geldmenge|statistik|monatsbericht|auftragseing|prognose", re.I)


def holen(url):
    letzter = None
    for versuch in range(3):
        try:
            anfrage = urllib.request.Request(url, headers={
                "User-Agent": KENNUNG, "Accept": "application/rss+xml, application/xml, text/xml, */*",
                "Accept-Encoding": "gzip"})
            with urllib.request.urlopen(anfrage, timeout=25) as r:
                roh = r.read(4_000_000)
            return gzip.decompress(roh) if roh[:2] == b"\x1f\x8b" else roh
        except Exception as e:
            letzter = e
            time.sleep(3 * (versuch + 1))
    raise letzter


def ohne_raum(tag):
    return tag.rsplit("}", 1)[-1].lower()


def zeit(text):
    """RSS- oder ISO-Datum nach UTC"""
    text = (text or "").strip()
    if not text:
        return None
    try:
        d = email.utils.parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        try:
            d = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return (d if d.tzinfo else d.replace(tzinfo=BERLIN)).astimezone(UTC)


def sauber(text):
    text = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(text or "")))
    return re.sub(r"\s+", " ", text).strip()


def lesen(roh):
    """RSS 1.0, RSS 2.0 oder Atom: [(Titel, Link, Zeit, Rubriken)]"""
    out = []
    for el in ET.fromstring(roh.lstrip(b"\xef\xbb\xbf \r\n\t")).iter():
        if ohne_raum(el.tag) not in ("item", "entry"):
            continue
        titel = link = wann = ""
        rubriken = []
        for k in el:
            n, t = ohne_raum(k.tag), (k.text or "").strip()
            if n == "title":
                titel = sauber("".join(k.itertext()))
            elif n == "link" and not link:
                link = t or (k.get("href", "") if k.get("rel", "alternate") == "alternate" else "")
            elif n in ("pubdate", "date", "published", "issued") or (n == "updated" and not wann):
                wann = t or wann
            elif n == "category":
                rubriken.append(t or k.get("term", ""))
        link = re.sub(r"(?<!:)//+", "/", link.strip()).replace("http://", "https://", 1)
        out.append((titel, link, zeit(wann), rubriken))
    return out


def ueberfluessig(titel, link):
    """Meldungen der Bundesbank, die doppelt oder reine Routine sind"""
    if "bundesbank.de/" not in link:
        return False
    if "bundesbank.de/en/" in link or LANGWEILIG.search(titel) or ENGLISCH.search(titel):
        return True  # im deutschen Angebot stehen einzelne Meldungen zusätzlich auf Englisch
    return bool(AUKTION.search(link)) and not NEUE_ANLEIHE.search(titel)


def titel_sauber(titel):
    return titel.split(" | ")[0].strip(" |")


def kennung(link):
    """Woran man dieselbe Meldung wiedererkennt, auch wenn Titel und Adresse nachträglich korrigiert wurden"""
    m = re.search(r"bundesbank\.de/.*-(\d{5,})$", link)
    if m:
        return "bbk" + m[1]
    m = re.search(r"(ecb\.[a-z]+\d{6}[_\d]*)~[0-9a-f]+", link)
    return m[1] if m else link


def ohne_doppelte(alle, aktuell):
    """Jede Meldung nur einmal: gleiche Kennung oder am selben Tag derselbe Titel. Es bleibt die, die gerade im Angebot steht."""
    behalten, schon = {}, set()
    for link, m in sorted(alle.items(), key=lambda x: x[0] not in aktuell):
        titel = re.sub(r"[^a-zäöüß0-9]", "", m["t"].lower())
        merkmale = {kennung(link), (m["q"], m["d"][:10], titel)}
        if not merkmale & schon:
            behalten[link] = m
            schon |= merkmale
    return behalten


def meldungen(kurz, name, sprache, bereich, roh, jetzt):
    out, gesehen = [], set()
    for titel, link, wann, rubriken in lesen(roh):
        gesehen.add(link)
        titel = titel_sauber(titel)
        if not titel or not wann or not ERLAUBT.match(link) or len(titel) > 400:
            continue
        # Vorab eingestellte Meldungen (Sperrfrist) erst zeigen, wenn es so weit ist
        if wann > jetzt + dt.timedelta(minutes=5) or wann < jetzt - dt.timedelta(days=TAGE):
            continue
        rubrik = " ".join(rubriken).lower()
        if kurz == "destatis" and not WIRTSCHAFT.search(titel):
            continue
        if ueberfluessig(titel, link):
            continue
        if kurz == "fed" and re.search(r"enforcement|orders on banking", rubrik):
            continue  # Einzelfälle gegen Bankmitarbeiter und Genehmigungen
        m = {"q": name, "t": titel, "l": link, "d": wann.strftime("%Y-%m-%dT%H:%MZ"), "k": bereich, "s": sprache}
        if sprache == "en":
            for muster, deutsch, top in DEUTSCH:
                if re.search(muster, titel, re.I):
                    m["de"] = deutsch
                    if top:
                        m["top"] = 1
                    break
        elif WICHTIG.search(titel):
            m["top"] = 1
        if "de" not in m:
            if kurz == "fed" and "banking and consumer" in rubrik:
                m["k"] = "bank"
            elif kurz != "destatis" and (REDE.search(titel) or kurz == "ezb" and NAME.match(titel)
                                         and not titel.startswith("ECB")):
                m["k"] = "rede"
            elif kurz == "bbk" and STATISTIK.search(titel):
                m["k"] = "daten"
            anleihe = kurz == "bbk" and NEUE_ANLEIHE.search(titel) and re.search(r"neue (\d+-jährige) (grüne )?anleihe", titel, re.I)
            if anleihe:
                m["de"] = f"Der Bund kündigt eine neue {anleihe[1]} {(anleihe[2] or '').lower()}Anleihe an"
        out.append(m)
    return out, gesehen


def sammeln(alt, jetzt, abruf=holen):
    stand = jetzt.strftime("%Y-%m-%dT%H:%MZ")
    quellen, alle = [], {}
    grenze = (jetzt - dt.timedelta(days=TAGE)).strftime("%Y-%m-%dT%H:%MZ")
    vorher = {q["id"]: q for q in alt.get("quellen", []) if isinstance(q, dict) and q.get("id")}
    for m in alt.get("m", []):
        if m.get("d", "") >= grenze and ERLAUBT.match(m.get("l", "")) and m.get("t"):
            m["t"] = titel_sauber(m["t"])
            if not ueberfluessig(m["t"], m["l"]):
                alle[m["l"]] = m
    erfolg, aktuell = 0, set()
    for kurz, name, url, sprache, bereich in QUELLEN:
        q = {"id": kurz, "n": name, "ok": vorher.get(kurz, {}).get("ok", "")}
        try:
            neu, gesehen = meldungen(kurz, name, sprache, bereich, abruf(url), jetzt)
            for link in gesehen:  # aussortierte Meldungen auch aus dem alten Stand entfernen
                alle.pop(link, None)
            for m in neu:
                alle[m["l"]] = m
                aktuell.add(m["l"])
            q.update({"ok": stand, "z": len(neu)})
            erfolg += 1
            print(f"OK     {name} ({kurz}): {len(neu)} Meldungen")
        except Exception as e:
            q["fehler"] = str(e)[:120]
            print(f"FEHLER {name} ({kurz}): {e}")
        quellen.append(q)
    alle = ohne_doppelte(alle, aktuell)
    # Die Bundesbank veröffentlicht EZB-Mitteilungen zur selben Minute auf Deutsch. Dann reicht die deutsche.
    je_minute = {}
    for m in alle.values():
        if m["q"] in ("EZB", "Bundesbank"):
            je_minute.setdefault(m["d"], {}).setdefault(m["s"], []).append(m)
    for g in je_minute.values():
        en = [m for m in g.get("en", []) if m["k"] != "rede"]
        de = g.get("de", [])
        if en and len(de) >= len(en):
            for m in en:
                del alle[m["l"]]
            if any(m.get("top") for m in en) and len(en) == len(de) == 1:
                de[0]["top"] = 1
    deutsch = [(m["d"][:10], m["t"]) for m in alle.values() if m["q"] == "EZB" and m["s"] == "de"]
    for link, m in list(alle.items()):
        muster = DOPPELT.get(m.get("de", "")) if m["s"] == "en" else None
        if muster and any(d == m["d"][:10] and re.search(muster, t, re.I) for d, t in deutsch):
            del alle[link]
    liste = sorted(alle.values(), key=lambda m: m["d"], reverse=True)[:HOECHSTENS]
    return {"stand": stand if erfolg else alt.get("stand", ""), "quellen": quellen, "m": liste}


def main():
    alt_pfad, neu_pfad = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    try:
        alt = json.loads(alt_pfad.read_text(encoding="utf-8"))
        assert isinstance(alt.get("m"), list)
    except Exception:
        alt = {}
    jetzt = dt.datetime.now(UTC)
    letzte = zeit(alt.get("stand"))
    if os.environ.get("GITHUB_EVENT_NAME") == "schedule" and letzte and jetzt - letzte < dt.timedelta(minutes=24):
        print("Vor Kurzem geprüft, diesmal nur Kurse")
        neu = alt
    else:
        neu = sammeln(alt, jetzt)
    neu_pfad.parent.mkdir(parents=True, exist_ok=True)
    neu_pfad.write_text(json.dumps(neu, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"{len(neu['m'])} Meldungen gespeichert")


if __name__ == "__main__":
    main()
