"""Genanntes Vorbild erkennen (BF-14). Ohne Qdrant, Register mit erfundenen Namen."""
import vorbild

REG = {
    "bienen.pdf": {"datei": "bienen.pdf", "kurzname": "RL Bienenweide", "aliase": [],
                   "art": "richtlinie"},
    "obst.pdf": {"datei": "obst.pdf", "kurzname": "RL Streuobst 2024",
                 "aliase": ["Streuobstwiesenrichtlinie"], "art": "richtlinie"},
    "ebi.pdf": {"datei": "ebi.pdf", "kurzname": "EBI-RL", "aliase": [], "art": "richtlinie"},
    "anbest.pdf": {"datei": "anbest.pdf", "kurzname": "ANBest-Beispiel",
                   "aliase": ["Nebenbestimmungen Beispiel"], "art": "nebenbestimmungen"},
}


def erkannt(text):
    return set(vorbild.genannte_vorbilder(text, REG))


def test_kompositum_mit_richtlinie():
    assert erkannt("Bitte orientieren an der Bienenweiderichtlinie.") == {"bienen.pdf"}


def test_richtlinie_und_name_im_selben_satz():
    assert erkannt("Wie in der Richtlinie zur Förderung der Bienenweide") == {"bienen.pdf"}


def test_kurzname_woertlich_ohne_jahr():
    assert erkannt("nach RL Streuobst bitte") == {"obst.pdf"}


def test_alias_woertlich():
    assert erkannt("so wie die streuobstwiesenrichtlinie") == {"obst.pdf"}


def test_kuerzel_als_ganzes_wort():
    assert erkannt("Übernehmen Sie das aus der EBI-RL.") == {"ebi.pdf"}


def test_gegenprobe_name_ohne_richtlinie():
    assert erkannt("Es geht um eine Bienenweide am Ortsrand.") == set()


def test_gegenprobe_eigene_richtlinie_beschrieben():
    # Ohne Bezugswort beschreibt der Satz den eigenen Entwurf, nicht ein Vorbild.
    assert erkannt("Die Richtlinie soll die Bienenweide fördern.") == set()


def test_gegenprobe_nach_dieser_richtlinie():
    # „nach dieser Richtlinie“ meint den eigenen Entwurf, nicht ein Vorbild.
    assert erkannt("Gefördert werden nach dieser Richtlinie Bienenweiden auf kommunalen Flächen.") == set()


def test_gegenprobe_neue_gleichnamige_richtlinie():
    assert erkannt("Wir schreiben eine neue Bienenweiderichtlinie.") == set()


def test_gegenprobe_neuer_alias_woertlich():
    assert erkannt("Wir schreiben eine neue Streuobstwiesenrichtlinie.") == set()


def test_bezugswort_nach():
    assert erkannt("Bitte nach der Richtlinie Bienenweide.") == {"bienen.pdf"}


def test_gegenprobe_name_und_richtlinie_in_verschiedenen_saetzen():
    assert erkannt("Es geht um eine Bienenweide. Die Richtlinie soll kurz sein.") == set()


def test_gegenprobe_kuerzel_im_wort():
    assert erkannt("Wie im Gebiet üblich, nach der Richtlinie des Landes.") == set()


def test_gegenprobe_keine_richtlinie_als_vorbild():
    assert erkannt("Es gelten die Nebenbestimmungen Beispiel, wie die Richtlinie sagt.") == set()


def test_gegenprobe_leerer_text_und_leeres_register():
    assert vorbild.genannte_vorbilder("", REG) == {}
    assert vorbild.genannte_vorbilder("Bienenweiderichtlinie", {}) == {}


def test_ergebnis_traegt_kurznamen():
    assert vorbild.genannte_vorbilder("wie die Bienenweiderichtlinie", REG) == {"bienen.pdf": "RL Bienenweide"}


# --- Suche im Vorbild ---------------------------------------------------------------------------
from types import SimpleNamespace

import pytest

import vorschlag


def _p(i, quelle, art="richtlinie"):
    return SimpleNamespace(id=i, payload={"quelle": quelle, "art": art, "parent_id": i, "text": i})


