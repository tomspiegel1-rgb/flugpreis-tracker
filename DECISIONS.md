# Entscheidungen

Alles, was ich ohne Rückfrage entschieden habe, mit Begründung. Stand: 20.12.2026.

## 0a. Änderung 28.12.2026: jeden Tag alle Reisen von 2 bis 3 Wochen (ersetzt den Gratis-Teil von Abschnitt 0)
**Wunsch:** alle sinnvollen Kombinationen von 2 bis 3 Wochen, jeden Tag, mit allen Preisen in der Mail. Die alte Mail zeigte nur die 10 günstigsten, und die hatten oft denselben Preis.

- **Umfang:** Hinflug 1.–15.9., Rückflug 16.–30.9., Dauer 14 bis 21 Tage = 98 Reisen.
- **Abfrage:** SerpApi-Kalender mit fester Reisedauer (`round_trip_days`): 1 Abfrage = 1 Dauer × alle Hinflugtage, also 8 Abfragen am Tag. 8 × 31 = 248 von 250 gratis.
- **Ziel „ganz Vietnam“** (Google-Kennung `/m/01crd5`, am 28.12. getestet). Hanoi und Ho-Chi-Minh-Stadt einzeln bräuchten 16 Abfragen am Tag, dann wäre jede Reise nur alle 2 Tage dran. Mehrere Flughäfen mit Komma nimmt der Kalender nicht an.
- **Keine Detailsuche mehr** (Airline, Fluege.de-Vergleich), das Kontingent ist voll verplant. Dafür führt jeder Preis zu Google Flüge mit allen Vietnam-Flughäfen, festem Datum und Stopp-Filter.
- **Kontingent:** Vor jedem Lauf wird der echte Kontostand gelesen (kostenlos). Wird es knapp, verteilt der Planer den Rest bis zum Erneuerungstag. Dann ist ein Teil der Preise einen Tag alt und mit * markiert.
- **Zeitplan:** GitHub startete die Läufe Ende Dezember 6 bis 9 Stunden zu spät. Deshalb gibt es stündliche Startversuche ab dem Vorabend, der erste nach 7 Uhr fragt ab. Nach Fehlern höchstens 2 Versuche am Tag.

## 0. Änderung 24.12.2026: Preisraster statt Stichproben (gilt vor allem, was unten steht)
**Auftrag präzisiert:** jede Kombination aus Hinflug 1.–15.9. und Rückflug 16.–30.9., jeden Tag. Das sind 15 × 15 = **225 je Ziel**. Der frühere Plan (Spur A/B, Abschnitte 4, 6) bleibt im Code, ist aber abgeschaltet (`[grid] enabled = true`). Damit entfallen Spur B (35–42 Tage) und Gabelflüge.

**Lösung:** Rasterabfragen, die viele Datumspaare auf einmal liefern.

| Quelle | Abfragen für 225 Paare | Kosten | Ergebnis |
|---|---:|---|---|
| **Toolzer Hub** (7 × 7 Tage je Abfrage) | 9 | 1,50 $/1.000 | 3 Ziele täglich komplett + 4 Detailsuchen = 39/Tag ≈ **1,60 €/Monat** |
| **SerpApi Kalender** (1 Hinflugtag je Abfrage) | 15 | 250/Monat gratis | 2 Ziele, komplett etwa alle 5 Tage, **0 €** |
| SearchApi.io (200 Paare je Abfrage) | 2 | ab 40 $/Monat | zu teuer |
| Serpent (1 Paar je Abfrage) | 225 | 0,60 $/1.000 | 3 Ziele ≈ 11 €/Monat, über Budget |

- **Skyscanner:** Die offizielle API gibt es nur für große Partner (> 100.000 Besucher/Monat). Im Dashboard führt jedes Feld per Link zur passenden Skyscanner-Suche.
- **Fluege.de:** offizielle Schnittstelle für KI-Agenten (`/mcp`), kostenlos und ohne Key. Im Test am 24.12. lieferte sie höchstens ein Angebot pro Suche, für Hanoi keins, und oft „No offers found“, auch bei Strecken, die kurz vorher ein Ergebnis hatten. Deshalb nur Vergleich für wenige Treffer am Tag, nicht Hauptquelle.
- **Rasterpreise** sind auf höchstens 1 Stopp gefiltert, enthalten aber keine Angaben zu Airline, Reisezeit oder getrennten Tickets. Das klärt erst die Detailsuche.
- **Noch offen:** Toolzer Hub und der SerpApi-Kalender sind nur nach Doku gebaut und mit Beispielantworten getestet, noch nicht mit echtem Key. Toolzer meldet in der Doku selbst: Abfragen dauern bis zu 80 Sekunden, manche schlagen fehl (kostenlos).
- **Gewählt am 24.12.2026: Gratis (SerpApi).** Der erste Lauf prüft einmal das ganze Raster (31 Abfragen), danach 7 pro Tag. Gezählt wird über die letzten 31 Tage statt pro Kalendermonat, weil der Abrechnungsmonat bei SerpApi nicht am 1. beginnen muss.
- Verlauf: `data/grid/JJJJ-MM-TT.json` speichert jeden geprüften Preis jedes Tages.

