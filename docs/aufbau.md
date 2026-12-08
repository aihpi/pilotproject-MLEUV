# Aufbau

Wie das Werkzeug gebaut ist: Schichten, Weg einer Anfrage, Module, Wissensbestände, Prompts.
Bedienung: [handbuch.md](handbuch.md). Start und Indexaufbau: [README](../README.md).

**Vier Leitplanken erklären fast jede Entscheidung:**

1. **Assistenz, keine Entscheidung** — deshalb der Bestätigungsschritt vor jeder Übernahme,
   und deshalb sortiert das Modell, ohne auszuwählen.
2. **Alles im Haus** — die Quelldokumente sind teils vertraulich, deshalb lokale Container
   oder das Cluster des AISC und ein Korpusordner außerhalb von git.
3. **Keine Aussage ohne Fundstelle** — Unsicheres heißt `[Unklar]` statt geraten; deshalb der
   Satzfilter mit Zeichenvergleich und kein Ersatzvorschlag bei Ausfall.
4. **Fest, wo es geht** — Prüfregeln, Richtlinientext und Belegprüfung kommen ohne Modell aus,
   denn Gerechnetes streut nicht.

## Auf einen Blick

| Schicht | Womit gebaut | Port | Zustand |
|---|---|---|---|
| **Oberfläche** | React, Vite, TanStack Query, KERN UX | 5173 | keiner |
| **Node-API** | Node 20, Fastify, zod, `docx` | 4317 | Entwürfe in einer Datei (`DRAFTS_FILE`) |
| **Vorschlagsdienst** | Python, FastAPI, LiteLLM, docling, fastembed | 8000 | zustandslos |
| **Suchindex** | Qdrant | 6333 | Volume bzw. `02_backend/.data/qdrant` |
| **Sprachmodell** | LiteLLM-Endpunkt des AISC, Ausweichkette | — | extern |

## Der Weg einer Anfrage

```
Browser  :5173   Oberfläche
   │  /api/*
   ▼
Node     :4317   Entwurf, Chat-Stufen, Felddefinitionen, Word-Export
   │  /vorschlag · /korrektur · /richtlinie · /pruefen · /begruendung
   │  /aehnliche_richtlinien · /status
   ▼
Python   :8000   Suche, Vorschlag, Text, Prüfung
   ├──► Qdrant   :6333   Vektor- und BM25-Index
   └──► LiteLLM          Sprachmodell mit Ausweichkette
```

**Die Naht zwischen Node und Python:** Node kennt Entwurf, Chat-Stufe und Felddefinitionen
und schickt sie mit; Python kennt Korpus, Musterbausteine und Modell und antwortet mit Wert,
Beleg und Konfidenz. Felddefinitionen werden **nicht** doppelt gepflegt — einzige Quelle ist
`packages/shared`. Fällt Python aus, gibt es **keinen** Ersatzvorschlag, und die Oberfläche
zeigt einen Hinweis.

## Ein Satz auf seinem Weg

Die Bearbeiterin schreibt: „Wir wollen Tierheime im Land fördern, damit der Tierschutz verbessert
wird. Reine Landesmittel, Zuwendung als Zuschuss.“

1. **Node** weiß, welcher Baustein an der Reihe ist und welche Felder dazu gehören, und schickt
   beides mit dem Satz an den Python-Dienst.
2. **Suchen je Feld** — mit Feldname und Mustersätzen, eingegrenzt auf den Abschnitt und auf
   Richtlinien, die zum Entwurf passen; ein gewähltes Vorbild kommt zuerst. Qdrant liefert
   Treffer nach Bedeutung (Vektoren) und Wortlaut (BM25).
3. **Kürzen und belegen** — nur die tragenden Sätze bleiben, zeichenweise gegen die Quelle geprüft.
4. **Vorschlagen** — je Feld ein Wert im Satzrahmen des Musterbausteins, mit Beleg und Herkunft;
   sonst `[Unklar]`.
5. **Bestätigen** — erst „Vorschlag übernehmen“ schreibt in den Entwurf; die Prüfregeln laufen,
   eine begründungspflichtige Abweichung landet im Prüfvermerk.
6. **Am Ende** formuliert der Dienst den Text je Abschnitt; heraus kommen zwei Word-Dateien.

## Ordner

