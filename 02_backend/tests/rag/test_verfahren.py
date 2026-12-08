"""Verfahrensfelder trennen (#35, BF-17: R-057, R-064, R-066). Ohne Qdrant und Modell."""
from types import SimpleNamespace

import pytest

import vorschlag

ANTRAG = "Anträge sind vollständig und formgebunden beim Landesamt einzureichen."
ENTSCHEIDUNG = "Die Anträge werden durch die Bewilligungsbehörde entschieden."
BEHOERDE = "Bewilligungsbehörde ist das Landesamt; Anträge sind dort einzureichen."
AUSZAHLUNGSANTRAG = "Die Auszahlungsanträge sind bis zum 31. Oktober einzureichen."
NACHWEIS = "Der Verwendungsnachweis ist bis zum 30. Juni einzureichen."
AUSWAHL = "Über vollständige Anträge wird nach Eingang entschieden."


@pytest.mark.parametrize("satz, erwartet", [
    (ANTRAG, True), (BEHOERDE, True), (AUSZAHLUNGSANTRAG, False), (NACHWEIS, False),
    ("Der Antrag auf Förderung ist beim Landesamt einzureichen.", True),
    ("Die Mittel sind zur Verfügung zu stellen.", False),
])
def test_antragssatz(satz, erwartet):
    assert vorschlag._ist_antragssatz(satz) is erwartet


def _b(i, text, feld, gefiltert=True):
    return {"fundstelle": i, "kurz": text, "roh": text, "gefiltert": gefiltert, "indizes": [0],
            "feld": feld, "feld_label": feld, "punkt": SimpleNamespace(payload={"quelle": i, "parent_id": i})}


F = [{"id": "authority", "label": "Bewilligungsbehörde"},
     {"id": "applicationProcedure", "label": "Antragsverfahren"},
     {"id": "payment", "label": "Anforderungs- und Auszahlungsverfahren"}]


def _nach_feld(bloecke):
    return {f["id"]: [b["fundstelle"] for b in bloecke if b["feld"] == f["id"]] for f in F}


def test_antragssatz_wandert_zum_antragsverfahren_nach_rang():
    bloecke = [_b("a1", "Bewilligungsbehörde ist das Ministerium.", "authority"),
               _b("a2", ANTRAG, "authority"),
               _b("p1", "Das Antragsverfahren ist zweistufig.", "applicationProcedure"),
               _b("p2", "Anträge sind schriftlich zu stellen.", "applicationProcedure"),
               _b("p3", "Ein Antragsformular steht bereit.", "applicationProcedure"),
               _b("z1", "Die Zuwendung wird auf Anforderung ausgezahlt.", "payment")]
    raus = _nach_feld(vorschlag._verfahren_trennen(bloecke, F))
    assert raus["authority"] == ["a1"]
    # Nach Rang einsortiert, hinter die eigene Stelle gleichen Rangs (Platz 2 → Platz 3).
    assert raus["applicationProcedure"][:3] == ["p1", "p2", "a2"]
    assert raus["payment"] == ["z1"]


def test_vorbildstelle_wird_nicht_verdraengt():
    v = _b("v1", "Das Antragsverfahren ist zweistufig.", "applicationProcedure")
    v["vorbild"] = True
    bloecke = [_b("a1", ANTRAG, "authority"), v]
    raus = vorschlag._verfahren_trennen(bloecke, F)
    assert [b["fundstelle"] for b in raus if b["feld"] == "applicationProcedure"] == ["v1", "a1"]


def test_gleiche_zitierform_anderer_block_ist_keine_dublette():
    a = _b("x", ANTRAG, "authority")
    p = _b("x", "Das Antragsverfahren ist zweistufig.", "applicationProcedure")
    p["punkt"] = SimpleNamespace(payload={"quelle": "x", "parent_id": "anderer"})
    raus = vorschlag._verfahren_trennen([a, p], F)
    assert len([b for b in raus if b["feld"] == "applicationProcedure"]) == 2


def test_anforderungen_im_plural_halten_nicht_bei_der_auszahlung():
    satz = "Die Anträge müssen den Anforderungen genügen und sind beim Landesamt einzureichen."
    raus = vorschlag._verfahren_trennen([_b("z", satz, "payment")], F)
    assert [(b["fundstelle"], b["feld"]) for b in raus] == [("z", "applicationProcedure")]


def test_entscheidungssatz_faellt_beim_antragsverfahren_weg():
    bloecke = [_b("p1", "Das Antragsverfahren ist zweistufig.", "applicationProcedure"),
               _b("p2", ENTSCHEIDUNG, "applicationProcedure")]
    assert _nach_feld(vorschlag._verfahren_trennen(bloecke, F))["applicationProcedure"] == ["p1"]


