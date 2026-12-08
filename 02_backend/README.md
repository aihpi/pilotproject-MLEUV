# Vorschlagsdienst

Python-Dienst (FastAPI) für Suche, Feldvorschläge, Richtlinientext, Prüfmodus und Messung.
Einrichtung, Indexaufbau und Start stehen in der [README im Hauptordner](../README.md); den
Aufbau beschreibt [docs/aufbau.md](../docs/aufbau.md).

```bash
uv sync
uv run pytest -q                                   # ohne Modell, Netz und Qdrant
uv run uvicorn api:app --port 8000 --app-dir src   # Dienst
uv run python src/test_llm.py                      # antwortet der Modell-Endpunkt?
```

| Ordner | Was es tut |
|---|---|
| `src/` | Dienst, Aufbereitung des Index, Messskripte |
| `prompts/de/` | Prompts für Vorschlag, Satzfilter, Korrektur, Verweise, Prüfung |
| `eval/` | Goldstandard, Feldfälle, Befunde und Bestätigungen aus den Rückmeldungen |
| `tests/` | Tests ohne Modell und Index |

Messläufe gegen den Goldstandard (`eval.py`, `eval_feld.py`, `eval_deckung.py`,
`eval_fundstellen.py`) und der Nachspieler (`nachspielen.py`) brauchen Modell und Index.
Vor einer neuen Kennzahl erst prüfen, ob eines dieser Skripte sie schon misst.

Dateien mit `_lokal` im Namen und `data/` bleiben lokal: Sie tragen Wortlaut oder Dateinamen
aus vertraulichen Ordnern.
