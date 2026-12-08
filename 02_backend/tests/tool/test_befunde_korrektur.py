"""Prüffälle zu BF-07: Korrektur nach „Korrigieren“ (Issue #6).

Das Modell ist nachgestellt. Geprüft wird, was fest ist: dass die Korrektur samt alten
Vorschlägen ankommt und dass nur gültige Anweisungen herauskommen. Ob das Modell richtig
deutet, wird auf dem Cluster gemessen.
"""
import json

import korrektur

VORSCHLAEGE = [
    {"feld": "gebiet", "label": "Gebietskulisse", "wert": "Land Brandenburg"},
    {"feld": "kriterien", "label": "Auswahlkriterien", "wert": "Reihenfolge des Eingangs"},
]
FELDER = [{"feld": "recipients", "label": "Zuwendungsempfangende"}]


def mit_modell(monkeypatch, antwort):
    gesehen = []

    def chat(nachrichten, **_):
        gesehen.append(nachrichten[-1]["content"])
        return json.dumps(antwort)
    monkeypatch.setattr(korrektur, "chat", chat)
    return gesehen


def test_bf07_korrektur_und_alte_vorschlaege_gehen_ans_modell(monkeypatch):
    gesehen = mit_modell(monkeypatch, {"anweisungen": []})
    korrektur.deuten(VORSCHLAEGE, FELDER, "Gebiet passt, Kriterien hier raus.")
    assert "Land Brandenburg" in gesehen[0]
    assert "Kriterien hier raus" in gesehen[0]


def test_bf07_zwei_anweisungen_in_einer_nachricht(monkeypatch):
    mit_modell(monkeypatch, {"anweisungen": [
        {"feld": "gebiet", "aktion": "behalten"},
        {"feld": "kriterien", "aktion": "streichen"}]})
    a = korrektur.deuten(VORSCHLAEGE, FELDER, "Gebiet passt, Kriterien hier raus.")
    assert [x["aktion"] for x in a] == ["behalten", "streichen"]


def test_bf07_verschieben_in_bekanntes_feld():
    a = korrektur.anweisungen_pruefen(
        {"anweisungen": [{"feld": "kriterien", "aktion": "verschieben", "ziel": "recipients"}]},
        VORSCHLAEGE, FELDER)
    assert a[1] == {"feld": "kriterien", "aktion": "verschieben",
                    "wert": "Reihenfolge des Eingangs", "ziel": "recipients"}


def test_bf07_gegenprobe_unbekanntes_ziel_ist_unklar():
    a = korrektur.anweisungen_pruefen(
        {"anweisungen": [{"feld": "kriterien", "aktion": "verschieben", "ziel": "erfunden"}]},
        VORSCHLAEGE, FELDER)
    assert a[1]["aktion"] == "unklar"


def test_bf07_gegenprobe_ersetzen_ohne_wert_ist_unklar():
    a = korrektur.anweisungen_pruefen(
        {"anweisungen": [{"feld": "gebiet", "aktion": "ersetzen", "wert": ""}]},
        VORSCHLAEGE, FELDER)
    assert a[0]["aktion"] == "unklar"


def test_bf07_gegenprobe_kaputte_antwort_aendert_nichts(monkeypatch):
    monkeypatch.setattr(korrektur, "chat", lambda *a, **k: "kein JSON")
    a = korrektur.deuten(VORSCHLAEGE, FELDER, "irgendwas")
    assert [x["aktion"] for x in a] == ["unklar", "unklar"]


def test_bf07_unklare_korrektur_fuehrt_zur_nachfrage():
    a = korrektur.anweisungen_pruefen(
        {"anweisungen": [{"feld": "gebiet", "aktion": "nachfragen"}]}, VORSCHLAEGE, FELDER)
    assert a[0] == {"feld": "gebiet", "aktion": "nachfragen"}


# --- #17 Fund 4: Ergänzen zu einem Feld ohne Vorschlag --------------------------------------

def test_ergaenzen_zu_bekanntem_feld_wird_angenommen():
    a = korrektur.anweisungen_pruefen(
        {"anweisungen": [{"feld": "gebiet", "aktion": "behalten"},
                         {"aktion": "ergaenzen", "ziel": "recipients", "wert": "Vereine"}]},
        VORSCHLAEGE, FELDER)
    assert {"aktion": "ergaenzen", "ziel": "recipients", "wert": "Vereine"} in a


def test_gegenprobe_ergaenzen_ohne_wert_oder_mit_unbekanntem_ziel_faellt_weg():
    a = korrektur.anweisungen_pruefen(
        {"anweisungen": [{"aktion": "ergaenzen", "ziel": "erfunden", "wert": "x"},
                         {"aktion": "ergaenzen", "ziel": "recipients", "wert": ""}]},
        VORSCHLAEGE, FELDER)
    assert not any(x["aktion"] == "ergaenzen" for x in a)


def test_bf07_ausdrueckliches_behalten_bleibt_behalten():
    a = korrektur.anweisungen_pruefen(
        {"anweisungen": [{"feld": "gebiet", "aktion": "behalten"},
                         {"feld": "kriterien", "aktion": "behalten"}]}, VORSCHLAEGE, FELDER)
    assert [x["aktion"] for x in a] == ["behalten", "behalten"]