## 1. Eigener Ordner und eigenes Repo
Der Tracker liegt in einem eigenen Ordner mit eigenem Git-Repo. Nur dieser Ordner wird zu GitHub hochgeladen.

## 2. Datenquelle: Serpent API (Hauptquelle)

Recherche am 20.12.2026:

| | SerpApi | Serpent API |
|---|---|---|
| Modell | Abo | Pay-as-you-go (Guthaben aufladen) |
| Gratis | 250 Suchen/Monat | 10 Abfragen einmalig |
| Günstigster Bezahl-Plan | 25 $/Monat für 1.000 Suchen | 0,60 $ pro 1.000 Abfragen (ab 10 $ Einzahlung) |
| Unser Plan (~5.800/Monat) | 75 $/Monat (Developer) | ca. 3,50 $ ≈ 3,15 €/Monat |
| Buchungsanbieter | ja (`booking_token`) | ja (`booking_token` → Anbieter, Preis, Link, getrennte Tickets) |

**Entscheidung: Serpent API.** Nur damit passen tägliche Abfragen aller Kernkombinationen ins Budget von 5 €. Der Gratis-Plan von SerpApi reicht nur für ca. 8 Abfragen pro Tag. SerpApi ist trotzdem fertig eingebaut (`providers.primary = "serpapi"` in `config.toml`) – als Ausweichquelle.

Wichtige Details aus der Doku:
- Hin+Rück: Die erste Suche liefert die Hinflüge, jeweils mit dem **Gesamtpreis** für Hin und Rück. Rückflug-Details und Buchungsanbieter kosten je eine weitere Abfrage. Deshalb: 1 Abfrage pro Kombination, Details nur für die Top-Kandidaten.
- Fehlgeschlagene Abfragen kosten nichts, leere Ergebnisse schon.
- Gabelflüge laufen über `multi_city` (`FRA:HAN:Datum,SGN:FRA:Datum`).
- **Achtung:** Serpent schreibt auf der Preisseite, die Preise würden ab 1.1.2027 „wahrscheinlich um das 10-Fache steigen“. Siehe Budget, Abschnitt 6.

Amadeus (eingestellt) und Kiwi Tequila (nur auf Einladung) werden wie gewünscht nicht genutzt. Es gibt kein Browser-Scraping.

## 3. Zweite Quelle: Travelpayouts/Aviasales (optional, kostenlos)
Die Data API (`prices_for_dates`) gibt es noch. Sie ist kostenlos, liefert aber nur **gecachte** Preise aus Suchen anderer Nutzer der letzten Tage, keine Live-Angebote. Für September 2027 ist der Cache oft dünn.
**Entscheidung:** eingebaut als reiner **Gegencheck** (eigener Kasten im Dashboard, 6 Abfragen/Tag, 0 €). Die Werte fließen nicht in die Ranglisten, weil sie veraltet sein können. Ohne Token wird der Kasten einfach ausgeblendet. Der echte Mehrwert ist gering, deshalb ist er bei der Einrichtung optional.

## 4. Ziele
- Fest dabei: **HAN, SGN, DAD, CXR, PQC.**
- Zusätzlich: **LTH (Long Thanh)**, der neue Großflughafen für Ho-Chi-Minh-Stadt. Er geht laut Presse Ende 2026 in Betrieb, und Langstreckenflüge sollen zuerst dorthin wechseln. Für September 2027 kann das relevant sein.
- Nicht dabei: HPH (Hai Phong), HUI (Hue), DLI (Da Lat), VCA (Can Tho), VII (Vinh). Von Frankfurt aus erreicht man sie praktisch nur mit Inlandsanschluss, und sie sind nie günstiger als HAN/SGN/DAD plus Inlandsflug. Bei Bedarf in `config.toml` ergänzen (Name unter `[destinations.names]`, Code in eine Plangruppe).
- **Gabelflüge:** HAN↔SGN (beide Richtungen) sowie alle vier Kombinationen mit DAD (HAN/DAD, DAD/HAN, DAD/SGN, SGN/DAD).

## 5. Preise pro Person
Abgefragt wird mit **1 Erwachsenem**, für 2 wird der Preis verdoppelt. Gründe: Preis-Insights funktionieren nur mit 1 Person, und Spur B ist ohnehin für 1 Person. Einschränkung: Gibt es zu einem Tarif nur noch 1 Platz, kann der echte Preis für 2 etwas höher sein. Das steht im Dashboard-Fuß.

