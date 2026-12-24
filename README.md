# ✈️ Flugpreis-Tracker Frankfurt → Vietnam (September 2027)

Fragt jeden Morgen um ca. 7 Uhr automatisch Flugpreise von Frankfurt nach Vietnam ab und zeigt den aktuellen Stand auf einem Dashboard, das du auch auf dem Handy öffnen kannst. Auf Wunsch kommt zusätzlich eine kurze Telegram-Nachricht.

- **Jede Kombination:** Hinflug 1.–15.9.2027 × Rückflug 16.–30.9.2027 = **225 Kombinationen je Ziel**
- **Ziele:** Hanoi (HAN), Ho-Chi-Minh-Stadt (SGN), Da Nang (DAD, nicht im Gratis-Modus)
- **Raster:** günstigster Preis je Datumspaar mit höchstens 1 Stopp pro Richtung
- **Detailsuche:** Für die günstigsten Kombinationen sucht die App täglich die echten Flüge (Airline, Zeiten, Umstieg, Anbieter) und vergleicht mit Fluege.de
- Preise immer **pro Person** und **für 2**

| Datenquelle (`[providers] primary`) | Kosten | Raster |
|---|---|---|
| `serpapi` (voreingestellt) | 0 € | HAN + SGN, komplett etwa alle 5 Tage |
| `toolzer` | ca. 1,60 €/Monat, 5 $ Einzahlung | HAN + SGN + DAD, komplett jeden Tag |

Begründungen und Rechnung stehen in [DECISIONS.md](DECISIONS.md).

## So funktioniert es
1. GitHub Actions startet jeden Morgen `python -m flugtracker run`.
2. Der Planer wählt die heutigen Abfragen aus, innerhalb des Budgets.
3. Die Preise werden geholt, bewertet und in `data/` gespeichert (als Commit im Repo).
4. Das Dashboard wird neu gebaut und auf GitHub Pages veröffentlicht.
5. Den Bericht bekommst du per E-Mail: Er landet als Kommentar im Issue „Täglicher Flugpreis-Bericht“, und GitHub mailt ihn dir. Ein Preisalarm kommt als eigene Mail. Telegram ist zusätzlich möglich. Abschalten: `[alerts] github_mail = false`.

Fällt die API aus, bleibt das Dashboard mit den letzten Daten online und zeigt eine rote Warnung.

## Einstellungen ändern
Alles steht in **[config.toml](config.toml)**, jede Zeile ist kommentiert. Die wichtigsten:

| Was | Wo |
|---|---|
| Pausieren | `[general] paused = true` |
| Automatisches Ende | `[general] end_date` |
| Hinflugtage | `[trip] departure_from / departure_to` |
| Rückflugtage | `[grid] return_from / return_to` |
| Ziele | `[grid] destinations` bzw. `destinations_free` |
| Datenquelle | `[providers] primary` |
| Filter „Empfehlung“ | `[filters]` (Stopps, Stunden, eigener Transfer) |
| Preisalarm | `[alerts] threshold_eur_pp = 600`, `drop_percent = 8` |
| Budget | `[budget] monthly_eur`, `usd_per_1k_toolzer` |

Ändern geht direkt auf github.com: Datei öffnen → Stift-Symbol → ändern → **Commit changes**. Ab dem nächsten Lauf gilt die neue Einstellung, und das Dashboard wird sofort neu gebaut.

### Pausieren und wieder starten
- **Pausieren:** in `config.toml` `paused = true` setzen und committen. Das Dashboard bleibt online und zeigt „Pausiert“.
- **Weiter:** wieder `paused = false`.
- **Komplett aus:** auf GitHub → *Actions* → *Täglicher Preis-Check* → **⋯** → *Disable workflow*.
- Nach dem 15.09.2027 hört die App von selbst auf.

### Sofort einen Lauf starten
GitHub → *Actions* → *Täglicher Preis-Check* → **Run workflow**.

## Lokal ausprobieren (ohne Keys)
Python 3.11 oder neuer genügt, es müssen keine Pakete installiert werden.

```bash
python3 -m flugtracker demo        # 30 Tage Beispielverlauf erzeugen + Dashboard bauen
python3 -m http.server 8790 --directory site   # dann http://localhost:8790 öffnen
```

Weitere Befehle:

```bash
python3 -m flugtracker budget       # Budget-Rechnung
python3 -m flugtracker plan         # was heute abgefragt würde
python3 -m flugtracker test-api     # 1 echte Test-Abfrage (braucht Key in .env)
python3 -m flugtracker test-notify  # Test-Nachricht an Telegram/E-Mail
python3 -m unittest discover -s tests -t tests   # Tests
```

Für lokale Tests mit echten Daten: `cp .env.example .env` und die Keys eintragen. **`.env` wird nie committet.**

## Aufbau
```
config.toml              alle Einstellungen
flugtracker/
  providers/             austauschbare Datenquellen (toolzer, serpapi, serpent, fluege, mock)
  grid.py                Preisraster Hinflug × Rückflug: Planung, Abfrage, Auswertung
  planner.py             Abfrageplan + Budget
  scoring.py             Filter, Warnhinweise, Ranglisten, One-Way-Kombis
  runner.py              täglicher Lauf mit Fehlerbehandlung
  analysis.py            Bestwerte, Änderungen, Alarme
  dashboard.py           baut site/
  notify.py              Telegram / E-Mail
web/                     Dashboard (HTML/CSS/JS)
data/                    gespeicherte Preise (wird von GitHub Actions gepflegt)
tests/                   Tests mit Beispielantworten
.github/workflows/       täglicher Zeitplan
```

**Weitere Datenquelle ergänzen:** In `flugtracker/providers/` eine Klasse mit `search`, `next_leg` und `booking` schreiben (Vorlage: `serpent.py`) und sie in `providers/__init__.py` eintragen.