| Ordner | Inhalt |
|---|---|
| `01_frontend` | npm-Workspace: `apps/web` (Oberfläche), `apps/api` (Node-Dienst), `packages/shared` (Schema, Abschnitte, Prüfregeln) |
| `02_backend` | Python-Dienst: Aufbereitung, Suche, Vorschlag, Richtlinientext, Messung |
| `docs` | Handbuch, Aufbau, Betrieb, Anleitungen |
| `k8s` | Manifeste für das Cluster, Argo CD spielt sie ein |
| `00_aisc` | Logos |

Die Planungsunterlagen sind nicht Teil des Repos.

## Die Module, vier Sorten

**Läuft bei jeder Anfrage**

| Modul | Aufgabe |
|---|---|
| [anfrage.py](../02_backend/src/anfrage.py) | baut aus Abschnitt und Eingabe die Suchanfrage |
| [retrieval.py](../02_backend/src/retrieval.py) | hybride Suche, Rerang oder Mehrheitsentscheid |
| [sparse.py](../02_backend/src/sparse.py) | BM25-Vektoren dazu |
| [profilfilter.py](../02_backend/src/profilfilter.py) | welche Korpusrichtlinien zum Entwurf passen |
| [satzfilter.py](../02_backend/src/satzfilter.py) | kürzt auf tragende Sätze, prüft den Beleg zeichengenau |
| [vorschlag.py](../02_backend/src/vorschlag.py) | Wert je Formularfeld — die eigentliche Leistung |
| [vorbild.py](../02_backend/src/vorbild.py) | genanntes Vorbild erkennen, ähnliche Richtlinien vorschlagen |
| [deckung.py](../02_backend/src/deckung.py) | trägt die angegebene Stelle den Wert? |
| [korrektur.py](../02_backend/src/korrektur.py) | Korrektur der Bearbeiterin als Anweisung je Feld lesen |
| [richtlinie.py](../02_backend/src/richtlinie.py) | formuliert einen Abschnitt aus bestätigten Angaben, prüft den Text |
| [behoerden.py](../02_backend/src/behoerden.py) | Behördenkürzel und amtliche Namen |
| [begruendung.py](../02_backend/src/begruendung.py) | wie frühere Richtlinien dieselbe Abweichung begründet haben |

**Baut den Index auf** (Reihenfolge siehe [README](../README.md) und
[neue-dokumente.md](neue-dokumente.md))

| Modul | Aufgabe |
|---|---|
| [ingest.py](../02_backend/src/ingest.py) | PDFs → docling → Textstücke → Qdrant |
| [adressierung.py](../02_backend/src/adressierung.py) + [adressen_schreiben.py](../02_backend/src/adressen_schreiben.py) | jedem Textstück sagen, wo es steht (`ANBest-G, Nummer 8.1`) |
| [bausteine_schreiben.py](../02_backend/src/bausteine_schreiben.py) | Baustein 1 bis 8 je Textstück aus Richtlinien |
| [korpusprofile.py](../02_backend/src/korpusprofile.py) | Steckbrief je Korpusrichtlinie: welche Werte sie gewählt hat |
| [verweise.py](../02_backend/src/verweise.py) + [verweise_schreiben.py](../02_backend/src/verweise_schreiben.py) | Verweise auflösbar machen, Nachschlagetabelle bauen |
| [korpusordner.py](../02_backend/src/korpusordner.py) | in welchem Ordner eine Korpusdatei liegt (Rechtsebene, ELER) |
| [musterbausteine.py](../02_backend/src/musterbausteine.py) | Satzrahmen aus der Musterrichtlinie ziehen |
| [regeln.py](../02_backend/src/regeln.py) | Prüflogik aus dem Prozessmodell ziehen |

Die Paare `*_schreiben.py` sind die Startskripte zu ihrer Bibliothek: `adressierung.py` kann
rechnen, `adressen_schreiben.py` schreibt das Ergebnis in den Index.

**Betrieb**