## 6. Budget-Rechnung
Abflugtage: 1.–13.9.2027 = **13 Tage**. Alle Kombinationen ergeben **615 verschiedene Abfragen**. Täglich alles abzufragen wären ca. 18.700 Abfragen/Monat (≈ 10 €). Deshalb fragt der Planer in festen Abständen ab, gleichmäßig über die Tage verteilt (jede Kombination genau einmal pro Intervall):

| Gruppe | Kombinationen | alle | /Tag | /Monat |
|---|---:|---:|---:|---:|
| A Kern: 17 Tage, HAN/SGN/DAD (13 × 3) | 39 | 1 T | 39,0 | 1.186 |
| A Gabelflug HAN↔SGN, 17 Tage (13 × 2) | 26 | 2 T | 13,0 | 395 |
| A andere Aufenthaltslängen 14–16, 18–21 (13 × 3 × 7) | 273 | 7 T | 39,0 | 1.186 |
| A kleinere Flughäfen CXR/PQC/LTH, 17 Tage | 39 | 3 T | 13,0 | 395 |
| A Gabelflüge mit DAD (13 × 4) | 52 | 4 T | 13,0 | 395 |
| B Hin+Rück 35/38/42 Tage, HAN/SGN/DAD (13 × 3 × 3) | 117 | 3 T | 39,0 | 1.186 |
| B One-Way hin (13 × 3) | 39 | 3 T | 13,0 | 395 |
| B One-Way zurück (6.–25.10., jeder 2. Tag, × 3) | 30 | 3 T | 10,0 | 304 |
| Detailprüfung (2 Spuren × Top 3 × 2 Abfragen) | 12 | 1 T | 12,0 | 365 |
| **Summe** | **615** | | **≈ 191** | **≈ 5.800** |

**Kosten heute:** 5.800 × 0,60 $/1.000 ≈ **3,50 $ ≈ 3,15 €/Monat**. Die Grenze von 5 € liegt bei ca. 9.250 Abfragen/Monat.
Serpent verlangt mindestens **10 $ Einzahlung**, die reicht bei diesem Plan gut 2,5 Monate. Guthaben verfällt nicht.

**Falls Serpent die Preise verzehnfacht (6 $/1.000):** Der volle Plan würde ca. 31 €/Monat kosten. Die Sicherungen:
1. In `config.toml` steht `usd_per_1k_calls`. Wenn du ihn anpasst, rechnet der Planer selbst aus, wie viele Abfragen pro Tag ins Monatsbudget passen (bei 6 $ ca. 30/Tag). Er streicht zuerst die Gruppen mit der niedrigsten Priorität. Innerhalb einer Gruppe **rotiert** er, sodass trotzdem jede Kernkombination alle 2 Tage drankommt.
2. Der Verbrauch wird pro Monat mitgezählt (`data/state.json`). Ist das Monatsbudget aufgebraucht, fragt der Planer nichts mehr ab.
3. Guthaben ist Vorkasse ohne automatische Aufladung. Mehr als die Einzahlung kann nie abgebucht werden. Ist es leer, meldet die API HTTP 402, der Lauf bricht ab und das Dashboard warnt.
4. Alternative: auf SerpApi umstellen (250 Gratis-Suchen ≈ 8/Tag, nur die Kerngruppe).

Ansehen jederzeit mit `python -m flugtracker budget`.

## 7. Bewertung
- **Empfehlung:** pro Richtung max. 1 Stopp und max. 20 Std. Reisezeit, kein eigener Transfer bzw. keine getrennten Tickets, kein Flughafenwechsel beim Umsteigen. Alle Werte stehen in `[filters]`.
- **Absolut günstigst:** ohne Filter, dafür mit Warnhinweisen („Hinflug 2 Stopps“, „Rückflug 30 Std.“, „Eigener Transfer / getrennte Tickets“, „Flughafenwechsel (CDG→ORY)“, kurzer/langer Umstieg, Umstieg über Nacht).
- **Eigener Transfer:** Die Suchergebnisse haben dafür kein eigenes Feld. Er wird erkannt über (a) Hinweise wie „Self transfer“/„Separate tickets“ in den Ergebnissen, (b) einen Flughafenwechsel zwischen zwei Segmenten und (c) bei den geprüften Top-Kandidaten über die Buchungsoptionen (`tickets` nicht leer = getrennte Tickets). Unter den Anbietern wird bevorzugt einer **ohne** getrennte Tickets gewählt.
- **Detailprüfung:** Pro Spur werden die 3 günstigsten Empfehlungen täglich vollständig geprüft: Rückflug (günstigster, der die Filter erfüllt), Anbieter, Buchungslink. Fällt ein Kandidat dabei durch, rückt der nächste nach. Alle anderen Angebote tragen den Hinweis „Rückflug-Details nicht geprüft“.
- **Plausibilität:** Preise außerhalb von 200–6.000 € (One-Way ab 80 €) gelten als Parserfehler und werden verworfen. Die Tests prüfen den Parser gegen den Stand 20.12.2026 (FRA–HAN 630–710 €, LOT über WAW 671 €). `python -m flugtracker test-api` vergleicht eine echte Abfrage mit diesem Bereich.
- **Buchungslink:** Wenn geprüft, der Link des günstigsten Anbieters. Sonst ein Google-Flüge-Link für genau diese Strecke und diese Daten.