@pytest.fixture
def suche(monkeypatch):
    """Normale Suche liefert x1..x3; die Suche im Vorbild V liefert Muster, v1, v2."""
    aufrufe = []

    def hybrid(t, top_k=None, rerank=None, **k):
        aufrufe.append(k)
        if k.get("nur_quellen") == ["V"]:
            return [_p("m1", "Muster", "muster"), _p("v1", "V"), _p("v2", "V")]
        return [_p("x1", "X"), _p("x2", "Y"), _p("x3", "Z")]
    monkeypatch.setattr(vorschlag, "_teilanfragen", lambda *a: ["a"])
    monkeypatch.setattr(vorschlag, "hybrid_search", hybrid)
    monkeypatch.setattr(vorschlag, "bloecke_bilden", lambda hits: [{"roh": h.id, "punkt": h} for h in hits])
    monkeypatch.setattr(vorschlag.satzfilter, "filtern",
                        lambda anliegen, b: ([{**x, "gefiltert": False} for x in b], []))
    monkeypatch.setattr(vorschlag, "ist_belegsatz", lambda t: True)
    monkeypatch.setattr(vorschlag, "passt_zur_einheit", lambda *a: True)
    monkeypatch.setattr(vorschlag, "TREFFER_JE_FELD", 3)
    monkeypatch.setattr(vorschlag, "FILTERFELDER", "feld")
    return aufrufe


def test_je_feld_eine_vorbildstelle_vorn_bisherige_bleiben(suche):
    bloecke, _ = vorschlag.belege_je_feld([{"id": "requirements"}], "", 4, vorbild_quellen={"V"})
    assert [b["punkt"].id for b in bloecke] == ["v1", "x1", "x2", "x3"]
    assert [bool(b.get("vorbild")) for b in bloecke] == [True, False, False, False]


def test_je_feld_vorbildsuche_behaelt_bindung_und_holdout_ersetzt_profil(suche):
    vorschlag.belege_je_feld([{"id": "recipientDetails"}], "", 4, vorbild_quellen={"V"},
                             nur_baustein=4, nur_quellen=["A"], bevorzugte_quellen={"A"},
                             ohne_dateien=["H"])
    vorbildsuche = [k for k in suche if k.get("nur_quellen") == ["V"]]
    assert len(vorbildsuche) == 1
    k = vorbildsuche[0]
    assert k["nur_baustein"] == 4 and k["ohne_dateien"] == ["H"] and "bevorzugte_quellen" not in k


def test_je_feld_vorbild_schon_in_der_liste_nur_einmal(suche, monkeypatch):
    normal = [_p("v1", "V"), _p("x1", "X"), _p("x2", "Y")]
    monkeypatch.setattr(vorschlag, "hybrid_search",
                        lambda t, top_k=None, rerank=None, **k:
                        [_p("v1", "V")] if k.get("nur_quellen") == ["V"] else normal)
    bloecke, _ = vorschlag.belege_je_feld([{"id": "requirements"}], "", 4, vorbild_quellen={"V"})
    assert [b["punkt"].id for b in bloecke] == ["v1", "x1", "x2"]


def test_gegenprobe_je_feld_ohne_vorbild_unveraendert(suche):
    bloecke, _ = vorschlag.belege_je_feld([{"id": "requirements"}], "", 4)
    assert [b["punkt"].id for b in bloecke] == ["x1", "x2", "x3"]
    assert len(suche) == 1 and not any(b.get("vorbild") for b in bloecke)


def test_je_feld_vorbild_ohne_stelle_im_baustein(suche, monkeypatch):
    monkeypatch.setattr(vorschlag, "hybrid_search",
                        lambda t, top_k=None, rerank=None, **k:
                        [_p("m1", "Muster", "muster")] if k.get("nur_quellen") == ["V"]
                        else [_p("x1", "X")])
    bloecke, _ = vorschlag.belege_je_feld([{"id": "requirements"}], "", 4, vorbild_quellen={"V"})
    assert [b["punkt"].id for b in bloecke] == ["x1"]


