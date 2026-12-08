"""Eingrenzung der Suche (#10): Profilfilter hart/weich/aus, Ebenenfilter. Ohne Qdrant."""
from types import SimpleNamespace

import profilfilter
import retrieval
import vorschlag


def punkt(quelle, art="richtlinie"):
    return SimpleNamespace(payload={"quelle": quelle, "art": art})


def test_bevorzugen_sortiert_stabil_und_laesst_niemanden_weg():
    punkte = [punkt("A"), punkt("B"), punkt("C"), punkt("D")]
    sortiert = retrieval.bevorzugen(punkte, {"C", "A"})
    assert [p.payload["quelle"] for p in sortiert] == ["A", "C", "B", "D"]


def test_gegenprobe_bevorzugen_ohne_quellen_aendert_nichts():
    punkte = [punkt("B"), punkt("A")]
    assert retrieval.bevorzugen(punkte, None) == punkte


def test_mustervorlage_gilt_als_bevorzugt():
    punkte = [punkt("X"), punkt("Muster", art="muster"), punkt("A")]
    assert [p.payload["quelle"] for p in retrieval.bevorzugen(punkte, {"A"})] == ["Muster", "A", "X"]


def test_profilfilter_modus_aus_der_umgebung():
    assert profilfilter._modus(None) == "weich"
    assert profilfilter._modus("quatsch") == "weich"
    assert profilfilter._modus("true") == "hart"
    assert profilfilter._modus("false") == "aus"
    assert profilfilter._modus("weich") == "weich"


def test_such_eingrenzung_je_modus(monkeypatch):
    monkeypatch.setattr(profilfilter, "passende_quellen", lambda profil, *a, **k: ({"A"}, {"A": 2}))
    monkeypatch.setattr(profilfilter, "MODUS", "hart")
    assert vorschlag.such_eingrenzung({"x": 1}, None)[:2] == (["A"], None)
    monkeypatch.setattr(profilfilter, "MODUS", "weich")
    assert vorschlag.such_eingrenzung({"x": 1}, None)[:2] == (None, {"A"})
    monkeypatch.setattr(profilfilter, "MODUS", "aus")
    assert vorschlag.such_eingrenzung({"x": 1}, None)[:2] == (None, None)


def test_ebenenfilter_nur_wenn_eingeschaltet(monkeypatch):
    monkeypatch.setattr(profilfilter, "passende_quellen", lambda *a, **k: (set(), {}))
    monkeypatch.setattr(vorschlag, "EBENENFILTER", False)
    assert vorschlag.such_eingrenzung({}, {"gak": False, "stateAid": False})[2] is None
    monkeypatch.setattr(vorschlag, "EBENENFILTER", True)
    assert vorschlag.such_eingrenzung({}, {"gak": False, "stateAid": False})[2] == ["Land"]
    assert set(vorschlag.such_eingrenzung({}, {"gak": True, "stateAid": True})[2]) == {"Land", "Bund", "EU"}


def test_gegenprobe_ohne_foerderprofil_keine_ebenen(monkeypatch):
    monkeypatch.setattr(profilfilter, "passende_quellen", lambda *a, **k: (set(), {}))
    monkeypatch.setattr(vorschlag, "EBENENFILTER", True)
    assert vorschlag.such_eingrenzung({}, None)[2] is None


def test_dienst_laedt_und_kennt_das_foerderprofil():
    import api
    assert "foerderprofil" in api.Anfrage.model_fields


def _je_feld_stubs(monkeypatch):
    """Zwei Teilanfragen; nach RRF läge die fremde Quelle X vorn, die passende A dahinter."""
    def p(i, quelle):
        return SimpleNamespace(id=i, payload={"quelle": quelle, "art": "richtlinie",
                                              "parent_id": i, "text": i})
    listen = {"a": [p("x1", "X"), p("a1", "A")], "b": [p("x1", "X"), p("x2", "X")]}
    monkeypatch.setattr(vorschlag, "_teilanfragen", lambda *a: ["a", "b"])
    monkeypatch.setattr(vorschlag, "hybrid_search",
                        lambda t, top_k=None, rerank=None, **k:
                        retrieval.bevorzugen(listen[t], k.get("bevorzugte_quellen")))
    monkeypatch.setattr(vorschlag, "bloecke_bilden",
                        lambda hits: [{"roh": h.id, "punkt": h} for h in hits])
    monkeypatch.setattr(vorschlag.satzfilter, "filtern",
                        lambda anliegen, b: ([{**x, "gefiltert": False} for x in b], []))
    monkeypatch.setattr(vorschlag, "ist_belegsatz", lambda t: True)
    monkeypatch.setattr(vorschlag, "passt_zur_einheit", lambda *a: True)
    monkeypatch.setattr(vorschlag, "TREFFER_JE_FELD", 1)


