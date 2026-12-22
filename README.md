# Trading-Research-Dashboard

Website mit vier Bereichen: Backtest (12 Strategien), Vergleich von Märkten,
aktuelle Signale und die 20 besten/schlechtesten Aktien.
Ein Roboter (GitHub Actions) holt montags bis freitags neue Kurse.

## Dateien im Repository

- `index.html`, `manifest.webmanifest`, `icon-192.png`, `icon-512.png`,
  `apple-touch-icon.png`: die Seite und ihr App-Symbol
- `fetch_data.py`: holt die Kurse (Märkte und Aktien)
- `.github/workflows/update.yml`: startet das Skript automatisch
- `data/`: wird vom Roboter befüllt, nicht von Hand ändern

## Neue Version einspielen

1. Repository öffnen, Reiter **Code**, **Add file → Upload files**.
2. Neue Dateien hineinziehen (gleiche Namen überschreiben die alten).
3. **Commit changes**.
4. Reiter **Actions → Daten aktualisieren → Run workflow**, damit sofort neue Daten geholt werden.
5. Nach 1 bis 2 Minuten Seite mit Strg+F5 neu laden.

## Neue Märkte oder Aktien

- Märkte: in `fetch_data.py` bei `MARKETS` eine Zeile ergänzen,
  z. B. `("Indizes", "dax40", "Neuer Index", "^SYMBOL")`.
  Die Symbole findest du auf finance.yahoo.com.
- Aktien: Der S&P 500 wird automatisch geladen. Für weitere Aktien
  Symbole in die Liste `DAX40` eintragen.

## Wenn etwas hakt

- Seite zeigt „Demo-Daten“: Automatik noch nicht gelaufen oder Seite noch nicht aktiv.
- Roter Haken im Reiter Actions: Eintrag anklicken, Fehlermeldung ansehen.
- „Permission denied“: Settings → Actions → General → Workflow permissions →
  Read and write permissions.
- Einzelne Märkte fehlen: Yahoo liefert manchmal nichts. Beim nächsten Lauf klappt es meist wieder.

Hinweis: Recherche-Werkzeug, keine Anlageberatung. Vergangene Ergebnisse
sagen nichts über die Zukunft.
