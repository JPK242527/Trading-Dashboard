# JPeaK Markets

Private Webseite zum Nachschlagen und Durchrechnen: Märkte, Aktien, Dividenden, Rechner, Strategien und Lexikon. Keine Anlageberatung.

## Dateien
- `index.html`: die komplette Seite
- `fetch_data.py`: holt die Daten und legt sie im Ordner `data/` ab
- `.github/workflows/update.yml`: startet das Skript montags bis freitags dreimal am Tag (vormittags Asien, abends Europa, nachts USA und alles Übrige), außerdem nach jeder Änderung am Skript
- `news.py`: sammelt Überschriften amtlicher Meldungen für die Lasche „News“
- `kurse_live.py`: holt während des Handels aktuelle Kurse und Eröffnungskurse für alle Märkte und die Hauptwerte
- `.github/workflows/news.yml`: startet `kurse_live.py` und `news.py` werktags mehrmals in der Stunde und speichert `live.json` und `news.json` im Zweig `news`. GitHub lässt oft einzelne Starts aus oder verschiebt sie.
- `manifest.webmanifest`, `icon-*.png`, `apple-touch-icon.png`, `preview.png`: Name, Symbol und Vorschaubild

## Von Hand aktualisieren
Actions → Daten aktualisieren → Run workflow (Kurse) oder Actions → News und aktuelle Kurse → Run workflow (Meldungen und Kurse von heute)

## Typische Änderungen in `fetch_data.py`
- Neuer Markt: Zeile in `MARKETS` ergänzen
- Änderung in DAX, MDAX, Euro Stoxx 50 oder SMI: Zeile in `FIRMEN` anpassen (S&P 500, Nasdaq 100 und Dow Jones kommen automatisch von Wikipedia)
- Neuer ETF: Zeile in `ETFS` ergänzen

## Termine
Termine und handelsfreie Tage für 2027 stehen in `index.html` bei `const TERMINE` und `const FREI`. Ende 2027 müssen die neuen Kalender eingetragen werden.

## Auswahl
- Hauptwerte: alle Aktien aus DAX, MDAX, Euro Stoxx 50, SMI, S&P 500, Nasdaq 100, Dow Jones und einige bekannte ETFs
- Weitere Werte: mehrere Tausend Aktien weltweit und alle ETFs an Xetra. Die Liste erneuert sich wöchentlich von selbst.
- Reicht die Zeit eines Laufs nicht, kommen die ältesten Werte beim nächsten Lauf zuerst dran.
- `data/protokoll.txt` zeigt, was beim letzten Lauf geklappt hat und was nicht

## Quellen
Yahoo Finance (Kurse, Dividenden, Börsenwert), US-Stock-Symbols (Aktienzahl von US-Unternehmen), EZB, Bundesbank, Fed und Destatis (amtliche Meldungen), FRED, EZB und Coinbase (Ersatz und Wechselkurse), Wikipedia (Indexlisten), FinanceDatabase von Jeroen Bouma (Auswahl, MIT-Lizenz), Deutsche Börse (ISIN und WKN), SEC (Aktienzahl)