def test_holen_eine_vorbildstelle_vorn(monkeypatch):
    aufrufe = []

    def such(text, top_k=None, **k):
        aufrufe.append(k)
        if k.get("nur_quellen") == ["V"]:
            return [_p("m1", "Muster", "muster"), _p("v1", "V"), _p("v2", "V")]
        return [_p("x1", "X"), _p("x2", "Y")]
    monkeypatch.setattr(vorschlag, "suche", such)
    monkeypatch.setattr(vorschlag, "bloecke_bilden", lambda hits: [{"roh": h.id, "punkt": h} for h in hits])
    monkeypatch.setattr(vorschlag.satzfilter, "filtern",
                        lambda anliegen, b: ([{**x, "gefiltert": False, "indizes": [0]} for x in b], []))
    bloecke, _ = vorschlag.belege_holen("x", 4, vorbild_quellen={"V"}, nur_baustein=4)
    assert [b["punkt"].id for b in bloecke][:3] == ["v1", "x1", "x2"]
    assert bloecke[0].get("vorbild") is True
    assert [k for k in aufrufe if k.get("nur_quellen") == ["V"]][0]["nur_baustein"] == 4


def test_gegenprobe_holen_ohne_vorbild_eine_suche(monkeypatch):
    aufrufe = []
    monkeypatch.setattr(vorschlag, "suche", lambda text, top_k=None, **k: aufrufe.append(k) or [_p("x1", "X")])
    monkeypatch.setattr(vorschlag, "bloecke_bilden", lambda hits: [{"roh": h.id, "punkt": h} for h in hits])
    monkeypatch.setattr(vorschlag.satzfilter, "filtern",
                        lambda anliegen, b: ([{**x, "gefiltert": False, "indizes": [0]} for x in b], []))
    vorschlag.belege_holen("x", 4)
    assert len(aufrufe) == 1


# --- Prompt und Nachweis ----------------------------------------------------------------------

class _Halt(Exception):
    pass


@pytest.fixture
def prompt(monkeypatch):
    """Hält `vorschlagen` am Prompt an und gibt dessen Bausteine zurück."""
    erhalten = {"suche": {}}

    def je_feld(felder, kontext, nr, **k):
        erhalten["suche"] = k
        v = bool(k.get("vorbild_quellen"))
        return ([{"fundstelle": "RL V, Nummer 4.1", "roh": "Satz.", "vorbild": v, "id": "0001",
                  "punkt": _p("v1", "V")}], [])
    monkeypatch.setattr(vorschlag, "belege_je_feld", je_feld)
    monkeypatch.setattr(vorschlag, "rahmen", lambda *a, **k: [])
    monkeypatch.setattr(vorschlag.profilfilter, "passende_quellen", lambda *a, **k: (set(), {}))
    monkeypatch.setattr(vorschlag.vorbild.adressierung, "register", lambda: {
        "V": {"datei": "V", "kurzname": "RL Bienenweide", "art": "richtlinie"}})

    def laden(name, **k):
        erhalten.update(k)
        raise _Halt
    monkeypatch.setattr(vorschlag.loader, "load", laden)
    return erhalten


def _rufen(**k):
    with pytest.raises(_Halt):
        vorschlag.vorschlagen(4, "Eingabe", [{"id": "requirements", "label": "Zuwendungsvoraussetzungen",
                                             "kind": "text"}], suchkontext="k", feldbindung=True, **k)


def test_genanntes_vorbild_im_prompt_gekennzeichnet(prompt):
    _rufen(abfrageart="vorschlagen", vorbildtext="Wie in der Bienenweiderichtlinie.")
    assert prompt["suche"]["vorbild_quellen"] == {"V"}
    assert "(von der Bearbeiterin genanntes Vorbild)" in prompt["belege"]
    assert "genanntes Vorbild" in prompt["belege_rolle"]


def test_gegenprobe_ohne_vorbild_prompt_wie_bisher(prompt):
    _rufen(abfrageart="vorschlagen")
    assert not prompt["suche"].get("vorbild_quellen")
    assert "genanntes Vorbild" not in prompt["belege"]
    assert prompt["belege_rolle"] == vorschlag._ROLLE_VORBILD


def test_gegenprobe_vorbild_nur_beim_vorschlagen(prompt):
    _rufen(abfrageart=None, vorbildtext="Wie in der Bienenweiderichtlinie.")
    assert not prompt["suche"].get("vorbild_quellen")


