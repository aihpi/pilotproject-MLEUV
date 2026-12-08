"""Zeilenlogik von musterbausteine.lesen, ohne PDF und ohne docling (Issue #14)."""
import musterbausteine as m


def lies(monkeypatch, zeilen):
    monkeypatch.setattr(m, "_wandler", lambda: type("W", (), {
        "convert": lambda self, pfad: type("E", (), {"document": None})()})())
    monkeypatch.setattr(m, "_zellen", lambda doc: iter(zeilen))
    return m.lesen("egal.pdf")


def test_abschnitt_ohne_unternummer_bekommt_eigenen_baustein(monkeypatch):
    eintraege, titel = lies(monkeypatch, [
        ("7. Verfahren", "7. Verfahren", "7. Verfahren"),
        ("7.1", "Anträge sind schriftlich zu stellen.", ""),
        ("8. Geltungsdauer", "8. Geltungsdauer", "8. Geltungsdauer"),
        ("", "Die Richtlinie tritt am Tag nach der Veröffentlichung in Kraft.", "Hinweis"),
    ])
    assert [(e["nummer"], e["baustein"]) for e in eintraege] == [("7.1", 7), ("8", 8)]
    assert "in Kraft" not in eintraege[0]["text"]
    assert titel[8][0] == "Geltungsdauer"


def test_gegenprobe_fortsetzung_innerhalb_eines_abschnitts_wird_angehaengt(monkeypatch):
    eintraege, _ = lies(monkeypatch, [
        ("7. Verfahren", "7. Verfahren", "7. Verfahren"),
        ("7.1", "Anträge sind", ""),
        ("", "schriftlich zu stellen.", ""),
    ])
    assert len(eintraege) == 1
    assert eintraege[0]["text"] == "Anträge sind schriftlich zu stellen."


def test_zeile_ohne_kopf_nach_position():
    assert m._nach_position(["7.1", "Text", "Hinweis"]) == ("7.1", "Text", "Hinweis")
    assert m._nach_position(["7.1", "Teil 1", "Teil 2", "Hinweis"]) == ("7.1", "Teil 1 Teil 2", "Hinweis")
    assert m._nach_position(["Fortsetzung", "Hinweis"]) == ("", "Fortsetzung", "Hinweis")
    assert m._nach_position(["Fortsetzung"]) == ("", "Fortsetzung", "")