def test_antragssatz_bei_auszahlung_ohne_antragsfeld_faellt_weg():
    nur = [f for f in F if f["id"] != "applicationProcedure"]
    bloecke = [_b("z1", "Die Zuwendung wird auf Anforderung ausgezahlt.", "payment"),
               _b("z2", ANTRAG, "payment")]
    raus = vorschlag._verfahren_trennen(bloecke, nur)
    assert [b["fundstelle"] for b in raus] == ["z1"]


@pytest.mark.parametrize("feld, text", [
    ("authority", BEHOERDE),             # nennt die Behörde: bleibt
    ("payment", AUSZAHLUNGSANTRAG),      # Auszahlungsantrag: bleibt
    ("payment", NACHWEIS),               # Verwendungsnachweis: kein Antrag
    ("authority", AUSWAHL),              # Antragsauswahl: kein Antragssatz
])
def test_gegenprobe_bleibt_am_eigenen_feld(feld, text):
    raus = vorschlag._verfahren_trennen([_b("x", text, feld)], F)
    assert [(b["fundstelle"], b["feld"]) for b in raus] == [("x", feld)]


def test_gegenprobe_ungefilterter_block_bleibt():
    raus = vorschlag._verfahren_trennen([_b("x", ANTRAG, "authority", gefiltert=False)], F)
    assert [(b["fundstelle"], b["feld"]) for b in raus] == [("x", "authority")]


def test_gegenprobe_dublette_nur_einmal():
    bloecke = [_b("x", ANTRAG, "authority"), _b("x", ANTRAG, "applicationProcedure")]
    raus = vorschlag._verfahren_trennen(bloecke, F)
    assert [(b["fundstelle"], b["feld"]) for b in raus] == [("x", "applicationProcedure")]


def test_gegenprobe_andere_felder_unberuehrt():
    bloecke = [_b("x", ANTRAG, "selection"), _b("y", ENTSCHEIDUNG, "earlyStart")]
    assert vorschlag._verfahren_trennen(bloecke, F + [{"id": "selection"}, {"id": "earlyStart"}]) == bloecke


def test_kette_suche_je_feld_trennt_die_verfahren(monkeypatch):
    def p(i, text):
        return SimpleNamespace(id=i, payload={"quelle": i, "parent_id": i, "text": text, "art": "richtlinie"})
    treffer = {"Bewilligungsbehörde": [p("a1", "Bewilligungsbehörde ist das Ministerium."), p("a2", ANTRAG)],
               "Antragsverfahren": [p("p1", "Das Antragsverfahren ist zweistufig.")]}
    monkeypatch.setattr(vorschlag, "_teilanfragen", lambda f, *a: [f["label"]])
    monkeypatch.setattr(vorschlag, "hybrid_search", lambda t, top_k=None, rerank=None, **k: treffer.get(t, []))
    monkeypatch.setattr(vorschlag, "bloecke_bilden",
                        lambda hits: [{"roh": h.payload["text"], "fundstelle": h.id, "punkt": h} for h in hits])
    monkeypatch.setattr(vorschlag.satzfilter, "filtern",
                        lambda anliegen, b: ([{**x, "gefiltert": True, "indizes": [0]} for x in b], []))
    monkeypatch.setattr(vorschlag, "ist_belegsatz", lambda t: True)
    monkeypatch.setattr(vorschlag, "passt_zur_einheit", lambda *a: True)
    bloecke, _ = vorschlag.belege_je_feld(F[:2], "", 7)
    assert {b["fundstelle"]: b["feld"] for b in bloecke} == {
        "a1": "authority", "a2": "applicationProcedure", "p1": "applicationProcedure"}


def test_zaehler_zaehlt_weggefallene_als_verworfen(monkeypatch):
    def p(i, text):
        return SimpleNamespace(id=i, payload={"quelle": i, "parent_id": i, "text": text, "art": "richtlinie"})
    treffer = {"Antragsverfahren": [p("p1", "Das Antragsverfahren ist zweistufig."), p("p2", ENTSCHEIDUNG)]}
    monkeypatch.setattr(vorschlag, "_teilanfragen", lambda f, *a: [f["label"]])
    monkeypatch.setattr(vorschlag, "hybrid_search", lambda t, top_k=None, rerank=None, **k: treffer.get(t, []))
    monkeypatch.setattr(vorschlag, "bloecke_bilden",
                        lambda hits: [{"roh": h.payload["text"], "fundstelle": h.id, "punkt": h} for h in hits])
    monkeypatch.setattr(vorschlag.satzfilter, "filtern",
                        lambda anliegen, b: ([{**x, "gefiltert": True, "indizes": [0]} for x in b], []))
    monkeypatch.setattr(vorschlag, "ist_belegsatz", lambda t: True)
    monkeypatch.setattr(vorschlag, "passt_zur_einheit", lambda *a: True)
    z = {}
    bloecke, _ = vorschlag.belege_je_feld(F[1:2], "", 7, zaehler=z)
    assert [b["fundstelle"] for b in bloecke] == ["p1"]
    assert z["verworfen"] == 1
