# Neue Fassung eines Dokuments einspielen

Für den Fall: Eine Richtlinie oder Vorschrift im Bestand hat eine neue Fassung. Die neue soll
rein, die alte raus. Die Befehle werden einzeln in ein Terminal kopiert, jeweils aus dem
Ordner `02_backend`.

Gilt für Dokumente in den Ordnern 01, 03, 04 und 08 bis 11. Für die vertraulichen Ordner 05, 06
und 07 und für die Musterrichtlinie gilt sie nicht: dann das Entwicklungsteam fragen. **Nie
Dateien aus 05–07 ins Repo bringen, auch nicht ihren Dateinamen.**

## 1. Datei tauschen

1. Die **alte** Datei aus `data/Daten des MLEUV/<Ordner>/` herausnehmen und außerhalb von `data/`
   aufheben.
2. Die **neue** Datei in **denselben** Ordner legen (PDF oder DOCX).
3. Den alten und den neuen Dateinamen notieren, genau mit Leerzeichen und Endung.

## 2. Alten Namen durch den neuen ersetzen

Das Werkzeug führt eine Liste aller Dokumente. Darin steht zu jedem Dokument sein Dateiname. Bei
einer neuen Fassung ändert sich nur der Dateiname, also wird nur er ersetzt:

```yaml
# vorher
  - datei: "RL Beispielförderung 2023.pdf"
    kurzname: "RL Beispielförderung"
# nachher
  - datei: "RL Beispielförderung 2025.pdf"
    kurzname: "RL Beispielförderung"
```

Den alten Dateinamen in diesen Dateien suchen und überall durch den neuen ersetzen:

| Datei | Was dort steht |
|---|---|
| `korpus_register.yaml` | `datei: "<alter Name>"` |
| `korpus_register_lokal.yaml` (falls vorhanden) | `datei: "<alter Name>"` |
| `korpus_status.yaml` | nur falls der alte Name dort steht |

Sonst nichts ändern. Kurzname, Art und die übrigen Angaben bleiben, denn es ist dasselbe
Dokument in neuer Fassung.

Steht der alte Name außerdem in der `.env` (`HOLDOUT_DATEIEN`) oder in Dateien unter `eval/`,
dem Entwicklungsteam Bescheid geben: Dort hängen Messungen daran.

Kommt der alte Name in keiner der Dateien vor: **aufhören und das Entwicklungsteam fragen.**
Ohne Registereintrag wird das Dokument nicht richtig eingeordnet.

## 3. Suchindex neu aufbauen

Diese Befehle der Reihe nach ausführen. Jeder muss ohne Fehlermeldung enden. `<INDEX>` durch
einen neuen Namen ersetzen, etwa `mleuv_gliederung_2027-01-15`.

```bash
cd 02_backend
uv sync
RECREATE=true NUR_REGISTRIERT=true CORPUS_PREFIXES=01,03,04,05,06,07,08,09,10,11 uv run python src/ingest.py
uv run python src/adressen_schreiben.py
uv run python src/neu_schneiden.py --ziel <INDEX>
COLLECTION=<INDEX> uv run python src/bausteine_schreiben.py
COLLECTION=<INDEX> uv run python src/korpusprofile.py --mit-modell
COLLECTION=<INDEX> uv run python src/verweise_schreiben.py
```

Danach in `02_backend/.env` `COLLECTION=<INDEX>` eintragen. Erst dann sucht das Werkzeug im neuen
Index.

- Es gibt zwei Indexe: den Rohindex `mleuv_durchstich` (eingelesen, nach Länge geschnitten) und
  den Index des Werkzeugs, der daraus nach Gliederungsnummern geschnitten wird. `ingest.py` und
  `adressen_schreiben.py` schreiben immer in den Rohindex, nie in den des Werkzeugs.
- Der neue Index entsteht immer unter einem neuen Namen. Der bisherige bleibt, bis `.env`
  umgestellt ist; zurück geht es über dieselbe Zeile.

- `RECREATE=true` löscht den Rohindex und baut ihn ganz neu. Nur so verschwinden die Stellen
  der alten Fassung.