| Modul | Aufgabe |
|---|---|
| [api.py](../02_backend/src/api.py) | Endpunkte: `/vorschlag`, `/korrektur`, `/richtlinie`, `/pruefen`, `/begruendung`, `/aehnliche_richtlinien`, `/dokument/{datei}`, `/gesundheit`, `/status` |
| [llm.py](../02_backend/src/llm.py) | jeder Modellaufruf, mit Ausweichkette und Zeitlimit |
| [config.py](../02_backend/src/config.py) | alle Schalter an einer Stelle — die beste Übersicht über das Stellbare |
| [protokoll.py](../02_backend/src/protokoll.py) | schreibt mit, was ein Lauf tatsächlich getan hat |
| [pruefmodus.py](../02_backend/src/pruefmodus.py) | hochgeladenen Entwurf zerlegen und gegenhalten — ohne Modell |

**Messen und Werkzeug**

| Modul | Aufgabe |
|---|---|
| [eval.py](../02_backend/src/eval.py) | Retrieval gegen Gold-Anker, deterministisch |
| [eval_feld.py](../02_backend/src/eval_feld.py) | landet der richtige Wert im richtigen Feld? |
| [eval_deckung.py](../02_backend/src/eval_deckung.py) | trägt die angegebene Stelle den Wert wirklich? |
| [eval_fundstellen.py](../02_backend/src/eval_fundstellen.py) | taugen die Fundstellen, die der Formular-Knopf liefert? |
| [eval_pruefmodus.py](../02_backend/src/eval_pruefmodus.py) | findet der Prüfmodus, was fehlt, ohne Falsches zu melden? |
| [nachspielen.py](../02_backend/src/nachspielen.py) | echte Sitzungen nachspielen und auswerten |
| [messung.py](../02_backend/src/messung.py) | gemeinsamer Rahmen für urteilsgestützte Messläufe |
| [judge_antwort.py](../02_backend/src/judge_antwort.py) | Antwortqualität; bewertendes Modell ≠ antwortendes |
| [rag_query.py](../02_backend/src/rag_query.py) | freie Frage von der Kommandozeile |
| [test_llm.py](../02_backend/src/test_llm.py) | antwortet der Modell-Endpunkt, welche Dimension? |
| [repo_scan.py](../02_backend/src/repo_scan.py) | steht vertraulicher Wortlaut im Repo? — vor jedem Push |

## Wissensbestände

Erzeugt, nicht von Hand gepflegt. Was Wortlaut aus den vertraulichen Ordnern trägt, heißt
`*_lokal.yaml`, liegt außerhalb von git und wird beim Laden über die öffentliche Datei gelegt.

