"""Schnitt nach Gliederungsnummern (#5). Ohne Qdrant und Modell."""
import pytest

import neu_schneiden as ns


def nummern(teile):
    return [n for n, _ in teile]


def test_drei_punkte_in_einem_stueck_werden_drei_teile():
    text = "- 5.1 Zuwendungsart: Projektförderung\n- 5.2 Finanzierungsart: Festbetrag\n- 5.3 Form: Zuschuss"
    teile = ns.schneiden(text, "5")
    assert nummern(teile) == ["5.1", "5.2", "5.3"]
    assert teile[1][1].startswith("- 5.2 Finanzierungsart")


def test_text_vor_der_ersten_nummer_behaelt_die_laufende():
    teile = ns.schneiden("noch zu 4.3 gehörig.\n- 4.4 Neuer Punkt", "4.3")
    assert nummern(teile) == [None, "4.4"]


@pytest.mark.parametrize("zeile", [
    "31.12.2025 tritt die Richtlinie außer Kraft.",
    "2.500 Euro sind die Untergrenze.",
    "2023 wurden die Mittel erhöht.",
    "- 44 LHO bleibt unberührt.",
])
def test_datum_betrag_jahr_am_zeilenanfang_schneiden_nicht(zeile):
    teile = ns.schneiden(f"- 8.1 Die Richtlinie gilt.\n{zeile}", "8")
    assert nummern(teile) == ["8.1"]


def test_innere_liste_schneidet_nicht():
    text = "- 7.2 Dem Antrag sind beizufügen:\n1. Kostenplan\n2. Lageplan\n3. Satzung"
    assert nummern(ns.schneiden(text, "7.1")) == ["7.2"]


def test_rueckwaerts_schneidet_nicht():
    assert nummern(ns.schneiden("- 6.1 Erstens\n- 5.4 verweist zurück", "5.9")) == ["6.1"]


def test_verweis_im_satz_schneidet_nicht():
    text = "- 3.1 Für Maßnahmen nach den Nummern 2.1, 2.3 und 2.5.1 gilt: Vereine."
    assert nummern(ns.schneiden(text, "3")) == ["3.1"]


@pytest.mark.parametrize("alt,neu,ok", [
    ("5.2", "5.3", True), ("5.2", "5.2.1", True), ("5.2.3", "5.3", True), ("5.9", "6", True),
    ("5.9", "6.1", True), ("5", "5.1", True), (None, "1", True), (None, "1.1", True),
    ("5.2", "5.4", True),     # eine Nummer übersprungen kommt vor (gestrichen)
    ("5.2", "5.9", False), ("5.2", "7.1", False), ("7.2", "1", False), ("5.2", "5.2", False),
    ("5.2", "5.2.3", False),
])
def test_fortsetzung(alt, neu, ok):
    assert ns.setzt_fort(alt, neu) is ok


def test_nichts_geht_verloren():
    text = "Vorlauf.\n\n- 5.1 A eins\n- 5.2 B zwei\nFortsetzung von B\n- 5.3 C drei"
    teile = ns.schneiden(text, "4.9")
    assert "\n".join(t for _, t in teile) == text


def test_eltern_je_nummer():
    teile = [("5.2", "a"), ("5.2", "b"), ("5.3", "c")]
    eltern = ns.eltern(teile, max_zeichen=1000)
    assert eltern[0] == eltern[1] != eltern[2]


def test_eltern_neu_an_der_grenze_statt_kappen():
    teile = [("5.2", "x" * 600), ("5.2", "y" * 600)]
    e = ns.eltern(teile, max_zeichen=1000)
    assert e[0] != e[1]


def test_elterntext_enthaelt_nur_die_eigene_nummer():
    teile = [("5.2", "- 5.2 zwei"), ("5.2", "weiter zwei"), ("5.3", "- 5.3 drei")]
    texte = ns.elterntexte(teile, max_zeichen=1000)
    assert "5.3" not in texte[0] and texte[0] == texte[1] == "- 5.2 zwei\nweiter zwei"


