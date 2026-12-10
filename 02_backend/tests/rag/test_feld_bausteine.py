"""Bausteinbindung je Feld (#6). Ohne Qdrant und Modell."""
import pytest
from qdrant_client import models

import nachspielen
import retrieval
import vorschlag


@pytest.mark.parametrize("modus", ["feld", "alle"])
def test_tabelle_bindet_nur_ihr_feld(monkeypatch, modus):
    # Das Argumente-Dict teilen sich die Felder eines Abschnitts. Die Umbindung von
    # `forwarding` darf `recipients` im selben Aufruf nicht mitnehmen.
    monkeypatch.setattr(vorschlag, "FILTERFELDER", modus)
    gemeinsam = {"nur_baustein": 3, "nur_arten": None}
    a = vorschlag._argumente_je_feld({"id": "forwarding"}, gemeinsam, None)
    b = vorschlag._argumente_je_feld({"id": "recipients"}, gemeinsam, None)
    assert a["nur_baustein"] == (3, 6) and b["nur_baustein"] == 3 and gemeinsam["nur_baustein"] == 3


@pytest.mark.parametrize("modus", ["feld", "alle"])
def test_frei_hebt_die_bindung_auf(monkeypatch, modus):
    monkeypatch.setattr(vorschlag, "FILTERFELDER", modus)
    a = vorschlag._argumente_je_feld({"id": "successCriteria"}, {"nur_baustein": 2}, None)
    assert a.get("nur_baustein") is None


@pytest.mark.parametrize("modus", ["feld", "alle"])
def test_gegenprobe_ungebundene_suche_bleibt_ungebunden(monkeypatch, modus):
    monkeypatch.setattr(vorschlag, "FILTERFELDER", modus)
    a = vorschlag._argumente_je_feld({"id": "forwarding"}, {"nur_arten": None}, None)
    assert "nur_baustein" not in a or a["nur_baustein"] is None


def test_gegenprobe_feld_ohne_eintrag_unveraendert():
    assert vorschlag._argumente_je_feld({"id": "goal"}, {"nur_baustein": 1}, None)["nur_baustein"] == 1


def test_kennungen_der_tabelle_gibt_es_und_der_eigene_baustein_steht_vorn(felder_aus_shared):
    felder = {f["id"]: f for f in nachspielen.felddefinitionen()}
    felder_aus_shared(nachspielen.FELDQUELLE.get("quelle"))
    for fid, bausteine in vorschlag.FELD_BAUSTEINE.items():
        assert fid in felder, fid
        if bausteine is not vorschlag.FREI:
            assert bausteine[0] == felder[fid]["abschnitt"], fid


def _baustein_bedingung(filt):
    return next(b for b in filt.must if getattr(b, "key", None) == "baustein")


def test_filter_mit_mehreren_bausteinen():
    # Vorher rot mit TypeError: int() eines Tupels.
    b = _baustein_bedingung(retrieval._gueltig_filter(False, nur_baustein=(3, 6)))
    assert isinstance(b.match, models.MatchAny) and b.match.any == [3, 6]


def test_gegenprobe_filter_mit_einem_baustein():
    b = _baustein_bedingung(retrieval._gueltig_filter(False, nur_baustein=4))
    assert isinstance(b.match, models.MatchValue) and b.match.value == 4


def test_belege_je_feld_reicht_die_bausteine_durch(monkeypatch):
    gesehen = {}

    def suche(text, **k):
        gesehen[k.get("nur_baustein")] = True
        return []
    monkeypatch.setattr(vorschlag, "hybrid_search", suche)
    vorschlag.belege_je_feld([{"id": "forwarding", "label": "Weiterleitung an Dritte"},
                              {"id": "recipients", "label": "Zuwendungsempfänger"}],
                             "", 3, nur_baustein=3)
    assert (3, 6) in gesehen and 3 in gesehen


def test_vorbild_teilsuche_folgt_der_umbindung(monkeypatch):
    aufrufe = []

    def suche(text, **k):
        aufrufe.append((tuple(k.get("nur_quellen") or ()), k.get("nur_baustein")))
        return []
    monkeypatch.setattr(vorschlag, "hybrid_search", suche)
    vorschlag.belege_je_feld([{"id": "forwarding", "label": "Weiterleitung an Dritte"}], "", 3,
                             nur_baustein=3, vorbild_quellen={"V"})
    vorschlag.belege_je_feld([{"id": "successCriteria", "label": "Kriterien für die Erfolgskontrolle"}],
                             "", 2, nur_baustein=2, vorbild_quellen={"V"})
    im_vorbild = [b for q, b in aufrufe if q == ("V",)]
    assert (3, 6) in im_vorbild and None in im_vorbild and 3 not in im_vorbild and 2 not in im_vorbild
