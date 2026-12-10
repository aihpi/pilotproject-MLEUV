"""Index-Übernahme (#14): Begrenzung je Dokument, Rohindex für das Einlesen. Ohne Qdrant und Modell."""
from types import SimpleNamespace

import pytest

import config
import retrieval


def p(quelle):
    return SimpleNamespace(payload={"quelle": quelle})


def quellen(punkte):
    return [x.payload["quelle"] for x in punkte]


def test_begrenzen_haelt_reihenfolge_und_laesst_andere_nachruecken():
    punkte = [p("A"), p("A"), p("A"), p("B"), p("A"), p("C")]
    assert quellen(retrieval.je_dokument_begrenzen(punkte, 2)) == ["A", "A", "B", "C"]


@pytest.mark.parametrize("n", [0, None])
def test_gegenprobe_ohne_begrenzung_unveraendert(n):
    punkte = [p("A"), p("A"), p("A")]
    assert retrieval.je_dokument_begrenzen(punkte, n) == punkte


@pytest.fixture
def suche_ohne_dienst(monkeypatch):
    """hybrid_search gegen ein festes Fusionsergebnis: 5× A, dann B und C."""
    antwort = [p("A")] * 5 + [p("B"), p("C")]
    client = SimpleNamespace(query_points=lambda **k: SimpleNamespace(points=list(antwort)))
    monkeypatch.setattr(retrieval, "_c", lambda: client)
    monkeypatch.setattr(retrieval, "embed", lambda t: [[0.0]])
    monkeypatch.setattr(retrieval, "sparse", lambda t: None)
    return antwort


def test_vorgabe_wird_beim_aufruf_aus_config_gelesen(suche_ohne_dienst, monkeypatch):
    monkeypatch.setattr(config, "TREFFER_JE_DOKUMENT", 2)
    assert quellen(retrieval.hybrid_search("x", top_k=4, rerank=False)) == ["A", "A", "B", "C"]
    monkeypatch.setattr(config, "TREFFER_JE_DOKUMENT", 0)
    assert quellen(retrieval.hybrid_search("x", top_k=4, rerank=False)) == ["A"] * 4


def test_ausdrueckliche_angabe_schlaegt_die_vorgabe(suche_ohne_dienst, monkeypatch):
    monkeypatch.setattr(config, "TREFFER_JE_DOKUMENT", 2)
    assert quellen(retrieval.hybrid_search("x", top_k=4, rerank=False, je_dokument=0)) == ["A"] * 4


def test_reranking_bekommt_die_begrenzte_liste(suche_ohne_dienst, monkeypatch):
    monkeypatch.setattr(config, "TREFFER_JE_DOKUMENT", 1)
    gesehen = {}

    def rerank(q, res, k):
        gesehen["quellen"] = quellen(res)
        return res[:k]
    monkeypatch.setattr(retrieval, "_llm_rerank", rerank)
    retrieval.hybrid_search("x", top_k=3, rerank=True)
    assert gesehen["quellen"] == ["A", "B", "C"]


def test_vorbildsuche_und_formular_sind_ausgenommen(monkeypatch):
    # Beide zählen bzw. führen selbst zusammen; eine Begrenzung je Teilsuche wäre dort wirkungslos
    # oder verschöbe die Rangpunkte.
    import vorbild
    import vorschlag
    aufrufe = []

    def suche(*a, **k):
        aufrufe.append(k.get("je_dokument", "fehlt"))
        return []
    monkeypatch.setattr(vorbild, "hybrid_search", suche)
    monkeypatch.setattr(vorschlag, "hybrid_search", suche)
    monkeypatch.setattr(vorbild.adressierung, "register", lambda: {})
    vorbild.aehnliche_richtlinien("Katzen")
    vorschlag.belege_je_feld([{"id": "goal", "label": "Förderziel"}], "", 1)
    assert aufrufe and all(a == 0 for a in aufrufe)


@pytest.mark.parametrize("modul", ["ingest", "adressen_schreiben"])
def test_einlesen_kennt_nur_den_rohindex(modul):
    # Quelltext statt Import: Ein zurückgeholtes `COLLECTION` in delete/upsert/set_payload
    # löschte bei RECREATE den Index des Werkzeugs, und ein Importtest bliebe grün.
    import ast, pathlib
    baum = ast.parse(pathlib.Path(f"src/{modul}.py").read_text(encoding="utf-8"))
    namen = {n.id for n in ast.walk(baum) if isinstance(n, ast.Name)}
    namen |= {a.name for n in ast.walk(baum) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert "COLLECTION" not in namen and "ROH_COLLECTION" in namen


def test_einlesen_bricht_ab_wenn_rohindex_der_index_des_werkzeugs_ist(monkeypatch):
    import ingest
    monkeypatch.setattr(config, "COLLECTION", "mleuv_durchstich")
    monkeypatch.setattr(config, "ROH_COLLECTION", "mleuv_durchstich")
    with pytest.raises(SystemExit):
        ingest.roh_pruefen()
    monkeypatch.setattr(config, "COLLECTION", "mleuv_gliederung")
    ingest.roh_pruefen()


def test_neu_schneiden_liest_per_vorgabe_den_rohindex():
    import neu_schneiden
    assert neu_schneiden.QUELLE_VORGABE == config.ROH_COLLECTION