- `CORPUS_PREFIXES` nennt die Ordner, die eingelesen werden, wie auf dem Cluster. Ohne diese
  Angabe gilt die lokale `.env`, und dort kann ein Ordner fehlen.
- `NUR_REGISTRIERT=true` liest nur Dokumente aus der Liste ein. Die Datei
  `korpus_register_lokal.yaml` muss dafür da sein, sonst fehlen die Ordner 05–07 im Index.
  Der erste Befehl meldet „Nur registrierte Dokumente: … von … Dateien“. Bei einer neuen
  Fassung bleibt die erste Zahl gleich (Stand Dezember 2026: 101).
- Der erste Befehl dauert lange, der letzte ebenfalls (viele Modellaufrufe).
- Meldungen wie „Fehlende Felder je Richtlinie“ oder „ohne Nummer: 1“ sind normal und kein
  Fehler.

## 4. Prüfen

Jede Prüfung muss das genannte Ergebnis zeigen. Sonst nicht weitermachen und das
Entwicklungsteam fragen. `<NEU>` ist der neue Dateiname aus Schritt 1.

| Befehl | Muss zeigen |
|---|---|
| `uv run python src/adressen_schreiben.py --probe` | **keine** Zeile „NICHT im Register“ |
| `COLLECTION=<INDEX> uv run python src/bausteine_schreiben.py --probe` | Baustein 1 bis 8, jeweils mit einer Zahl größer als 0 |
| `COLLECTION=<INDEX> uv run python src/dokument_pruefen.py "<NEU>"` | eine Zeile `OK  <NEU>`, darunter kein `NICHT OK` |
| `uv run pytest -q` | am Ende `passed`, kein `failed` |
| `uv run python src/repo_scan.py` | „Dateinamen aus den Ordnern 05–07: keine“ und „Wortlaut aus den lokalen Dateien: keiner“ |

Dann zählen, ob die neue Fassung im Index liegt und die alte nicht mehr. `<NEU>` und `<ALT>`
durch die Dateinamen ersetzen:

```bash
curl -s -X POST localhost:6333/collections/<INDEX>/points/count \
  -H 'Content-Type: application/json' \
  -d '{"exact":true,"filter":{"must":[{"key":"quelle","match":{"value":"<NEU>"}}]}}'
curl -s -X POST localhost:6333/collections/<INDEX>/points/count \
  -H 'Content-Type: application/json' \
  -d '{"exact":true,"filter":{"must":[{"key":"quelle","match":{"value":"<ALT>"}}]}}'
```

Erwartet: beim neuen Namen `"count":` **größer als 0**, beim alten `"count":0`.

`dokument_pruefen.py` zeigt, ob das neue Dokument richtig gelesen wurde: wie viel seines Textes
im Index steht, ob die Gliederungsnummern erkannt wurden und, bei Richtlinien, ob alle Abschnitte
(Bausteine 1 bis 8) vorkommen. Steht bei „Im Index“ `0 Teile`, ist der Name falsch geschrieben
oder das Dokument wurde nicht eingelesen. Bei jedem anderen `NICHT OK` liegt das Dokument im
Index, die Suche findet aber Teile davon nicht. In beiden Fällen das Entwicklungsteam fragen.

Mit `--alle` statt des Dateinamens prüft es den ganzen Bestand und zeigt nur Auffälliges. Diese
Ausgabe nennt auch Dateinamen aus den Ordnern 05–07: nicht weitergeben, nicht in Issues.

## 5. Aufs Cluster bringen

Das macht das Entwicklungsteam. Bitte schicken:

- die neue Datei selbst,
- den alten und den neuen Dateinamen,
- die geänderten Zeilen aus Schritt 2,
- die Ausgaben aus Schritt 4.

Das Team bringt die Registeränderung per Pull Request ins Repo und die neue Datei sowie den Index
aufs Cluster.

Ein ganz neues Dokument, das noch nicht im Bestand ist, geht immer an das Entwicklungsteam. Es
braucht einen eigenen Eintrag im Register und kommt nur über das Team in die Testumgebung auf dem
Cluster.