def test_vorbild_nachweis_nur_mit_gelieferter_stelle():
    namen = {"V": "RL Bienenweide", "W": "RL Streuobst"}
    bloecke = [{"punkt": _p("v1", "V"), "vorbild": True}, {"punkt": _p("x1", "X")}]
    assert vorschlag.vorbild_nachweis(bloecke, namen) == ["RL Bienenweide"]
    assert vorschlag.vorbild_nachweis([{"punkt": _p("x1", "X")}], namen) == []




def test_kette_dienst_bis_vorbildsuche(monkeypatch):
    from fastapi.testclient import TestClient
    import api
    erhalten = {}

    def belege(*a, **k):
        erhalten.update(k)
        raise RuntimeError("Halt nach der Übergabe")
    monkeypatch.setattr(vorschlag, "belege_je_feld", belege)
    monkeypatch.setattr(vorschlag.vorbild.adressierung, "register", lambda: {
        "V": {"datei": "V", "kurzname": "RL Bienenweide", "art": "richtlinie"}})
    anfrage = {"abschnitt_nr": 4, "eingabe": "", "suchkontext": "x", "abfrageart": "vorschlagen",
               "felder": [{"id": "requirements", "label": "Zuwendungsvoraussetzungen", "kind": "text"}]}
    client = TestClient(api.app)
    client.post("/vorschlag", json={**anfrage, "vorbildtext": "Wie die Bienenweiderichtlinie."})
    assert erhalten.get("vorbild_quellen") == {"V"}
    erhalten.clear()
    # Gegenprobe: Die Eingabe allein (bestätigte Werte anderer Abschnitte) macht kein Vorbild.
    client.post("/vorschlag", json={**anfrage, "eingabe": "Kumulierung: nicht mit der Bienenweiderichtlinie."})
    assert not erhalten.get("vorbild_quellen")


# --- Runde 2: gewählte Vergleichsrichtlinie, Kandidaten, Fundstelle je Feld --------------------

def test_kette_dienst_gewaehlte_vergleichsrichtlinie_ohne_text(monkeypatch):
    from fastapi.testclient import TestClient
    import api
    erhalten = {}

    def belege(*a, **k):
        erhalten.update(k)
        raise RuntimeError("Halt nach der Übergabe")
    monkeypatch.setattr(vorschlag, "belege_je_feld", belege)
    monkeypatch.setattr(vorschlag.vorbild.adressierung, "register", lambda: {
        "V": {"datei": "V", "kurzname": "RL Bienenweide", "art": "richtlinie"},
        "N": {"datei": "N", "kurzname": "ANBest-X", "art": "nebenbestimmungen"}})
    anfrage = {"abschnitt_nr": 4, "eingabe": "", "suchkontext": "x", "abfrageart": "vorschlagen",
               "felder": [{"id": "requirements", "label": "Zuwendungsvoraussetzungen", "kind": "text"}]}
    client = TestClient(api.app)
    client.post("/vorschlag", json={**anfrage, "vergleichsrichtlinie": "V"})
    assert erhalten.get("vorbild_quellen") == {"V"}
    erhalten.clear()
    # Gegenprobe: Nur Richtlinien aus dem Register, und nur beim Vorschlagen.
    client.post("/vorschlag", json={**anfrage, "vergleichsrichtlinie": "N"})
    assert not erhalten.get("vorbild_quellen")
    erhalten.clear()
    client.post("/vorschlag", json={**anfrage, "abfrageart": None, "vergleichsrichtlinie": "V"})
    assert not erhalten.get("vorbild_quellen")


def test_gewaehlte_vergleichsrichtlinie_im_nachweis(prompt):
    _rufen(abfrageart="vorschlagen", vergleichsrichtlinie="V")
    assert prompt["suche"]["vorbild_quellen"] == {"V"}
    assert "genanntes Vorbild" in prompt["belege_rolle"]


def test_fundstelle_je_feld():
    b = lambda i, feld: {"fundstelle": i, "feld": feld, "punkt": _p(i, i)}  # noqa: E731
    bloecke = [b("v1", "requirements"), b("x1", "selectionCriteria")]
    assert vorschlag._erster_block(bloecke, "selectionCriteria")["fundstelle"] == "x1"
    # Mit Feldangaben, aber keine fürs Feld: keine Fundstelle statt der eines anderen Felds.
    assert vorschlag._erster_block(bloecke, "area") is None
    # Chat-Weg ohne Feldangaben: wie bisher der erste Block.
    ohne = [{"fundstelle": "y1", "punkt": _p("y1", "Y")}]
    assert vorschlag._erster_block(ohne, "area")["fundstelle"] == "y1"
    assert vorschlag._erster_block([], "area") is None


