"""Etikett „durch Ihre Angabe gedeckt“ (#9): Wächter wieder eingehängt. Ohne Modell."""
import ast
import inspect
import pathlib

import pytest

import deckung
import vorschlag

FELDER = [{"id": "selectionCriteria", "label": "Auswahl- und Wertungskriterien",
           "help": "Nicht der Empfängerkreis selbst (der steht in Baustein 3)."},
          {"id": "area", "label": "Gebietskulisse"}]


def _v(fid, deckung_text):
    return {"feld": fid, "label": next(f["label"] for f in FELDER if f["id"] == fid),
            "wert": "W", "deckung": deckung_text}


@pytest.fixture
def urteile(monkeypatch):
    gesehen = []

    def beurteilen(faelle, max_parallel=6):
        gesehen.extend(faelle)
        return [antwort.pop(0) for _ in faelle]
    antwort = []
    monkeypatch.setattr(deckung, "mehrere_beurteilen", beurteilen)
    return antwort, gesehen


def test_nicht_tragende_deckung_verliert_das_etikett(urteile):
    antwort, _ = urteile
    antwort += [("traegt_nicht", "Empfängerkreis, kein Kriterium", "m"), ("traegt", "", "m")]
    v = [_v("selectionCriteria", "Tierschutzvereine"), _v("area", "im Land Brandenburg")]
    befunde = vorschlag._deckungen_nachpruefen(v, FELDER)
    assert v[0]["deckung"] is None and v[1]["deckung"] == "im Land Brandenburg"
    assert len(befunde) == 1 and "selectionCriteria" in befunde[0]


def test_teilweise_ist_nicht_gedeckt(urteile):
    antwort, _ = urteile
    antwort += [("teilweise", "", "m")]
    v = [_v("area", "Brandenburg")]
    vorschlag._deckungen_nachpruefen(v, FELDER)
    assert v[0]["deckung"] is None


def test_ausfall_des_urteils_laesst_das_etikett(urteile):
    antwort, _ = urteile
    antwort += [(None, "Urteil nicht erreichbar: Timeout", None)]
    v = [_v("area", "im Land Brandenburg")]
    assert vorschlag._deckungen_nachpruefen(v, FELDER) == [] and v[0]["deckung"]


def test_richter_bekommt_die_feldbeschreibung(urteile):
    antwort, gesehen = urteile
    antwort += [("traegt", "", "m")]
    vorschlag._deckungen_nachpruefen([_v("selectionCriteria", "X")], FELDER)
    assert "Nicht der Empfängerkreis" in gesehen[0][0]


def test_ohne_deckung_kein_aufruf(urteile):
    _, gesehen = urteile
    assert vorschlag._deckungen_nachpruefen([_v("area", None)], FELDER) == [] and gesehen == []


def test_vorschlagen_haengt_den_waechter_ein():
    # Der Wächter war im Oktober ausgehängt; ein Aufruf in `vorschlagen` muss es wieder geben.
    baum = ast.parse(inspect.getsource(vorschlag.vorschlagen))
    aufrufe = [n.func.id for n in ast.walk(baum)
               if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "_deckungen_nachpruefen" in aufrufe


def test_prompt_prueft_feld_und_rolle():
    text = pathlib.Path("prompts/de/deckung_pruefen.yaml").read_text(encoding="utf-8")
    assert "Beantwortet die Stelle die Frage DIESES Feldes" in text and "Stimmt die Rolle" in text


def test_auswahlwerte_gehen_als_beschriftung_an_den_richter(urteile):
    antwort, gesehen = urteile
    antwort += [("traegt", "", "m")]
    felder = [{"id": "payment", "label": "Auszahlungsverfahren",
               "options": [{"value": "refund", "label": "Erstattungsprinzip"}]}]
    vorschlag._deckungen_nachpruefen([{"feld": "payment", "label": "Auszahlungsverfahren",
                                       "wert": "refund", "deckung": "nach Nachweis"}], felder)
    assert gesehen[0][1] == "Erstattungsprinzip"


def test_klartext_fuer_listen_und_freitext():
    feld = {"options": [{"value": "a", "label": "Eins"}, {"value": "b", "label": "Zwei"}]}
    assert vorschlag._wert_klartext(["a", "b"], feld) == "Eins, Zwei"
    assert vorschlag._wert_klartext("frei", feld) == "frei"


def test_frist_laesst_das_etikett(monkeypatch):
    import time
    monkeypatch.setattr(deckung, "beurteilen", lambda *f: (time.sleep(2), ("traegt_nicht", "", "m"))[1])
    t0 = time.monotonic()
    ergebnis = deckung.mehrere_beurteilen([("F", "W", "S")], frist=0.2)
    assert ergebnis[0][0] is None and time.monotonic() - t0 < 1.5


@pytest.mark.parametrize("modul", ["eval_deckung", "pruefmodus"])
def test_messung_und_pruefmodus_ohne_waechter(modul):
    # eval_deckung fällt dasselbe Urteil selbst; der Prüfmodus hat keine Angabe der Bearbeiterin.
    quelle = pathlib.Path(f"src/{modul}.py").read_text(encoding="utf-8")
    assert "deckung_pruefen=False" in quelle