def test_je_feld_bevorzugt_auch_nach_dem_zusammenfuehren(monkeypatch):
    _je_feld_stubs(monkeypatch)
    bloecke, _ = vorschlag.belege_je_feld([{"id": "eligibleCosts"}], "", 5, bevorzugte_quellen={"A"})
    assert [b["punkt"].payload["quelle"] for b in bloecke] == ["A"]


def test_gegenprobe_je_feld_ohne_bevorzugte_quellen_unveraendert(monkeypatch):
    _je_feld_stubs(monkeypatch)
    bloecke, _ = vorschlag.belege_je_feld([{"id": "f"}], "", 7)
    assert [b["punkt"].id for b in bloecke] == ["x1"]


# --- #10 Filter je Feld -----------------------------------------------------------------------

def _aufzeichnen(monkeypatch, teilanfragen=lambda f, *a: [f.get("label") or f["id"]]):
    """Zeichnet je Suche Text und Argumente auf; Treffer sind leer, es geht nur um die Aufrufe."""
    aufrufe = []
    monkeypatch.setattr(vorschlag, "_teilanfragen", teilanfragen)
    monkeypatch.setattr(vorschlag, "hybrid_search",
                        lambda t, top_k=None, rerank=None, **k: aufrufe.append((t, k)) or [])
    monkeypatch.setattr(vorschlag, "FILTERFELDER", "feld")
    monkeypatch.setattr(vorschlag, "HOLDOUT_DATEIEN", {"H"})
    return aufrufe


def test_feld_profilfilter_nur_an_profilfeldern(monkeypatch):
    aufrufe = _aufzeichnen(monkeypatch)
    vorschlag.belege_je_feld([{"id": "inventory"}, {"id": "eligibleCosts"}], "", 6,
                             nur_quellen=["A"], bevorzugte_quellen={"A"})
    args = dict(aufrufe)
    assert args["inventory"].get("nur_quellen") is None
    assert args["inventory"].get("bevorzugte_quellen") is None
    assert args["eligibleCosts"]["nur_quellen"] == ["A"]


def test_gegenprobe_alle_jedes_feld_mit_profil(monkeypatch):
    aufrufe = _aufzeichnen(monkeypatch)
    monkeypatch.setattr(vorschlag, "FILTERFELDER", "alle")
    vorschlag.belege_je_feld([{"id": "inventory"}, {"id": "auditRights"}], "", 6,
                             nur_quellen=["A"], eu_ohne={"E"})
    assert all(k["nur_quellen"] == ["A"] and k.get("ohne_dateien") is None for _, k in aufrufe)


def test_gleicher_suchtext_verschiedene_argumente_zwei_suchen(monkeypatch):
    aufrufe = _aufzeichnen(monkeypatch, teilanfragen=lambda *a: ["gleich"])
    vorschlag.belege_je_feld([{"id": "inventory"}, {"id": "eligibleCosts"}], "", 6,
                             nur_quellen=["A"])
    assert len(aufrufe) == 2


def test_ohne_profil_nicht_mehr_suchen_als_bisher(monkeypatch):
    aufrufe = _aufzeichnen(monkeypatch, teilanfragen=lambda *a: ["gleich"])
    vorschlag.belege_je_feld([{"id": "inventory"}, {"id": "eligibleCosts"}], "", 6)
    assert len(aufrufe) == 1


def test_eu_feld_ohne_eu_quellen_und_holdout_bleibt(monkeypatch):
    aufrufe = _aufzeichnen(monkeypatch)
    vorschlag.belege_je_feld([{"id": "auditRights"}, {"id": "inventory"}], "", 6, eu_ohne={"E"})
    args = dict(aufrufe)
    assert set(args["auditRights"]["ohne_dateien"]) == {"E", "H"}
    assert args["inventory"].get("ohne_dateien") is None


