"""Prüffälle zu Issue #8 (Richtlinientext), ohne Modell."""
import behoerden
import richtlinie

LELF = "Landesamt für Ländliche Entwicklung, Landwirtschaft und Flurneuordnung"
FELD = [{"id": "authority", "label": "Bewilligungsbehörde", "kind": "text"}]


def test_bf22_kuerzel_wird_in_den_angaben_ausgeschrieben():
    text = richtlinie._werte_text([{"feld": "authority", "wert": "LELF"}], FELD)
    assert f"{LELF} (LELF)" in text


def test_bf22_falsche_aufloesung_wird_gemeldet():
    befunde = behoerden.pruefe("Bewilligungsbehörde ist das Landesamt für Energie (LELF).")
    assert len(befunde) == 1 and LELF in befunde[0]


def test_bf22_gegenprobe_richtige_aufloesung_wird_nicht_gemeldet():
    assert behoerden.pruefe(f"Bewilligungsbehörde ist das {LELF} (LELF).") == []


def test_bf22_gegenprobe_schon_ausgeschrieben_wird_nicht_verdoppelt():
    assert behoerden.ausschreiben(f"{LELF} (LELF)") == f"{LELF} (LELF)"


def test_bf22_gegenprobe_kuerzel_im_wort_bleibt_unberuehrt():
    assert behoerden.ausschreiben("ILBERT") == "ILBERT"


def test_bf22_pruefung_laeuft_im_textwaechter_mit():
    befunde = richtlinie.pruefe_text(
        "Bewilligungsbehörde ist das Landesamt für Energie (LELF).", [],
        [{"feld": "authority", "wert": "LELF"}], FELD)
    assert any("falsch ausgeschrieben" in b for b in befunde)


def test_bf22_gegenprobe_ausgeschriebener_name_gilt_als_angabe():
    befunde = richtlinie.pruefe_text(
        f"Bewilligungsbehörde ist das {LELF} (LELF).", [],
        [{"feld": "authority", "wert": "LELF"}], FELD)
    assert not any("nicht in Ihren Angaben" in b or "falsch" in b for b in befunde)


# --- BF-23 / #14: welche Vorlage beim Richtlinientext ---------------------------------------

import musterbausteine
import pytest

LAND = {5: [{"nummer": "5.1", "text": "Land fünf"}], 7: [{"nummer": "7.1", "text": "Land sieben"}]}
GAK = {5: [{"nummer": "5.1", "text": "GAK fünf"}],
       7: [{"nummer": "7.1", "text": "Anträge vollständig, sonst Ablehnung"}]}


@pytest.fixture
def vorlagen(monkeypatch):
    monkeypatch.setattr(musterbausteine, "laden",
                        lambda pfad=musterbausteine.ZIEL: GAK if pfad == musterbausteine.ZIEL_GAK
                        else LAND)


def texte(bausteine):
    return [b["text"] for b in bausteine]


def test_bf23_land_bekommt_im_verfahren_die_eler_gak_saetze_dazu(vorlagen):
    r = richtlinie.satzrahmen({"profile": {"gak": False}}, 7)
    assert texte(r) == ["Land sieben", "Anträge vollständig, sonst Ablehnung"]
    assert r[1]["nummer"] == "ELER/GAK 7.1"


def test_bf23_gegenprobe_land_bleibt_ausserhalb_des_verfahrens_bei_der_landes_vorlage(vorlagen):
    assert texte(richtlinie.satzrahmen({"profile": {"gak": False}}, 5)) == ["Land fünf"]


def test_gak_nimmt_die_eler_gak_vorlage_in_allen_abschnitten(vorlagen):
    entwurf = {"profile": {"gak": True}}
    assert texte(richtlinie.satzrahmen(entwurf, 5)) == ["GAK fünf"]
    assert texte(richtlinie.satzrahmen(entwurf, 7)) == ["Anträge vollständig, sonst Ablehnung"]


def test_gegenprobe_ohne_eler_gak_datei_bleibt_es_bei_der_landes_vorlage(monkeypatch):
    monkeypatch.setattr(musterbausteine, "laden",
                        lambda pfad=musterbausteine.ZIEL: {} if pfad == musterbausteine.ZIEL_GAK
                        else LAND)
    assert texte(richtlinie.satzrahmen({"profile": {"gak": True}}, 5)) == ["Land fünf"]
    assert texte(richtlinie.satzrahmen({"profile": {"gak": False}}, 7)) == ["Land sieben"]


def test_gegenprobe_pruefmodus_und_vorschlaege_bleiben_bei_der_landes_vorlage(vorlagen):
    import vorschlag
    assert texte(vorschlag.rahmen(7)) == ["Land sieben"]


# BF-27: Betrag und Einheit stehen fest zusammen, nicht als zwei Angaben, die das Modell erst
# verbinden müsste. Der Gesamthöchstbetrag bleibt eine eigene Angabe.
FELDER_27 = [{"id": "maximum", "label": "Höchstbetrag in Euro", "kind": "number"},
             {"id": "maximumPerUnit", "label": "Höchstbetrag je Einheit in Euro", "kind": "number"},
             {"id": "maximumUnit", "label": "Einheit", "kind": "text"}]


