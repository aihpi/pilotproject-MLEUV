"""Messskript für Formular-Fundstellen (#4): dieselbe Suche wie das Werkzeug. Ohne Qdrant und Modell."""
from types import SimpleNamespace

import pytest

import eval_fundstellen as ef
import messung
import nachspielen
import vorschlag

FELDER = [
    {"abschnitt": 4, "id": "requirements", "label": "Zuwendungsvoraussetzungen", "vorschlag": True},
    {"abschnitt": 4, "id": "selectionCriteria", "label": "Auswahl- und Wertungskriterien",
     "vorschlag": False},
    {"abschnitt": 1, "id": "goal", "label": "Förderziel", "vorschlag": False},
]
MIT_FELD = {"abschnittsbindung": True, "profilabgleich": True, "feldbindung": True,
            "urteil_je_feld": True}


def _block(label, fundstelle=None):
    return {"kurz": "Text", "feld_label": label, "fundstelle": fundstelle or f"RL, Nr. {label}",
            "punkt": SimpleNamespace(payload={"quelle": "RL", "nummer": "4", "baustein": 4})}


@pytest.fixture
def umgebung(monkeypatch):
    suchen, urteile = [], []
    monkeypatch.setattr(nachspielen, "felddefinitionen", lambda: FELDER)
    monkeypatch.setitem(nachspielen.FELDQUELLE, "quelle", "shared")
    monkeypatch.setattr(ef, "OHNE_SHARED", False, raising=False)

    def such(abschnitt_nr, felder, eingabe="", **k):
        suchen.append({"felder": felder, **k})
        return {"bloecke": [_block(f["label"]) for f in felder],
                "metas": [], "profiltreffer": {}, "vorbilder": {}, "zaehler": {}}
    monkeypatch.setattr(vorschlag, "fundstellen_suchen", such)

    def urteil(art, text, feld=None, bedingungen=None):
        urteile.append(feld)
        return "traegt", "ok"
    monkeypatch.setattr(messung, "urteil_holen", urteil)
    return suchen, urteile


def _fall(felder, **k):
    return {"abschnitt": 4, "felder": felder, "bedingungen": "Tierschutz", "heute": "x",
            "profil": {"financingType": "share"}, **k}


def test_sucht_mit_beschriftung(umgebung):
    suchen, _ = umgebung
    ef.stellen(_fall(["selectionCriteria"]), MIT_FELD)
    assert [f["label"] for f in suchen[0]["felder"]] == ["Auswahl- und Wertungskriterien"]


def test_gemischter_fall_sucht_je_feldgruppe_wie_der_dienst(umgebung):
    suchen, _ = umgebung
    ef.stellen(_fall(["selectionCriteria", "requirements"]), MIT_FELD)
    arten = {tuple(f["id"] for f in s["felder"]): s.get("abfrageart") for s in suchen}
    assert arten == {("selectionCriteria",): None, ("requirements",): "vorschlagen"}


def test_landesfoerderung_als_vorgabe(umgebung):
    suchen, _ = umgebung
    ef.stellen(_fall(["requirements"]), MIT_FELD)
    assert suchen[0]["foerderprofil"] == {"gak": False, "stateAid": False}


def test_profilabgleich_aus_heisst_ohne_profil(umgebung):
    suchen, _ = umgebung
    ef.stellen(_fall(["requirements"]), {**MIT_FELD, "profilabgleich": False})
    assert suchen[0]["profil"] is None
    ef.stellen(_fall(["requirements"]), MIT_FELD)
    assert suchen[1]["profil"] == {"financingType": "share"}


def test_urteil_bekommt_beschriftung(umgebung):
    _, urteile = umgebung
    ef.stellen(_fall(["selectionCriteria"]), {**MIT_FELD, "urteil_je_feld": False})
    assert urteile == ["Auswahl- und Wertungskriterien"]


def test_beurteilt_alle_gelieferten_stellen(umgebung, monkeypatch):
    _, urteile = umgebung
    gross = [_block("Zuwendungsvoraussetzungen")] * 7
    monkeypatch.setattr(vorschlag, "fundstellen_suchen", lambda *a, **k: {
        "bloecke": gross, "metas": [], "profiltreffer": {}, "vorbilder": {}, "zaehler": {}})
    assert len(ef.stellen(_fall(["requirements"]), MIT_FELD)) == 7


@pytest.mark.parametrize("kennung", ["gibtsnicht", "goal"])
def test_unbekannte_oder_fremde_kennung_bricht_ab(umgebung, kennung):
    with pytest.raises(SystemExit):
        ef.stellen(_fall([kennung]), MIT_FELD)


def test_ohne_shared_bricht_ab(umgebung, monkeypatch):
    monkeypatch.setitem(nachspielen.FELDQUELLE, "quelle", "felder.json")
    with pytest.raises(SystemExit):
        ef.stellen(_fall(["requirements"]), MIT_FELD)
    # Gegenprobe: ausdrücklich gewollt, dann läuft es.
    monkeypatch.setattr(ef, "OHNE_SHARED", True)
    assert ef.stellen(_fall(["requirements"]), MIT_FELD)


def test_dieselbe_fundstelle_aus_beiden_gruppen_zaehlt_einmal(umgebung, monkeypatch):
    # Wie server.ts: doppelte Fundstellen über beide Anfragen hinweg entfernen.
    monkeypatch.setattr(vorschlag, "fundstellen_suchen", lambda nr, felder, **k: {
        "bloecke": [_block(felder[0]["label"], "RL A, Nr. 4.2")], "metas": [],
        "profiltreffer": {}, "vorbilder": {}, "zaehler": {}})
    assert len(ef.stellen(_fall(["selectionCriteria", "requirements"]), MIT_FELD)) == 1


def test_gegenprobe_verschiedene_fundstellen_bleiben(umgebung):
    assert len(ef.stellen(_fall(["selectionCriteria", "requirements"]), MIT_FELD)) == 2


def test_arme_reichen_bindungen_durch(umgebung):
    suchen, _ = umgebung
    ef.stellen(_fall(["requirements"]), ef.ARME["ohne"][1])
    ef.stellen(_fall(["requirements"]), ef.ARME["feld-je-feld"][1])
    assert (suchen[0]["feldbindung"], suchen[0]["abschnittsbindung"]) == (False, False)
    # Werkzeug-Arm: None, damit dieselbe Konfiguration gilt wie im Formular.
    assert (suchen[1]["feldbindung"], suchen[1]["abschnittsbindung"]) == (None, None)


def test_abschnitt_als_text(umgebung):
    assert ef.stellen(_fall(["requirements"], abschnitt="4"), MIT_FELD)


def test_shared_kennzeichnet_vorschlagsfelder(felder_aus_shared):
    # Ohne das Merkmal liefe jedes Feld in der Übernahmegruppe, still und ohne Abfrageart.
    nachspielen.felddefinitionen.cache_clear()
    felder = {f["id"]: f for f in nachspielen.felddefinitionen()}
    felder_aus_shared(nachspielen.FELDQUELLE.get("quelle"))
    assert felder["requirements"]["vorschlag"] is True and felder["goal"]["vorschlag"] is False