| Bestand | Was darin steht | Wofür |
|---|---|---|
| `korpus_register.yaml` (+ lokal) | Brücke Kurzname ↔ Dateiname, Rechtsebene, Rang | Verweise finden ihr Ziel; zugleich die Liste der Dokumente, über die Auskunft gegeben wird |
| `korpus_status.yaml` | gültig oder abgelöst je Dokument | verhindert Zitate aus überholtem Recht — das größte Rechtsrisiko |
| `musterbausteine_lokal.yaml`, `musterbausteine_gak_lokal.yaml` | Textbausteine der Musterrichtlinie (Land, ELER/GAK) je Baustein | Satzrahmen; macht Abwesenheit feststellbar („hier fehlt die Kumulierungsregel") |
| `korpusprofile_lokal.yaml` | Steckbrief je Korpusrichtlinie: gewählte Werte, EU-Kofinanzierung | Suche nur in Richtlinien, die zum Entwurf passen |
| `regeln_roh_lokal.yaml` | Regeldokumentationen aus dem Prozessmodell | Rechtsstelle, Schwellenwert, Folge |
| `data/verweise.json` | Adresse → Chunks, auch rückwärts | „Wer verweist auf Nummer 6 der ANBest-P?" |
| `prompts/de/*.yaml` | je Aufgabe ein Prompt mit Prüfsumme | nachvollziehbar, welcher Wortlaut eine Ausgabe erzeugt hat |
| `eval/` | Goldstandard (Validierung, Holdout), Feldfälle, Befunde und Bestätigungen aus den Rückmeldungen | Messung gegen Gold-Anker und Nachspielen |

## Prompts · `prompts/de`

Neun Dateien, alle angeschlossen. Wer eine Ausgabe ändern will, ändert hier, nicht im Code.

| Datei | Geladen in |
|---|---|
| `feldvorschlag.yaml` | `vorschlag.py` — Wert je Formularfeld |
| `satzfilter.yaml` | `satzfilter.py` — tragende Sätze auswählen |
| `deckung_pruefen.yaml` | `deckung.py`, `vorschlag.py` — trägt die Stelle den Wert? |
| `korrektur.yaml` | `korrektur.py` — Korrektur als Anweisung je Feld |
| `richtlinie_abschnitt.yaml` | `richtlinie.py` — Abschnitt ausformulieren |
| `verweise.yaml` | `verweise.py` — Querverweise ziehen |
| `profilfeld.yaml` | `korpusprofile.py` — Steckbrieffelder mit Modell lesen |
| `fundstelle_tauglich.yaml` | `eval_fundstellen.py` — Messung der Fundstellen |
| `rag_system.yaml` | `rag_query.py`, `judge_antwort.py` — freie Frage, Antwort-Eval |

## Was aus Spark stammt

Aus dem Vorprojekt Spark sind Prompts, Schemata und Prüfverfahren übernommen, nicht die
Laufzeitumgebung. Lizenz EUPL-1.2, Nachnutzung mit Namensnennung.

| Spark-Teil | Wofür wir es nutzen |
|---|---|
| `modul-suche-und-zuordnung`, Stufe 2 | tragende Sätze wählen, mit Satznummer für den Zeichenvergleich → `satzfilter.py` |
| `modul-suche-und-zuordnung`, `consensus_vote` | Mehrheitsentscheid über mehrere Läufe → `retrieval.py` |
| `risikohinweis-service` | Modell sortiert, entscheidet nicht → `retrieval.py` |
| `rechtsquellenvorbereitung`, `cross_ref_extraction.yaml` | Querverweise zu Adressen machen → `verweise.py` |
| `prompt-loader`, `prompt-security` | Prompts mit Prüfsumme, Fremdtext gekapselt → alle Aufrufe |
| docling-Aufsatz der Ingestion | Dokumente an Überschriften schneiden → `ingest.py` |

## Wortschatz

| Begriff | Bedeutung |
|---|---|
| **Baustein** | einer der elf Abschnitte der Musterstruktur, 0 (Titel) bis 10 (Schlussformel). Im Code `section`. |
| **Musterrichtlinie** | die verbindliche Vorlage des Landes für den Aufbau einer Förderrichtlinie |
| **Musterbaustein** | ein Textbaustein daraus: der Satzrahmen, in den ein Vorschlag eingesetzt wird |
| **Fundstelle** | Dokument und Seite, aus der ein Zitat stammt |
| **Deckung** | die Stelle **der Eingabe**, die einen Wert trägt. Fehlt sie, ist der Wert aus dem Regelfall abgeleitet. |
| **Beleg** | wörtliches Zitat aus dem Korpus, zeichengenau geprüft. Verankert den Vorschlag, **beweist** den Wert nicht. |
| **Vorbild** | eine frühere Richtlinie, an die angelehnt wird: bisherige Praxis, keine Rechtsgrundlage |
| **Prüfvermerk** | das zweite Arbeitsergebnis: die begründungspflichtigen Abweichungen, Anschreiben ans MdFE |
| **Chunk, Textstück** | Ausschnitt eines Dokuments, wie er in den Index geht — geschnitten an Überschriften |
| **Holdout** | Dokumente, die absichtlich nicht im Index liegen, damit eine Messung nicht prüft, was sie kennt |
| **RRF** | Verfahren, das zwei Trefferlisten (Bedeutung und Wortlaut) zu einer zusammenführt |
| **MdFE** | Ministerium der Finanzen und für Europa Brandenburg — Empfänger des Prüfvermerks |
| **MLEUV** | Ministerium für Landwirtschaft, Umwelt und Verbraucherschutz Brandenburg — der Auftraggeber |
| **GAK** | Gemeinschaftsaufgabe „Verbesserung der Agrarstruktur und des Küstenschutzes" |
| **§ 44 LHO** | Landeshaushaltsordnung, die Vorschrift, nach der Zuwendungen gewährt werden |
| **ANBest-P** | Allgemeine Nebenbestimmungen für Zuwendungen zur Projektförderung |
| **KERN UX** | Gestaltungsstandard der öffentlichen Verwaltung, Grundlage der Oberfläche |
| **Spark** | Vorprojekt, aus dem Prompts und Prüfverfahren übernommen sind |