@pytest.mark.parametrize("ueberschrift,nummer,erwartet", [
    ("5. Art, Umfang und Höhe der Zuwendung", "5.3", "5. Art, Umfang und Höhe der Zuwendung"),
    ("5. Art, Umfang und Höhe der Zuwendung", "6.1", ""),
    ("Präambel", "1.1", "Präambel"),        # Überschrift ohne Nummer bleibt
    ("II  E 4 Förderverpflichtungen", "4.1", "II  E 4 Förderverpflichtungen"),
])
def test_ueberschrift_nur_wenn_sie_zur_nummer_passt(ueberschrift, nummer, erwartet):
    assert ns.ueberschrift_fuer(ueberschrift, nummer) == erwartet


def test_gegenprobe_baustein_folgt_der_nummer():
    import bausteine_schreiben as bs
    pl = {"art": "richtlinie", "nummer": "6.1",
          "abschnitt": ns.ueberschrift_fuer("5. Art, Umfang und Höhe der Zuwendung", "6.1")}
    assert bs.baustein_von(pl) == 6


def test_tabellenrest_wird_erkannt():
    assert ns.tabellenrest("D.1.4, 1 = Von der Förderung. D.1.4, 2 = Von der Förderung.")
    assert not ns.tabellenrest("Der Fördersatz beträgt 50 %. Gleichung: Ausgaben = Kosten minus Erlöse.")


def test_teile_eines_stuecks_ohne_struktur_bleiben_ganz():
    pl = {"art": "anbest", "text": "- 5.1 eins\n- 5.2 zwei", "nummer": "5"}
    assert ns.wird_geschnitten(pl, {"art": "anbest"}) is False
    assert ns.wird_geschnitten({**pl, "art": "richtlinie"}, {"art": "richtlinie"}) is True
    assert ns.wird_geschnitten({**pl, "art": "richtlinie"},
                               {"art": "richtlinie", "struktur_fehlt": True}) is False


def test_neuanfang_im_dokument_haengt_nicht():
    # Richtlinienteil B beginnt wieder bei 4.x; das Stück trägt diese Nummer schon aus
    # `adressierung`. Mit der laufenden Nummer (7) zuerst galt jeder Schnitt als rückwärts.
    stuecke = [
        {"art": "richtlinie", "abschnitt": "6 Sonstiges", "chunk_index": 0, "nummer": "6.9",
         "text": "- 6.9 Letzter Punkt\n- 7 Verfahren"},
        {"art": "richtlinie", "abschnitt": "Teil B", "chunk_index": 1, "nummer": "4.2",
         "text": "- 4.2 Erstens\n- 4.3 Zweitens"},
    ]
    payloads, _ = ns.dokument_teilen("rl.pdf", stuecke, {"art": "richtlinie"}, 1000)
    assert [pl.get("nummer") for pl in payloads] == ["6.9", "7", "4.2", "4.3"]


def _stueck(i, nummer, text, quelle="schnitt", **k):
    return {"art": "richtlinie", "abschnitt": "5. Art, Umfang", "chunk_index": i, "nummer": nummer,
            "nummer_quelle": quelle, "text": text, "quelle": "rl.pdf", "dokument": "RL X",
            "seiten": [3], "status": "aktuell", "rechtsebene": "Land", "zitierweise": "Nummer",
            "baustein": 5, "parent_id": "alt", "parent_text": "alt", **k}


def test_geerbte_quellnummer_haelt_den_schnitt_nicht_auf():
    stuecke = [_stueck(0, "5.1", "- 5.1 A\n- 5.2 B\n- 5.3 C"),
               _stueck(1, "5.1", "C geht weiter\n- 5.4 D", quelle="vererbt")]
    payloads, _ = ns.dokument_teilen("rl.pdf", stuecke, {"art": "richtlinie"}, 1000)
    assert [pl["nummer"] for pl in payloads] == ["5.1", "5.2", "5.3", "5.3", "5.4"]
    # Gegenprobe: das fortgesetzte 5.3 steht im selben Elternblock wie sein Anfang.
    assert payloads[2]["parent_id"] == payloads[3]["parent_id"]


def test_datum_als_quellnummer_wird_ignoriert():
    stuecke = [_stueck(0, "8.1", "- 8.1 Geltung"),
               _stueck(1, "31.12.2025", "31.12.2025 tritt sie außer Kraft.\n- 8.2 Weiter", quelle="text")]
    payloads, _ = ns.dokument_teilen("rl.pdf", stuecke, {"art": "richtlinie"}, 1000)
    assert [pl["nummer"] for pl in payloads] == ["8.1", "8.1", "8.2"]


