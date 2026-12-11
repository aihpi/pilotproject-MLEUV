"""Prüfung je Dokument (#22): Wurde ein Dokument richtig eingelesen? Ohne Qdrant."""
import dokument_pruefen as dp


def teile(n, nummer="5.1", baustein=None):
    return [{"text": "x" * 100, "nummer": nummer, "baustein": baustein} for _ in range(n)]


def ergebnis(befunde, name):
    return next(b for b in befunde if b["pruefung"] == name)


def test_gesundes_dokument_besteht():
    t = [p for b in range(1, 9) for p in [{"text": "x" * 100, "nummer": f"{b}.{i}", "baustein": b} for i in (1, 2)]]
    befunde = dp.bewerten(t, roh_zeichen=1700, art="richtlinie", name="RL Probe.pdf")
    assert all(b["ok"] for b in befunde)


def test_zu_wenig_text_faellt_auf():
    befunde = dp.bewerten(teile(5), roh_zeichen=1000, art="merkblatt", name="M.pdf")
    b = ergebnis(befunde, "Text")
    assert not b["ok"] and b["wert"] == "50 %"


def test_gegenprobe_docx_ohne_textlayer_wird_nicht_bewertet():
    befunde = dp.bewerten(teile(5), roh_zeichen=None, art="merkblatt", name="M.docx")
    assert ergebnis(befunde, "Text")["ok"] is None


def test_vererbte_nummer_zaehlt_nicht_als_erkannt():
    # Alle Teile tragen dieselbe (geerbte) Nummer: Die Gliederung wurde nicht erkannt.
    assert not ergebnis(dp.bewerten(teile(10), 1000, "richtlinie", "R.pdf"), "Gliederungsnummern")["ok"]


def test_grenzwerte_genau_erreicht_bestehen_knapp_darunter_nicht():
    def nummern(*n):
        return [{"text": "x" * 100, "nummer": x} for x in n]
    genau = nummern("1", "1", "1", "2") * 2           # 2 verschiedene je 8 Teile = 25
    darunter = nummern("1", "1", "1", "1", "2") * 2    # 2 je 10 Teile = 20
    assert ergebnis(dp.bewerten(genau, 800, "richtlinie", "R.pdf"), "Gliederungsnummern")["ok"]
    assert not ergebnis(dp.bewerten(darunter, 1000, "richtlinie", "R.pdf"), "Gliederungsnummern")["ok"]
    assert ergebnis(dp.bewerten(teile(7), 1000, "merkblatt", "M.pdf"), "Text")["ok"]        # 70 %
    assert not ergebnis(dp.bewerten(teile(6), 1000, "merkblatt", "M.pdf"), "Text")["ok"]    # 60 %


def test_richtlinie_mit_mehreren_fehlenden_bausteinen_faellt_auf():
    t = [p for b in (1, 2, 3, 8) for p in teile(1, f"{b}.1", b)]
    b = ergebnis(dp.bewerten(t, 400, "richtlinie", "R.pdf"), "Bausteine")
    assert not b["ok"] and "4, 5, 6, 7" in b["wert"]


def test_gegenprobe_ein_fehlender_baustein_ist_erlaubt():
    t = [p for b in range(1, 8) for p in teile(1, f"{b}.1", b)]
    assert ergebnis(dp.bewerten(t, 700, "richtlinie", "R.pdf"), "Bausteine")["ok"]


def test_aenderungsrichtlinie_und_andere_arten_ohne_bausteinpruefung():
    t = teile(3, "2.1", 2)
    for art, name in [("richtlinie", "Änderungsrichtlinie GewEnt vom 23.pdf"), ("nebenbestimmungen", "ANBest.pdf")]:
        assert ergebnis(dp.bewerten(t, 300, art, name), "Bausteine")["ok"] is None
    # Gegenprobe: eine Lesefassung „zur 1. Änderung“ ist eine ganze Richtlinie und wird geprüft.
    assert ergebnis(dp.bewerten(t, 300, "richtlinie", "Lesefassung zur 1. Änderung.pdf"), "Bausteine")["ok"] is False


def test_datei_nicht_im_datenordner_ist_ein_befund():
    b = ergebnis(dp.bewerten(teile(3), None, "richtlinie", "R.pdf", gefunden=False), "Text")
    assert b["ok"] is False and "nicht im Datenordner" in b["wert"]


def test_main_meldet_fehlenden_namen_und_endet_mit_1(monkeypatch, capsys):
    import sys
    from types import SimpleNamespace
    import adressierung, qdrant_client
    monkeypatch.setattr(qdrant_client, "QdrantClient", lambda **k: SimpleNamespace(
        scroll=lambda *a, **kw: ([SimpleNamespace(payload={"quelle": "A.pdf", "text": "x"})], None)))
    monkeypatch.setattr(adressierung, "register", lambda: {})
    monkeypatch.setattr(sys, "argv", ["dokument_pruefen.py", "Fehlt.pdf"])
    import pytest
    with pytest.raises(SystemExit) as e:
        dp.main()
    aus = capsys.readouterr().out
    assert e.value.code == 1 and "NICHT OK  Fehlt.pdf" in aus and "0 Teile" in aus


def test_name_aus_dem_finder_wird_gefunden():
    import unicodedata
    zerlegt = unicodedata.normalize("NFD", "Änderungsrichtlinie X.pdf")
    t = teile(3, "2.1", 2)
    assert ergebnis(dp.bewerten(t, 300, "richtlinie", zerlegt), "Bausteine")["ok"] is None


def test_nicht_im_index_ist_ein_fehler():
    befunde = dp.bewerten([], roh_zeichen=1000, art="richtlinie", name="R.pdf")
    assert not ergebnis(befunde, "Im Index")["ok"]
