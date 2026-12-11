<div style="background-color: #ffffff; color: #000000; padding: 10px;">
<img src="00_aisc/img/logo_aisc_bmftr.jpg">
<h1> Richtlinien-Assistent MLEUV</h1>
</div>

KI-gestütztes Werkzeug zur Erstellung und Prüfung von Förderrichtlinien nach § 44 LHO, entstanden
im Pilotprojekt mit dem Ministerium für Landwirtschaft, Umwelt und Verbraucherschutz Brandenburg.

Es führt durch die elf Bausteine der Musterstruktur, schlägt je Feld einen Wert vor, sagt, woher
er stammt, und formuliert am Ende Richtlinie und Prüfvermerk als Word-Datei. **Es entscheidet
nichts:** jeder Vorschlag wird bestätigt, geändert oder verworfen.

## Dokumentation

| Datei | Was es tut |
|---|---|
| [docs/handbuch.md](docs/handbuch.md) | Bedienung Schritt für Schritt |
| [docs/aufbau.md](docs/aufbau.md) | Aufbau, Module, Wortschatz |
| [docs/neue-dokumente.md](docs/neue-dokumente.md) | neue Fassung eines Dokuments einspielen |

## Starten

Braucht Docker, [uv](https://docs.astral.sh/uv/), Node 20 und Zugang zum LiteLLM-Endpunkt des AISC.

```bash
(cd 02_backend && docker compose up -d && uv sync && cp .env.example .env)   # .env ausfüllen
(cd 01_frontend && npm ci)
```

In `.env`: `LITELLM_BASE_URL`, `LITELLM_API_KEY`, `LLM_MODEL`, `EMBEDDING_MODEL`. Die
Quelldokumente gehören nach `02_backend/data/Daten des MLEUV/` (nicht im Repo).
`CORPUS_PREFIXES` nennt die Ordner, die in den Suchindex kommen; leer heißt alle.

**Suchindex aufbauen** (einmalig, aus `02_backend`, in dieser Reihenfolge):

```bash
uv run python src/musterbausteine.py --pdf "<Musterrichtlinie>"
uv run python src/ingest.py
uv run python src/adressen_schreiben.py
uv run python src/neu_schneiden.py --ziel mleuv_gliederung
COLLECTION=mleuv_gliederung uv run python src/bausteine_schreiben.py
COLLECTION=mleuv_gliederung uv run python src/korpusprofile.py --mit-modell
COLLECTION=mleuv_gliederung uv run python src/verweise_schreiben.py
```

`ingest.py` füllt den Rohindex `mleuv_durchstich`; das Werkzeug liest den daraus nach
Gliederungsnummern geschnittenen Index aus `COLLECTION` in `.env`.

**Starten** (zwei Shells):

```bash
cd 02_backend && LITELLM_LOCAL_MODEL_COST_MAP=True uv run uvicorn api:app --port 8000 --app-dir src
cd 01_frontend && npm run dev          # http://localhost:5173
```

Fehlt etwas (Suchindex, Musterbausteine, Dienst), zeigt die Oberfläche einen Hinweis.

**Tests:**

```bash
(cd 02_backend && uv run pytest -q)
(cd 01_frontend && npm test && npm run typecheck)
```

## Betrieb

Testbetrieb auf einem Kubernetes-Cluster, nicht öffentlich zugänglich. Argo CD rollt ihn aus
`k8s/` aus.

## Grenzen

- Kein Ersatz für fachliche und rechtliche Prüfung.
- Die Redaktionsansicht (Stufe 2) ist ein Mockup; der echte Textweg ist „Richtlinientext“.

## Lizenz

Siehe [LICENSE](LICENSE). Übernommene Teile des Spark-Vorprojekts stehen unter EUPL-1.2 und werden
mit Namensnennung nachgenutzt.

---

<img src="00_aisc/img/logo_bmftr_de.png" alt="BMFTR" style="width:170px;"/>

Das [AI Service Centre Berlin-Brandenburg](https://hpi.de/kisz) wird vom
[Bundesministerium für Forschung, Technologie und Raumfahrt](https://www.bmbf.de/) unter dem
Förderkennzeichen 16IS22092 gefördert.