def test_innere_liste_bis_zur_naechsten_hauptnummer():
    text = "- 4.2 Dem Antrag sind beizufügen:\n1. A\n2. B\n3. C\n4. D\n5. Nachweis"
    assert nummern(ns.schneiden(text, "4.1")) == ["4.2"]
    # Gegenprobe: ohne innere Liste ist „5 Art“ nach 4.2 ein echter Abschnitt.
    assert nummern(ns.schneiden("- 4.2 Letzter Punkt\n- 5 Art, Umfang", "4.1")) == ["4.2", "5"]


def test_stueck_mit_eigener_nummer_gilt_als_geschnitten():
    payloads, _ = ns.dokument_teilen("rl.pdf", [_stueck(0, "5.4", "- 5.4 Höhe")],
                                     {"art": "richtlinie"}, 1000)
    assert payloads[0]["nummer_quelle"] == "schnitt"


def test_ueberschrift_im_ganzen_pfad_geprueft():
    assert ns.ueberschrift_fuer("5. Art, Umfang > Zuwendungsfähige Ausgaben", "6.1") == ""
    assert ns.ueberschrift_fuer("Antragsverfahren", "8", quellnummer="7.1") == ""
    assert ns.ueberschrift_fuer("Antragsverfahren", "7.2", quellnummer="7.1") == "Antragsverfahren"


def test_dokument_vollstaendig_und_felder_erhalten():
    stuecke = [_stueck(0, "5.1", "- 5.1 A\n- 5.2 B"),
               _stueck(1, "5.2", "noch B\n- 5.3 C", quelle="vererbt")]
    payloads, _ = ns.dokument_teilen("rl.pdf", stuecke, {"art": "richtlinie"}, 1000)
    assert "\n".join(pl["text"] for pl in payloads) == "\n".join(s["text"] for s in stuecke)
    assert [pl["chunk_index"] for pl in payloads] == list(range(len(payloads)))
    for pl in payloads:
        assert (pl["dokument"], pl["art"], pl["seiten"], pl["status"], pl["zitierweise"]) == \
            ("RL X", "richtlinie", [3], "aktuell", "Nummer")
        assert "baustein" not in pl and pl["parent_id"] != "alt"


@pytest.mark.parametrize("pl_art,eintrag", [
    ("anbest", {"art": "anbest"}),
    ("richtlinie", {"art": "richtlinie", "struktur_fehlt": True}),
])
def test_ungeschnittene_dokumente_bleiben_wie_sie_sind(pl_art, eintrag):
    stuecke = [_stueck(0, "5.1", "- 5.1 A\n- 5.2 B", art=pl_art)]
    stuecke[0]["art"] = pl_art
    payloads, z = ns.dokument_teilen("x.pdf", stuecke, eintrag, 1000)
    assert payloads == stuecke and z["ungeschnitten"] == 1


def test_textlayer_dokument_bleibt_ungeschnitten():
    stuecke = [_stueck(0, "5.1", "- 5.1 A\n- 5.2 B", abschnitt="")]
    payloads, _ = ns.dokument_teilen("x.pdf", stuecke, {"art": "richtlinie"}, 1000)
    assert payloads == stuecke


def test_tabellenrest_im_dokument_verworfen_und_gezaehlt():
    stuecke = [_stueck(0, "5.4", "- 5.4 Höhe\n- 5.5 D.1.4, 1 = Von der Förderung. D.1.4, 2 = Ausgeschlossen.")]
    payloads, z = ns.dokument_teilen("rl.pdf", stuecke, {"art": "richtlinie"}, 1000)
    assert [pl["nummer"] for pl in payloads] == ["5.4"] and z["tabellenrest"] == 1


def test_einzelne_zelle_im_langen_satz_bleibt():
    satz = ("Die Höhe der Zuwendung richtet sich nach der Tabelle in Anlage 2, wobei für "
            "Milchrinder gilt: 1, GVE = 1,0. Für alle anderen Tiere gilt der Umrechnungsschlüssel.")
    assert not ns.tabellenrest(satz)