def test_kandidaten_nach_punkten_nur_richtlinien_ohne_eu_bei_landesentwurf(monkeypatch):
    reg = {q: {"datei": q, "kurzname": f"RL {q}", "art": "richtlinie"} for q in ("A", "B", "C", "E")}
    reg["G"] = {"datei": "G", "kurzname": "Gesetz", "art": "gesetz"}
    monkeypatch.setattr(vorbild.adressierung, "register", lambda: reg)
    monkeypatch.setattr(vorbild.profilfilter, "eu_quellen", lambda *a: {"E"})
    # B hat viele schwache Stücke, A wenige starke: gezählt werden die drei besten je Richtlinie.
    folge = ["E", "A", "G", "A", "B", "B", "B", "B", "B", "B", "C"]
    aufrufe = []
    monkeypatch.setattr(vorbild, "hybrid_search", lambda t, **k: aufrufe.append(k) or [_p(str(i), q) for i, q in enumerate(folge)])
    k = vorbild.aehnliche_richtlinien("Thema", {"gak": False})
    assert [x["datei"] for x in k] == ["A", "B", "C"]
    assert k[0]["kurzname"] == "RL A"
    assert aufrufe[0]["nur_arten"] == ["richtlinie"] and aufrufe[0]["rerank"] is False
    # Holdout: kein eigener Ausschluss, damit die Vorgabe der Suche greift.
    assert "ohne_dateien" not in aufrufe[0]
    # GAK-Entwurf: EU-kofinanzierte Richtlinien bleiben Kandidat.
    assert vorbild.aehnliche_richtlinien("Thema", {"gak": True})[0]["datei"] == "E"


def test_gegenprobe_kandidaten_ohne_thema():
    assert vorbild.aehnliche_richtlinien("  ") == []


def test_kandidaten_endpunkt(monkeypatch):
    from fastapi.testclient import TestClient
    import api
    monkeypatch.setattr(vorbild, "aehnliche_richtlinien",
                        lambda thema, foerderprofil=None: [{"datei": "A", "kurzname": "RL A", "punkte": 1.5}])
    r = TestClient(api.app).post("/aehnliche_richtlinien", json={"thema": "x", "foerderprofil": {"gak": False}})
    assert r.status_code == 200 and r.json() == [{"datei": "A", "kurzname": "RL A", "punkte": 1.5}]


def test_kurzname_fehlt_dateiname_statt_none():
    reg = {"x.pdf": {"datei": "x.pdf", "aliase": ["Bienenweiderichtlinie"], "art": "richtlinie"}}
    assert vorbild.genannte_vorbilder("wie die Bienenweiderichtlinie", reg) == {"x.pdf": "x.pdf"}


# --- #32: Erkennung im Text -------------------------------------------------------------------

def test_bindestrich_schreibung():
    assert erkannt("Bitte wie die Bienenweide-Richtlinie.") == {"bienen.pdf"}


@pytest.mark.parametrize("satz", [
    "Als Vorlage dient die Richtlinie zur Bienenweide.",
    "Vergleichbar mit der Richtlinie Bienenweide.",
    "Ähnlich wie die Richtlinie Bienenweide, bitte.",
])
def test_weitere_bezugswoerter(satz):
    assert erkannt(satz) == {"bienen.pdf"}


def test_abkuerzung_trennt_den_satz_nicht():
    assert erkannt("Wie in der Richtlinie Nr. 3 zur Bienenweide.") == {"bienen.pdf"}


def test_gegenprobe_kumulierung_aus_der():
    assert erkannt("Eine Förderung aus der Richtlinie Bienenweide ist ausgeschlossen.") == set()


def test_selbstbezug_streicht_nur_sich_selbst():
    # Der Selbstbezug fällt weg, die echte Nennung im selben Satz bleibt.
    assert erkannt("Wie in der Bienenweiderichtlinie gilt nach dieser Richtlinie ein Nachweis.") == {"bienen.pdf"}


