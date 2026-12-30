# JPeaK Markets

Private Webseite zum Nachschlagen und Durchrechnen: Märkte, Aktien, Dividenden, Rechner, Strategien und Lexikon. Keine Anlageberatung.

## Dateien
- `index.html`: die komplette Seite
- `fetch_data.py`: holt die Daten und legt sie im Ordner `data/` ab
- `.github/workflows/update.yml`: startet das Skript montags bis freitags dreimal am Tag (vormittags Asien, abends Europa, nachts USA und alles Übrige), außerdem nach jeder Änderung am Skript
- `zinsen.py`: holt Leitzins, Bankzinsen, Inflation und Bundesanleihe für „Zinsen und Inflation“ und die Zinsrechner (`data/zinsen.json`). Läuft vor `fetch_data.py` mit und darf ausfallen, ohne die Kurse zu stören. `data/zinsen_protokoll.txt` zeigt, was geklappt hat.
- `news.py`: sammelt Überschriften amtlicher Meldungen für „News und Börsentag“
- `kurse_live.py`: holt während des Handels aktuelle Kurse und Eröffnungskurse für alle Märkte und die Hauptwerte
- `.github/workflows/news.yml`: startet `kurse_live.py` und `news.py` werktags mehrmals in der Stunde und speichert `live.json` und `news.json` im Zweig `news`. GitHub lässt oft einzelne Starts aus oder verschiebt sie.
- `manifest.webmanifest`, `icon-*.png`, `apple-touch-icon.png`, `preview.png`: Name, Symbol und Vorschaubild

## Von Hand aktualisieren
Actions → Daten aktualisieren → Run workflow (Kurse) oder Actions → News und aktuelle Kurse → Run workflow (Meldungen und Kurse von heute)

## Typische Änderungen in `fetch_data.py`
- Neuer Markt: Zeile in `MARKETS` ergänzen
- Änderung in DAX, MDAX, Euro Stoxx 50 oder SMI: Zeile in `FIRMEN` anpassen (S&P 500, Nasdaq 100 und Dow Jones kommen automatisch von Wikipedia)
- Neuer ETF: Zeile in `ETFS` ergänzen

## Steuern, Kaufnebenkosten und Einlagensicherung
Die Grunderwerbsteuer je Bundesland steht in `index.html` bei `const GREST`. Die Förderregeln für das Altersvorsorgedepot (Zulagen, Höchstbeträge, Altersgrenzen) stehen bei `const AVD`, Texte dazu im Lexikon. Die Lektionen des Finanz-ABC stehen bei `const KURS`. Welche Seiten in den Ansichten Einsteiger, Fortgeschritten und Alles im Menü stehen, regelt `const STUFE` (Suche und Links öffnen immer alles). Bei Änderungen prüfen: Sperr-Notruf 116 116, Fristen für Lastschriften, Schufa-Score und Freibetrag. Sparerpauschbetrag (1.000 €), Abgeltungsteuer (26,375 %) und Einlagensicherung (100.000 €) stehen fest in `index.html` (Stand Dezember 2026) und müssen bei einer Gesetzesänderung angepasst werden.

## Aufbau der Seite
Unten stehen fünf Laschen: Start, Börse, Depot, Rechner und Wissen. Welche Seite wo steht, regelt in `index.html` die Liste `BAU`. Eine neue Seite muss dort in genau einer Gruppe eingetragen sein, dann erscheint sie in der Übersicht, in der Suche und beim Zurück-Link. Alte geteilte Links funktionieren weiter.

## Mein Depot
Die Lasche „Depot“ speichert Titel, Stückzahlen und Einstandskurse nur im Browser des Besuchers (Speicherfach `jpeak-depot`), nichts davon liegt auf GitHub. Der Code steht in `index.html` im Abschnitt „Mein Depot“.

## Termine
Termine und handelsfreie Tage für 2027 stehen in `index.html` bei `const TERMINE` und `const FREI`. Ende 2027 müssen die neuen Kalender eingetragen werden.

## Auswahl
- Hauptwerte: alle Aktien aus DAX, MDAX, Euro Stoxx 50, SMI, S&P 500, Nasdaq 100, Dow Jones und einige bekannte ETFs
- Weitere Werte: mehrere Tausend Aktien weltweit und alle ETFs an Xetra. Die Liste erneuert sich wöchentlich von selbst.
- Reicht die Zeit eines Laufs nicht, kommen die ältesten Werte beim nächsten Lauf zuerst dran.
- `data/protokoll.txt` zeigt, was beim letzten Lauf geklappt hat und was nicht

## Quellen
Yahoo Finance (Kurse, Dividenden, Börsenwert), US-Stock-Symbols (Aktienzahl von US-Unternehmen), EZB, Bundesbank, Fed und Destatis (amtliche Meldungen), EZB und Bundesbank (Zinsen, Bundesanleihe und Verbraucherpreise von Destatis), FRED, EZB und Coinbase (Ersatz und Wechselkurse), Wikipedia (Indexlisten), FinanceDatabase von Jeroen Bouma (Auswahl, MIT-Lizenz), Deutsche Börse (ISIN und WKN), SEC (Aktienzahl)