def test_eu_ausschluss_ergaenzt_vorhandene_ausschluesse(monkeypatch):
    aufrufe = _aufzeichnen(monkeypatch)
    vorschlag.belege_je_feld([{"id": "auditRights"}], "", 6, eu_ohne={"E"}, ohne_dateien=["X"])
    assert set(aufrufe[0][1]["ohne_dateien"]) == {"E", "X"}


def test_feld_wird_ueber_die_kennung_erkannt(monkeypatch):
    aufrufe = _aufzeichnen(monkeypatch)
    vorschlag.belege_je_feld([{"id": "x", "label": "auditRights"}], "", 6, eu_ohne={"E"})
    assert aufrufe[0][1].get("ohne_dateien") is None


def test_filterfelder_vorgabe_feld():
    assert vorschlag._filterfelder("quatsch") == "feld"
    assert vorschlag._filterfelder(" Alle ") == "alle"
    assert vorschlag._filterfelder(None) == "feld"


def test_eu_eingrenzung_nur_ohne_gak(monkeypatch):
    monkeypatch.setattr(profilfilter, "eu_quellen", lambda *a: {"E"})
    monkeypatch.setattr(vorschlag, "FILTERFELDER", "feld")
    assert vorschlag.eu_eingrenzung({"gak": False, "stateAid": False}) == {"E"}
    assert vorschlag.eu_eingrenzung({"gak": True, "stateAid": False}) is None
    assert vorschlag.eu_eingrenzung(None) is None
    monkeypatch.setattr(vorschlag, "FILTERFELDER", "alle")
    assert vorschlag.eu_eingrenzung({"gak": False, "stateAid": False}) is None


def test_eu_quellen_nur_mit_merkmal():
    profile = {"a": {"eu_kofinanziert": True}, "b": {"eu_kofinanziert": False}, "c": {}}
    assert profilfilter.eu_quellen(profile) == {"a"}
    assert profilfilter.eu_quellen({}) == set()


def test_feldlisten_gibt_es_in_shared(felder_aus_shared):
    import nachspielen
    try:
        ids = {f["id"] for f in nachspielen.felddefinitionen()}
    except Exception:
        ids = set()
    felder_aus_shared(nachspielen.FELDQUELLE.get("quelle"))
    assert vorschlag.PROFILFELDER_SUCHE <= ids and vorschlag.EU_FELDER <= ids
    abschnitt5 = {f["id"] for f in nachspielen.felddefinitionen() if f["abschnitt"] == 5}
    assert abschnitt5 <= vorschlag.PROFILFELDER_SUCHE


def test_gleicher_suchtext_eu_feld_und_nachbar_stuerzt_nicht_ab(monkeypatch):
    # Der Dienst reicht ohne_dateien=None durch; das EU-Feld bekommt eine Liste. Gleicher
    # Mustersatz an beiden Feldern darf die Suche nicht abbrechen.
    aufrufe = _aufzeichnen(monkeypatch, teilanfragen=lambda *a: ["gleich"])
    vorschlag.belege_je_feld([{"id": "auditRights"}, {"id": "inventory"}], "", 6,
                             eu_ohne={"E"}, ohne_dateien=None)
    assert len(aufrufe) == 2


def test_kette_dienst_bis_suche_je_feld(monkeypatch):
    """Förderprofil vom Dienst über `vorschlagen` bis zur Suche: ohne gak fallen EU-Quellen weg."""
    from fastapi.testclient import TestClient
    import api
    erhalten = {}

    def belege(*a, **k):
        erhalten.update(k)
        raise RuntimeError("Halt nach der Übergabe")
    monkeypatch.setattr(vorschlag, "belege_je_feld", belege)
    monkeypatch.setattr(vorschlag, "FILTERFELDER", "feld")
    monkeypatch.setattr(profilfilter, "eu_quellen", lambda *a: {"E"})
    anfrage = {"abschnitt_nr": 6, "eingabe": "", "suchkontext": "x",
               "felder": [{"id": "auditRights", "label": "Prüfberechtigte Stellen", "kind": "text"}]}
    client = TestClient(api.app)
    client.post("/vorschlag", json={**anfrage, "foerderprofil": {"gak": False, "stateAid": False}})
    assert erhalten.get("eu_ohne") == {"E"}
    erhalten.clear()
    client.post("/vorschlag", json={**anfrage, "foerderprofil": {"gak": True, "stateAid": False}})
    assert erhalten.get("eu_ohne") is None
