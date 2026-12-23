# JPeaK Markets

Private Webseite zum Nachschlagen und Durchrechnen: Märkte, Aktien, Dividenden, Rechner, Strategien und Lexikon. Keine Anlageberatung.

## Dateien
- `index.html`: die komplette Seite
- `fetch_data.py`: holt die Daten und legt sie im Ordner `data/` ab
- `.github/workflows/update.yml`: startet das Skript montags bis freitags automatisch, außerdem nach jeder Änderung am Skript
- `manifest.webmanifest`, `icon-*.png`, `apple-touch-icon.png`, `preview.png`: Name, Symbol und Vorschaubild

## Von Hand aktualisieren
Actions → Daten aktualisieren → Run workflow

## Typische Änderungen in `fetch_data.py`
- Neuer Markt: Zeile in `MARKETS` ergänzen
- Änderung in DAX, MDAX, Euro Stoxx 50 oder SMI: Zeile in `FIRMEN` anpassen (S&P 500, Nasdaq 100 und Dow Jones kommen automatisch von Wikipedia)
- Neuer ETF: Zeile in `ETFS` ergänzen

## Auswahl
- Hauptwerte: alle Aktien aus DAX, MDAX, Euro Stoxx 50, SMI, S&P 500, Nasdaq 100, Dow Jones und einige bekannte ETFs
- Weitere Werte: mehrere Tausend Aktien weltweit und alle ETFs an Xetra. Die Liste erneuert sich wöchentlich von selbst.
- Reicht die Zeit eines Laufs nicht, kommen die ältesten Werte beim nächsten Lauf zuerst dran.
- `data/protokoll.txt` zeigt, was beim letzten Lauf geklappt hat und was nicht

## Quellen
Yahoo Finance (Kurse, Dividenden, Börsenwert), US-Stock-Symbols (Aktienzahl von US-Unternehmen), FRED, EZB und Coinbase (Ersatz und Wechselkurse), Wikipedia (Indexlisten), FinanceDatabase von Jeroen Bouma (Auswahl, MIT-Lizenz), Deutsche Börse (ISIN und WKN), SEC (Aktienzahl)
