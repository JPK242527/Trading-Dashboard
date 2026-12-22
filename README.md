# Trading-Research-Dashboard

Die Seite `index.html` testet Strategien auf Tageskursen. Ein kleiner Roboter
(GitHub Actions) holt jeden Börsentag neue Kurse. Du musst nichts hochladen.

## Einrichtung (einmalig, ca. 10 Minuten)

1. Kostenlosen Account auf github.com anlegen.
2. Neues Repository erstellen: Name `trading-dashboard`, **Public**.
3. Dateien hineinkopieren: `index.html`, `fetch_data.py`, `README.md`.
   Über „Add file → Upload files“.
4. Die Automatik anlegen: „Add file → Create new file“, als Name exakt
   `.github/workflows/update.yml` eintippen und den Inhalt der
   Datei `update.yml` aus diesem Paket einfügen. Dann „Commit changes“.
5. Seite aktivieren: Settings → Pages → „Deploy from a branch“ →
   Branch `main`, Ordner `/ (root)` → Save.
6. Erste Daten holen: Reiter „Actions“ → „Daten aktualisieren“ →
   „Run workflow“. Nach etwa einer Minute liegt ein Ordner `data` im Repository.
7. Dein Dashboard: `https://DEIN-NAME.github.io/trading-dashboard/`

Ab dann läuft die Aktualisierung automatisch Montag bis Freitag nach
Börsenschluss. Oben auf der Seite steht „Live-Daten · Stand …“.

## Wenn etwas hakt

- Fehler „Permission denied“ beim Speichern: Settings → Actions → General →
  Workflow permissions → „Read and write permissions“.
- Seite zeigt „Demo-Daten“: Schritt 6 noch nicht gelaufen oder Pages noch nicht aktiv.
- Kurse fehlen: Die Quelle (Yahoo Finance) ist inoffiziell und kann sich ändern.
  Im Reiter „Actions“ siehst du dann eine Fehlermeldung.

## Eigene Märkte hinzufügen

In `fetch_data.py` unter `SERIES` eine Zeile ergänzen, z. B.
`("sx5e", "Euro Stoxx 50", "^STOXX50E")`.

Hinweis: Das ist ein Recherche-Werkzeug, keine Anlageberatung. Vergangene
Ergebnisse sagen nichts über die Zukunft.