## 8. Spur B: zwei One-Way-Tickets
One-Way-Preise (hin FRA→Ziel, zurück Ziel→FRA) werden separat abgefragt und zu Kombinationen mit 35–42 Tagen zusammengesetzt, auch mit unterschiedlichen Zielen (z. B. hin HAN, zurück SGN). Sie erscheinen als „2 × One-Way“ neben den Hin+Rück-Tickets. Die günstigere Variante gewinnt automatisch. Zwei getrennte Tickets für zwei Richtungen gelten **nicht** als „eigener Transfer“ (es gibt keinen Anschluss, der platzen kann). Der Hinweis steht aber dabei.

## 9. Speicherung
JSON statt SQLite. Grund: Git kann bei einer Binärdatei keine sinnvollen Unterschiede speichern, jede Änderung würde die ganze Datei neu ablegen.
- `data/offers/JJJJ-MM-TT.json`: die 2 günstigsten plus die 2 günstigsten empfohlenen Angebote je Abfrage, 21 Tage aufbewahrt (ca. 0,6 MB/Tag)
- `data/prices.json`: Preisreihe jeder Kombination (für „größte Änderungen“)
- `data/daily.json`: Tagesbestwerte je Spur und Ziel (Diagramm, Vortag, Tiefstwert)
- `data/state.json`: letzter Lauf, Fehler, Abfragen pro Monat
Mock-Daten landen in `demo-data/` und kommen nie ins Repo.

Die Tabelle im Dashboard zeigt für jede Kombination den **letzten bekannten** Preis. Kombinationen, die nicht täglich abgefragt werden, sind mit „vor X T.“ markiert.

## 10. Automatisierung und Hosting
- **GitHub Actions** mit zwei Zeitplänen (05:05 und 06:05 UTC). Das Programm prüft selbst, ob es in Deutschland schon 7 Uhr ist und ob heute schon gelaufen wurde. So ist es im Sommer wie im Winter ca. 7:05 Uhr. GitHub verschiebt geplante Läufe manchmal um 5–30 Min.
- **GitHub Pages braucht im kostenlosen Plan ein öffentliches Repo.** Im Repo stehen nur Code und Preisdaten, keine Secrets. Die Secrets liegen als *Actions Secrets* bei GitHub und werden in Logs automatisch geschwärzt. Mit dem Repo öffentlich sind: dein Reisezeitraum, die Ziele und das Dashboard (Suchmaschinen sind per `noindex` ausgeschlossen). Persönliche Daten (Namen, E-Mail) stehen nirgends drin. Der Commit-Autor ist „flugpreis-bot“.
- Fehler: 3 Wiederholversuche pro Abfrage (bei 429 mit 60 s Pause). Bei 401/402/403 (Key falsch, Guthaben leer) wird sofort abgebrochen, bei 8 Fehlern in Folge ebenso. Die alten Daten bleiben erhalten, und das Dashboard zeigt eine rote Warnung. Ist der Lauf fehlgeschlagen, wird der GitHub-Job rot markiert, und GitHub schickt dir zusätzlich eine E-Mail.
- **Pausieren:** `paused = true` in `config.toml`. **Ende:** automatisch nach `end_date = 2027-09-13`.

## 11. Benachrichtigung
Telegram-Bot (kostenlos, ohne Abo). Die tägliche Nachricht enthält den besten empfohlenen Flug je Spur, die Veränderung zu gestern, den Tiefstwert und den Link zum Dashboard. Ein Alarm wird oben hervorgehoben, wenn ein empfohlener Flug unter 600 € p. P. fällt oder um mehr als 8 % sinkt (beides in `[alerts]`).
E-Mail per SMTP (z. B. Gmail-App-Passwort) springt nur ein, wenn Telegram nicht eingerichtet ist.

## 12. Technik
- Python 3.12+, **nur Standardbibliothek** (keine Pakete zu installieren, nichts kann veralten).
- Dashboard: statisches HTML/CSS/JS, Chart.js per CDN, Dark Mode, fürs Handy optimiert.
- Heatmap-Farben: blau (günstig) → grau → rot (teuer). Grün/Rot ist für Farbenblinde schlecht unterscheidbar, und die Zahl steht ohnehin immer im Feld.
