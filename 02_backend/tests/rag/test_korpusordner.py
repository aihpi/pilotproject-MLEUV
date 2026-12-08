"""Ordner je Korpusdatei und Merkmal „EU-kofinanziert“ (#10). Ohne Qdrant."""
import yaml

import korpusordner
import korpusprofile


def test_ordner_von_und_doppelte_namen(tmp_path, monkeypatch):
    for ordner, datei in [("11 ELER", "a.pdf"), ("09 Land", "b.pdf"), ("01 X", "c.pdf"),
                          ("10 Y", "c.pdf")]:
        (tmp_path / ordner).mkdir(exist_ok=True)
        (tmp_path / ordner / datei).write_text("x")
    monkeypatch.setattr(korpusordner, "CORPUS_DIR", str(tmp_path))
    korpusordner._ordnerkarte.cache_clear()
    assert korpusordner.ordner_von("irgendwo/a.pdf") == "11"
    assert korpusordner.ordner_von("b.pdf") == "09"
    # Gleicher Name in zwei Ordnern: lieber keine Angabe als eine falsche.
    assert korpusordner.ordner_von("c.pdf") is None
    korpusordner._ordnerkarte.cache_clear()


def test_eu_markieren_nur_ordner_11(monkeypatch):
    monkeypatch.setattr(korpusprofile, "ordner_von", {"a": "11", "b": "10"}.get)
    profile = {"a": {"finanzierungsart": ["share"]}, "b": {"finanzierungsart": ["share"]}}
    korpusprofile.eu_markieren(profile)
    assert profile["a"] == {"finanzierungsart": ["share"], "eu_kofinanziert": True}
    assert profile["b"] == {"finanzierungsart": ["share"]}


def test_nur_eu_merkmal_laesst_uebrige_felder(tmp_path, monkeypatch):
    monkeypatch.setattr(korpusprofile, "ordner_von", {"a": "11"}.get)
    pfad = tmp_path / "p.yaml"
    vorher = {"a": {"auszahlung": ["refund"], "belege": {"auszahlung": "x"}}, "b": {"x": [1]}}
    pfad.write_text(yaml.safe_dump({"profile": vorher}))
    korpusprofile.eu_ergaenzen(str(pfad))
    nachher = yaml.safe_load(pfad.read_text())["profile"]
    assert nachher["a"] == {**vorher["a"], "eu_kofinanziert": True}
    assert nachher["b"] == vorher["b"]


def test_gegenprobe_merkmal_aendert_den_profilabgleich_nicht():
    import profilfilter
    entwurf = {"financingType": "share", "payment": "refund"}
    ohne = {"a": {"finanzierungsart": ["share"], "auszahlung": ["refund"]},
            "b": {"finanzierungsart": ["fixed"], "auszahlung": ["refund"]}}
    mit = {q: {**p, "eu_kofinanziert": True} for q, p in ohne.items()}
    assert profilfilter.passende_quellen(entwurf, ohne) == profilfilter.passende_quellen(entwurf, mit)