def test_hoechstbetrag_je_einheit_steht_beim_betrag():
    text = richtlinie._werte_text([{"feld": "maximum", "wert": 20000},
                                   {"feld": "maximumPerUnit", "wert": 450},
                                   {"feld": "maximumUnit", "wert": "Hektar"}], FELDER_27)
    assert "- Höchstbetrag je Einheit in Euro: 450 je Hektar" in text
    assert "- Höchstbetrag in Euro: 20000" in text
    assert "- Einheit:" not in text


def test_gegenprobe_einheit_ohne_betrag_bleibt_eigene_angabe():
    text = richtlinie._werte_text([{"feld": "maximumUnit", "wert": "Hektar"}], FELDER_27)
    assert "- Einheit: Hektar" in text


# BF-25: Aufzählungen als Stichpunkte oder Fließtext, nach Wahl der Bearbeiterin.
LISTE = "Gefördert werden folgende Maßnahmen:\n- Kastration von Katern\n- Kastration von Katzen"


def test_fliesstext_meldet_stichpunkte():
    assert richtlinie.pruefe_aufzaehlung(LISTE, 2, "fliesstext")


def test_stichpunkte_in_aufzaehlungsabschnitten_erlaubt():
    assert richtlinie.pruefe_aufzaehlung(LISTE, 2, "stichpunkte") == []


def test_stichpunkte_ausserhalb_der_aufzaehlungsabschnitte_gemeldet():
    assert richtlinie.pruefe_aufzaehlung(LISTE, 7, "stichpunkte")


def test_gegenprobe_gedankenstrich_im_satz_ist_kein_stichpunkt():
    text = "Die Kosten – soweit belegt – werden erstattet."
    assert richtlinie.pruefe_aufzaehlung(text, 2, "fliesstext") == []


def test_aufzaehlungsregel_im_prompt():
    from pathlib import Path
    assert "„- “" in richtlinie.aufzaehlung_regel(5, "stichpunkte")
    assert "Keine Aufzählungszeichen" in richtlinie.aufzaehlung_regel(7, "stichpunkte")
    assert "Keine Aufzählungszeichen" in richtlinie.aufzaehlung_regel(5, "fliesstext")
    vorlage = open(Path(richtlinie.BASE) / "prompts" / "de" / "richtlinie_abschnitt.yaml",
                   encoding="utf-8").read()
    assert "{{ aufzaehlung }}" in vorlage


def test_bauen_reicht_die_wahl_weiter(monkeypatch):
    erhalten = []
    monkeypatch.setattr(richtlinie, "abschnitt_bauen",
                        lambda *a, **k: erhalten.append(k.get("aufzaehlung")) or ("", {}))
    richtlinie.bauen({}, abschnitte=[2], aufzaehlung="fliesstext")
    assert erhalten == ["fliesstext"]


def test_dienst_kennt_die_wahl():
    import api
    import pydantic
    assert api.RichtlinieAnfrage(entwurf={}).aufzaehlung == "stichpunkte"
    with pytest.raises(pydantic.ValidationError):
        api.RichtlinieAnfrage(entwurf={}, aufzaehlung="tabelle")


# BF-26: Jeder Festbetrag muss im Text stehen, nicht nur irgendeiner.
def test_jeder_festbetrag_muss_im_text_stehen():
    feld = {"id": "fixedAmount", "label": "Festbeträge je Fördergegenstand", "kind": "textarea"}
    werte = [{"feld": "fixedAmount", "wert": "Kastration Kater: 120 Euro\nKastration Katze: 180 Euro"}]
    nur_einer = "Für die Kastration eines Katers werden 120 Euro gewährt."
    beide = nur_einer + " Für die Kastration einer Katze werden 180 Euro gewährt."
    assert any("180" in b for b in richtlinie.pruefe_fehlende_werte(nur_einer, [feld], werte))
    assert richtlinie.pruefe_fehlende_werte(beide, [feld], werte) == []


def test_festbetrag_als_ganze_zahl_nicht_als_teil_einer_anderen():
    feld = {"id": "fixedAmount", "label": "Festbeträge je Fördergegenstand", "kind": "textarea"}
    werte = [{"feld": "fixedAmount", "wert": "Kater: 12 Euro\nKatze: 120 Euro"}]
    text = "Für die Kastration einer Katze werden 120 Euro gewährt."
    assert any("12" in b for b in richtlinie.pruefe_fehlende_werte(text, [feld], werte))


# Ein sauberer Abschnitt mit Stichpunkten darf durch ALLE Prüfungen zusammen keinen
# Befund ergeben, die neue Aufzählungsprüfung eingeschlossen.
def test_sauberer_abschnitt_5_mit_stichpunkten_ohne_befund():
    felder = [{"id": "fixedAmount", "label": "Festbeträge je Fördergegenstand", "kind": "textarea"}]
    werte = [{"feld": "fixedAmount", "wert": "Kastration Kater: 120 Euro\nKastration Katze: 180 Euro"}]
    text = ("Die Zuwendung wird als Festbetrag gewährt. Die Festbeträge betragen:\n"
            "- Kastration Kater: 120 Euro\n- Kastration Katze: 180 Euro")
    befunde = (richtlinie.pruefe_text(text, [], werte, felder)
               + richtlinie.pruefe_fehlende_werte(text, felder, werte)
               + richtlinie.pruefe_fragmente(text)
               + richtlinie.pruefe_aufzaehlung(text, 5, "stichpunkte"))
    assert befunde == []