def test_abkuerzungen_wie_in_shared():
    import re
    from pathlib import Path
    text = (Path(__file__).resolve().parents[3] / "01_frontend/packages/shared/src/index.ts").read_text(encoding="utf-8")
    block = text.split("const ABKUERZUNGEN = new Set([", 1)[1].split("])", 1)[0]
    assert set(re.findall(r'"(\w+)"', block)) == set(vorbild.ABKUERZUNGEN)


# --- #32: Fundstelle im Chat ohne Feldangaben ---------------------------------------------------

def test_chat_fundstelle_ueber_das_belegzitat():
    bloecke = [{"fundstelle": "v1", "roh": "Satz aus dem Vorbild.", "vorbild": True, "punkt": _p("v1", "V")},
               {"fundstelle": "x1", "roh": "Der Verein muss gemeinnützig anerkannt sein.", "punkt": _p("x1", "X")}]
    assert vorschlag._erster_block(bloecke, "requirements",
                                   "Der Verein muss gemeinnützig anerkannt sein.")["fundstelle"] == "x1"
    # Ohne Zitat oder mit Zitat aus keinem Block: wie bisher der erste.
    assert vorschlag._erster_block(bloecke, "requirements", None)["fundstelle"] == "v1"
    assert vorschlag._erster_block(bloecke, "requirements",
                                   "Ein Satz, der in keinem der beiden Blöcke steht.")["fundstelle"] == "v1"


# --- #32 Runde 1: Nähe des Namens zu „Richtlinie“, Bezugswort, Satzgrenzen ----------------------

def test_gegenprobe_eigenes_thema_nach_selbstbezug():
    assert erkannt("Diese Richtlinie zur Förderung der Bienenweide soll sich an der "
                   "Streuobstrichtlinie orientieren.") == {"obst.pdf"}


def test_gegenprobe_eigener_name_ohne_bezug():
    assert erkannt("Unsere Richtlinie heißt Streuobstwiesenrichtlinie.") == set()


# --- #32 Runde 2 ---------------------------------------------------------------------------------

@pytest.mark.parametrize("satz", [
    "Wir orientieren uns an der Richtlinie über die Gewährung von Zuwendungen zur Förderung der Bienenweide.",
    "Bitte die Bienenweiderichtlinie verwenden.",
    "Nimm die RL Bienenweide.",
    "Wie in der für die Bienenweide geltenden Richtlinie.",
    "Wie bei der Bienenweide-RL.",
])
def test_echte_nennungen(satz):
    assert erkannt(satz) == {"bienen.pdf"}


def test_gegenprobe_eigenes_thema_mit_die():
    assert erkannt("Die Richtlinie zur Bienenweide soll wie die Streuobstrichtlinie aussehen.") == {"obst.pdf"}


def test_gegenprobe_fenster_endet_am_komma():
    # Das Muster der Rückmeldung: Vorbild zu einem Thema, übertragen auf ein anderes.
    assert erkannt("Bitte wie die Streuobstrichtlinie, nur für die Bienenweide.") == {"obst.pdf"}


@pytest.mark.parametrize("satz", [
    "Die Richtlinie soll die Vorlage eines Bienenweideplans verlangen.",
    "Die Richtlinie soll beispielsweise Bienenweiden fördern.",
])
def test_gegenprobe_vorlage_und_beispiel_allein(satz):
    assert erkannt(satz) == set()


def test_gegenprobe_zwei_chatnachrichten_nach_abkuerzung():
    # Ohne Trennung am Zeilenumbruch stünde „Bienenweiden“ im Fenster hinter „Richtlinie“.
    assert erkannt("Bitte wie die Richtlinie usw.\n\nBienenweiden sind uns wichtig.") == set()


def test_datum_trennt_den_satz_nicht():
    assert erkannt("Wie in der Richtlinie vom 12. März 2019 zur Bienenweide.") == {"bienen.pdf"}


@pytest.mark.parametrize("satz", [
    "Bitte wie die Richtlinie Streuobst, für die Bienenweide.",
    "Bitte wie die Streuobstrichtlinie nur für die Bienenweide.",
])
def test_gegenprobe_fenster_endet_an_komma_und_nur(satz):
    assert erkannt(satz) == {"obst.pdf"}
