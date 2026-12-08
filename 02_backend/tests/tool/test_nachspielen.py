"""Reine Funktionen des Nachspielers (#23), ohne Modell, Netz und echte Daten.

Alle Texte und Werte sind erfunden; nichts stammt aus Entwürfen oder Rückmeldungen.
"""
from pathlib import Path

import pytest

import nachspielen as n


@pytest.mark.parametrize("meldung, art", [
    ("„2 500 Euro“ steht nicht in Ihren Angaben: „Der Zuschuss …“", "fakt"),
    ("Diese Einschränkung steht nicht in Ihren Angaben: „Nur Vereine …“", "einschraenkung"),
    ("kein vollständiger Satz, vermutlich eine Zwischenüberschrift aus der Vorlage: „X.“",
     "fragment"),
    ("„LfU“ ist falsch ausgeschrieben: „Landesamt für Energie“. Richtig ist …", "behoerde"),
    ("authority: „Bewilligungsbehörde“ ist bestätigt, kommt im Text aber nicht vor", "fehlend"),
    ("bindung: „Frist“ ist bestätigt (5), steht aber nicht im Text", "fehlend"),
    ("nicht gefüllte Platzhalter: XX", "platzhalter"),
    ("Redaktionshinweis der Vorlage im Text: ggf.", "redaktion"),
    ("payment: Der Text nennt „Vorschuss“, gewählt wurde aber „Erstattung“", "verworfen"),
    ("legalBasis: Der Text bezeichnet sich als „Verwaltungsvorschrift“, nach …",
     "selbstbezeichnung"),
    ("Satz ohne Rückhalt in Musterbaustein oder Angabe (20 % Überlappung): 'X'", "rueckhalt_alt"),
    ("etwas ganz anderes", "sonst"),
])
def test_befundart(meldung, art):
    assert n.befundart(meldung) == art


def test_zaehlen_nach_art():
    assert n.zaehlen(["nicht gefüllte Platzhalter: XX", "nicht gefüllte Platzhalter: YY",
                      "etwas"]) == {"platzhalter": 2, "sonst": 1}


def test_ergebnispfad_muss_im_ignorierten_datenordner_liegen(tmp_path):
    assert n.sicherer_pfad(n.ERGEBNISSE / "lauf1") == (n.ERGEBNISSE / "lauf1").resolve()
    with pytest.raises(ValueError):
        n.sicherer_pfad(Path(n.BASE).parent / "01_frontend" / "apps" / "api" / "x")
    with pytest.raises(ValueError):
        n.sicherer_pfad(n.ERGEBNISSE / ".." / ".." / "src")


@pytest.mark.parametrize("ist, soll, art, gleich", [
    ("refund", "refund", "radio", True),
    (["a", "b"], ["b", "a"], "checkbox", True),
    (80, "80", "number", True),
    ("2027-03-31", "2027-03-31", "date", True),
    ("advance", "refund", "radio", False),
])
def test_wert_gleich(ist, soll, art, gleich):
    assert n.wert_gleich(ist, soll, art) is gleich


def test_wortueberdeckung():
    # Anteil der Wörter des Sollwerts (zweites Argument), die im Istwert stehen.
    assert n.wortueberdeckung("Kastration von Katzen", "Kastration freilebender Katzen") == 2 / 3
    assert n.wortueberdeckung("", "x") == 0.0


def test_abschnitt_leeren_entfernt_auch_unbestaetigte_werte():
    sections = {"5": {"fields": {
        "fundingRate": {"value": 80, "confirmedByUser": True},
        "maximum": {"value": 500, "confirmedByUser": False}}},
        "3": {"fields": {"recipients": {"value": ["a"], "confirmedByUser": True},
                         "recipientDetails": {"value": "x", "confirmedByUser": False}}}}
    geleert = n.abschnitt_leeren(sections, "5")
    assert geleert["5"] == {"fields": {}}
    # Andere Abschnitte: nur Bestätigtes bleibt, wie es die Bearbeiterin entschieden hat.
    assert geleert["3"]["fields"] == {"recipients": {"value": ["a"], "confirmedByUser": True}}


def test_feste_pruefung_auf_sauberem_text_ergibt_keinen_befund():
    entwurf = {"sections": {"7": {"fields": {
        "authority": {"value": "LELF", "confirmedByUser": True}}}}}
    text = ("Der Antrag wird in Papierform an das Landesamt für Ländliche Entwicklung, "
            "Landwirtschaft und Flurneuordnung (LELF) gerichtet.")
    assert n.pruefe_abschnitt(entwurf, 7, text) == []


def test_gegenprobe_feste_pruefung_findet_eingebauten_fehler():
    entwurf = {"sections": {"7": {"fields": {
        "authority": {"value": "LELF", "confirmedByUser": True}}}}}
    text = "Der Antrag wird an das Landesamt für Energie (LELF) gerichtet. Weitere Bestimmungen."
    arten = n.zaehlen(n.pruefe_abschnitt(entwurf, 7, text))
    assert arten.get("behoerde") == 1 and arten.get("fragment") == 1


def test_gegenprobe_entwurf_ohne_text_bricht_nicht_ab():
    assert n.fest_auswerten([{"id": "e1", "sections": {}}]) == []


def test_auswahlfeld_wird_ueber_seine_beschriftung_gesucht(monkeypatch):
    monkeypatch.setattr(n, "felddefinitionen", lambda: [
        {"abschnitt": 7, "id": "payment", "label": "Auszahlungsverfahren", "kind": "radio",
         "options": [{"value": "refund", "label": "Erstattungsprinzip"}]}])
    entwurf = {"sections": {"7": {"fields": {"payment": {"value": "refund", "confirmedByUser": True}}}}}
    text = "Die Auszahlung erfolgt nach dem Erstattungsprinzip gegen Nachweis der Ausgaben."
    assert n.zaehlen(n.pruefe_abschnitt(entwurf, 7, text)).get("fehlend") is None


def test_fundstellen_abgleich_in_drei_stufen():
    soll = {"datei": "RL Beispiel.pdf", "text": "Gefördert wird die Kastration von Katzen."}
    geliefert = [
        {"datei": "RL Beispiel.pdf", "text": "Anderer Satz derselben Datei.", "feld": "x"},
        {"datei": "RL Beispiel.pdf", "text": "Gefördert wird die Kastration von Katzen.", "feld": None},
    ]
    assert n.fundstellen_abgleich(soll, geliefert, "subject") == {
        "datei": 1, "datei_text": 2, "datei_text_feld": None, "feld_position": None}


def test_fall_entwurf_mit_und_ohne_chat():
    e = {"id": "alt", "title": "T", "profile": {"gak": False}, "chatVerlauf": ["eins", "zwei"],
         "richtlinientext": {"abschnitte": []},
         "sections": {"5": {"fields": {"fundingRate": {"value": 80, "confirmedByUser": True}}}}}
    mit = n.fall_entwurf(e, "5", mit_chat=True)
    ohne = n.fall_entwurf(e, "5", mit_chat=False)
    assert mit["id"] != "alt" and mit["sections"]["5"] == {"fields": {}}
    assert mit["chatVerlauf"] == ["eins", "zwei"] and ohne["chatVerlauf"] == []
    assert "richtlinientext" not in mit
    assert e["sections"]["5"]["fields"]  # das Original bleibt unverändert


def test_zahlenbericht_enthaelt_keine_texte():
    zeilen = [{"entwurf": "e1", "nr": 2, "lauf": 0, "arm": "mit_chat", "fundstellen": [],
               "felder": [{"feld": "subject", "vorgeschlagen": True, "gleich": False,
                           "ueberdeckung": 0.5, "gedeckt": True, "quelle_testerin": "user-chat"}]}]
    bs = [{"bs": "BS-06", "arm": "mit_chat", "feld": "inventory", "soll_datei": "RL Geheim.pdf",
           "abgleich": {"datei": 1, "datei_text": None, "datei_text_feld": None,
                        "feld_position": None}}]
    bericht = n.bericht_vorschlag(zeilen, bs)
    assert "BS-06" in bericht and "e1" not in bericht and "Geheim" not in bericht


# --- Nachbesserung nach Prüfrunde 1 ---------------------------------------------------------

import profilfilter


def test_profilfilter_laesst_sich_abschalten(monkeypatch):
    profile = {"RL A": {"finanzierungsart": ["share"], "auszahlung": ["refund"]}}
    entwurf = {"financingType": "share", "payment": "refund"}
    assert profilfilter.passende_quellen(entwurf, profile)[0] == {"RL A"}
    monkeypatch.setattr(profilfilter, "AKTIV", False)
    assert profilfilter.passende_quellen(entwurf, profile)[0] == set()


def test_fest_ueberspringt_veraltete_texte():
    e = {"id": "e1", "version": 5, "sections": {},
         "richtlinientext": {"ausVersion": 3, "abschnitte": [{"nr": 2, "text": "Ein Satz.", "befunde": []}]}}
    assert n.fest_auswerten([e]) == []


def test_fest_bricht_bei_abschnitt_ohne_nummer_nicht_ab():
    e = {"id": "e1", "version": 1, "sections": {},
         "richtlinientext": {"ausVersion": 1, "abschnitte": [{"nr": None, "text": "x"}]}}
    assert n.fest_auswerten([e]) == []


def test_zahlenbericht_ohne_dateinamen():
    bs = [{"bs": "BS-06", "arm": "mit_profil", "feld": "inventory", "soll_datei": "RL Geheim.pdf",
           "dateien_geliefert": 3, "abgleich": {"datei": None, "datei_text": None,
                                                "datei_text_feld": None, "feld_position": None}}]
    bericht = n.bericht_vorschlag([], bs)
    assert "BS-06" in bericht and "Geheim" not in bericht


def test_feldposition_zaehlt_nur_stellen_des_felds():
    soll = {"datei": "RL B.pdf", "text": "Gefördert wird die Kastration."}
    geliefert = [{"datei": "RL X.pdf", "text": "a", "feld": "andere"},
                 {"datei": "RL Y.pdf", "text": "b", "feld": "andere"},
                 {"datei": "RL B.pdf", "text": "Gefördert wird die Kastration.", "feld": "subject"}]
    assert n.fundstellen_abgleich(soll, geliefert, "subject")["feld_position"] == 1


def test_gegenprobe_andere_datei_gleicher_text_im_abgleich():
    soll = {"datei": "RL B.pdf", "text": "Gefördert wird die Kastration."}
    geliefert = [{"datei": "RL C.pdf", "text": "Gefördert wird die Kastration.", "feld": "subject"}]
    assert n.fundstellen_abgleich(soll, geliefert, "subject")["datei_text"] is None


def test_wert_gleich_beschriftung_datum_und_text_gegen_liste(monkeypatch):
    monkeypatch.setattr(n, "felddefinitionen", lambda: [
        {"abschnitt": 7, "id": "payment", "kind": "radio",
         "options": [{"value": "refund", "label": "Erstattungsprinzip"}]}])
    assert n.wert_gleich("Erstattungsprinzip", "refund", "radio", "payment")
    assert n.wert_gleich("31.03.2027", "2027-03-31", "date")
    assert not n.wert_gleich(["a"], "ab", "text")


def test_bestaetigte_stellen_nummer_ist_zeile():
    rueck = [{"entwurf": f"e{i}", "baustein": 7, "fundstelle": {"datei": f"d{i}"}} for i in range(1, 60)]
    bs = [{"id": "BS-99", "rueckmeldung": "R-052", "ort": "fundstelle", "feld": "x"}]
    assert n.bestaetigte_stellen(rueck, bs)[0]["entwurf"] == "e52"


def test_profilfelder_stimmen_mit_der_api_ueberein():
    quelle = (n.WURZEL / "01_frontend" / "apps" / "api" / "src" / "server.ts").read_text(encoding="utf-8")
    block = quelle[quelle.index("const PROFILFELDER = ["):]
    block = block[:block.index("]")]
    import re
    assert set(re.findall(r'"(\w+)"', block)) == n.PROFILFELDER


def test_port_belegt_wird_erkannt():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    try:
        assert n.port_belegt(s.getsockname()[1])
    finally:
        s.close()


# --- Prüfrunde 2 ------------------------------------------------------------------------------

def test_nicht_angefragte_felder_zaehlen_nicht_als_nicht_vorgeschlagen():
    f = {"arm": "mit_profil", "lauf": 0, "nr": "5", "quelle": "e1", "stellen": [],
         "angefragt": {"fundingRate"},
         "soll": {"fundingRate": {"value": 80, "confirmedByUser": True},
                  "fixedAmount": {"value": 500, "confirmedByUser": True}}}
    zeile, _ = n._fall_auswerten(f, {"proposals": [], "fundstellen": []})
    nach_feld = {x["feld"]: x for x in zeile["felder"]}
    assert nach_feld["fixedAmount"].get("nicht_angefragt") is True
    assert nach_feld["fundingRate"]["vorgeschlagen"] is False


def test_eingrenzung_zaehlt_passende_steckbriefe():
    profile = {"RL A": {"finanzierungsart": ["share"], "auszahlung": ["refund"]},
               "RL B": {"finanzierungsart": ["fixed"], "auszahlung": ["refund"]}}
    entwurf = {"sections": {"5": {"fields": {"financingType": {"value": "share", "confirmedByUser": True}}},
                            "7": {"fields": {"payment": {"value": "refund", "confirmedByUser": True}}}}}
    assert n.eingrenzung(entwurf, profile) == 1
    assert n.eingrenzung({"sections": {}}, profile) == 0


def test_text_gegen_liste_ist_ungleich():
    assert not n.wert_gleich(["ab"], "ab", "text")


def test_gegenprobe_aktueller_text_wird_ausgewertet():
    e = {"id": "e1", "version": 3, "sections": {},
         "richtlinientext": {"ausVersion": 3, "abschnitte": [
             {"nr": 2, "text": "Die Förderung erfolgt einmalig im Haushaltsjahr.", "befunde": []}]}}
    assert len(n.fest_auswerten([e])) == 1



# --- #10: Kriterien der Befunde und Arme ------------------------------------------------------

def test_befund_stellen_aus_kriterien():
    rueck = [None] * 70
    rueck[56] = {"entwurf": "e1", "baustein": 7, "feld": "authority", "fundstelle": {"datei": "d"}}
    befunde = [{"id": "BF-17", "fundstellen_kriterium": [
        {"rueckmeldung": "R-057", "nicht_bei": "authority", "bei": "applicationProcedure"}]}]
    s = n.befund_stellen(rueck, befunde)
    assert s == [{"bf": "BF-17", "r": "R-057", "entwurf": "e1", "nr": "7",
                  "nicht_bei": "authority", "bei": "applicationProcedure", "stelle": {"datei": "d"}}]


@pytest.mark.parametrize("falsch, richtig, bei, erfuellt", [
    (None, None, None, True), (4, None, None, True), (2, None, None, False),
    (None, 1, "applicationProcedure", True), (None, None, "applicationProcedure", False),
    (None, 4, "applicationProcedure", False),
])
def test_befund_erfuellt(falsch, richtig, bei, erfuellt):
    assert n.befund_erfuellt(falsch, richtig, bei) is erfuellt


def test_arme_setzen_nur_ihre_schalter():
    assert n.ARME["aus"][1] == {"PROFILFILTER": "aus", "EBENENFILTER": "aus", "FILTERFELDER": "alle"}
    assert n.ARME["feld_weich"][1] == {"PROFILFILTER": "weich", "EBENENFILTER": "aus",
                                       "FILTERFELDER": "feld"}
    assert n.ARME["ebenen"][1]["EBENENFILTER"] == "an"
    assert n.ARME["hart"][1]["PROFILFILTER"] == "hart"


def test_eu_anteil_der_ersten_drei_am_feld(monkeypatch):
    monkeypatch.setattr(n, "ordner_von", lambda datei: {"a.pdf": "09", "b.pdf": "11", "c.pdf": "08"}.get(datei))
    geliefert = [{"datei": "a.pdf", "feld": "auditRights"}, {"datei": "b.pdf", "feld": "auditRights"},
                 {"datei": "x.pdf", "feld": "other"}, {"datei": "c.pdf", "feld": "auditRights"},
                 {"datei": "a.pdf", "feld": "auditRights"}]
    # Nur der ELER-Ordner zählt — derselbe, den die Steckbriefe als EU-kofinanziert markieren.
    assert n.eu_anteil(geliefert, "auditRights") == (1, 3)


def test_bericht_zaehlt_vorschlaege_je_feld():
    zeilen = [{"arm": "a", "felder": [{"feld": "payment", "vorgeschlagen": True, "gleich": False},
                                      {"feld": "selection", "vorgeschlagen": False, "gleich": False}]},
              {"arm": "a", "felder": [{"feld": "payment", "vorgeschlagen": False, "gleich": False},
                                      {"feld": "selection", "nicht_angefragt": True}]}]
    text = n.bericht_vorschlag(zeilen, [])
    assert "| a | payment | 1 von 2 |" in text
    assert "| a | selection | 0 von 1 |" in text


def test_empfaengersaetze_zaehlt_nur_gestrichene_saetze():
    """BF-12: Die Zahl im Bericht zählt Sätze, nicht die Feldnamen in Anführungszeichen."""
    hinweis = (" Aus „Zuwendungsvoraussetzungen“ weggelassen, weil schon in Baustein 3 geregelt: "
               "„Satz eins.“ „Satz zwei.“. Aus „Auswahl- und Wertungskriterien“ weggelassen, "
               "weil schon in Baustein 3 geregelt: „Satz drei.“.")
    assert n.empfaengersaetze(hinweis) == 3
    assert n.empfaengersaetze(None) == 0
    assert n.empfaengersaetze("Weggelassen, weil schon in einem anderen Abschnitt geregelt: X.") == 0


def test_abschnitte_begrenzen_die_faelle():
    entwurf = {"id": "e", "sections": {
        "3": {"fields": {"recipientDetails": {"value": "x", "confirmedByUser": True}}},
        "4": {"fields": {"requirements": {"value": "y", "confirmedByUser": True}}}}}
    alle = n._faelle([entwurf], [], "weich", 1, False)
    nur4 = n._faelle([entwurf], [], "weich", 1, False, abschnitte={4})
    assert {f["nr"] for f in alle} == {"3", "4"}
    assert {f["nr"] for f in nur4} == {"4"}


# --- BF-14: genanntes Vorbild -----------------------------------------------------------------

_REG = {"v.pdf": {"datei": "v.pdf", "kurzname": "RL Bienenweide", "art": "richtlinie"}}


def test_vorbild_zaehlt_stellen_und_felder_mit_vorbild_vorn(monkeypatch):
    monkeypatch.setattr(n.vorbild.adressierung, "register", lambda: _REG)
    f = {"arm": "weich", "lauf": 0, "nr": "4", "quelle": "e1", "stellen": [],
         "soll": {"requirements": {"value": "x", "confirmedByUser": True}},
         "entwurf": {"chatVerlauf": ["Bitte wie in der Bienenweiderichtlinie."]}}
    geliefert = [{"datei": "a.pdf", "feld": "requirements"}, {"datei": "b.pdf", "feld": "requirements"},
                 {"datei": "c.pdf", "feld": "requirements"}, {"datei": "/x/v.pdf", "feld": "requirements"},
                 {"datei": "v.pdf", "feld": "selectionCriteria"}]
    zeile, _ = n._fall_auswerten(f, {"proposals": [], "fundstellen": geliefert})
    # Am Feld requirements steht das Vorbild auf Platz 4, am anderen Feld auf Platz 1.
    assert zeile["vorbild"] == {"genannt": 1, "gewaehlt": 0, "stellen": 2, "felder_vorn": 1}


def test_gegenprobe_ohne_genanntes_vorbild_nichts_gezaehlt(monkeypatch):
    monkeypatch.setattr(n.vorbild.adressierung, "register", lambda: _REG)
    f = {"arm": "weich", "lauf": 0, "nr": "4", "quelle": "e1", "stellen": [], "soll": {},
         "entwurf": {"chatVerlauf": ["Eine Bienenweide am Ortsrand."]}}
    zeile, _ = n._fall_auswerten(f, {"proposals": [], "fundstellen": [{"datei": "v.pdf", "feld": "x"}]})
    assert zeile["vorbild"] == {"genannt": 0, "gewaehlt": 0, "stellen": 0, "felder_vorn": 0}


def test_bericht_nennt_vorbildzahlen():
    zeilen = [{"arm": "a", "felder": [], "vorbild": {"genannt": 1, "gewaehlt": 1, "stellen": 2, "felder_vorn": 1}},
              {"arm": "a", "felder": [], "vorbild": {"genannt": 0, "gewaehlt": 0, "stellen": 0, "felder_vorn": 0},
               "zirkel_vorbild": True}]
    text = n.bericht_vorschlag(zeilen, [])
    assert ("- Vorbild genannt: 1, gewählt: 1 Abschnitte, Stellen aus dem Vorbild (alle Felder): 2, Felder mit Vorbild "
            "auf Platz 1–3: 1, Vorbild = Datei einer gelobten Stelle: 1") in text


def test_gewaehlte_vergleichsrichtlinie_zaehlt(monkeypatch):
    monkeypatch.setattr(n.vorbild.adressierung, "register", lambda: _REG)
    entwurf = {"chatVerlauf": [], "vergleichsrichtlinie": {"datei": "v.pdf", "kurzname": "RL Bienenweide"}}
    z = n.vorbild_zahlen(entwurf, [{"datei": "v.pdf", "feld": "requirements"}])
    assert z == {"genannt": 0, "gewaehlt": 1, "stellen": 1, "felder_vorn": 1}


def test_themafelder_wie_in_shared():
    import re
    from pathlib import Path
    text = (Path(n.WURZEL) / "01_frontend/packages/shared/src/index.ts").read_text(encoding="utf-8")
    block = text.split("export const THEMAFELDER", 1)[1].split("];", 1)[0]
    assert re.findall(r'\["(\d+)", "(\w+)"\]', block) == list(n.THEMAFELDER)


def test_vergleichsthema_nur_bestaetigt():
    e = {"sections": {"0": {"fields": {"title": {"value": "Hunde", "confirmedByUser": True}}},
                      "1": {"fields": {"goal": {"value": "offen", "confirmedByUser": False},
                                       "purpose": {"value": "Tierschutz", "confirmedByUser": True}}}}}
    assert n.vergleichsthema(e) == "Hunde\nTierschutz"


def test_vorbild_erster_setzt_kandidat_und_ohne_schalter_keiner(monkeypatch):
    aufrufe = []
    monkeypatch.setattr(n.vorbild, "aehnliche_richtlinien",
                        lambda thema, profil=None: aufrufe.append(thema) or [{"datei": "k.pdf", "kurzname": "RL K", "punkte": 1}])
    entwurf = {"id": "e", "profile": {"gak": False}, "vergleichsrichtlinie": {"datei": "alt.pdf", "kurzname": "Alt"},
               "sections": {"0": {"fields": {"title": {"value": "Hunde", "confirmedByUser": True}}},
                            "4": {"fields": {"requirements": {"value": "y", "confirmedByUser": True}}}}}
    mit = n._faelle([entwurf], [], "feld_weich", 1, False, vorbild_erster=True)
    assert mit[0]["entwurf"]["vergleichsrichtlinie"] == {"datei": "k.pdf", "kurzname": "RL K"}
    assert aufrufe and "Hunde" in aufrufe[0]
    ohne = n._faelle([entwurf], [], "feld_weich", 1, False)
    assert all("vergleichsrichtlinie" not in f["entwurf"] for f in ohne)


def test_zirkel_wenn_vorbild_datei_einer_gelobten_stelle(monkeypatch):
    monkeypatch.setattr(n.vorbild, "aehnliche_richtlinien",
                        lambda thema, profil=None: [{"datei": "k.pdf", "kurzname": "RL K", "punkte": 1}])
    entwurf = {"id": "e", "profile": {}, "sections": {
        "0": {"fields": {"title": {"value": "Hunde", "confirmedByUser": True}}},
        "4": {"fields": {"requirements": {"value": "y", "confirmedByUser": True}}}}}
    gelobt = [{"bs": "BS-1", "entwurf": "e", "nr": "4", "feld": "requirements", "stelle": {"datei": "/x/k.pdf"}}]
    f = n._faelle([entwurf], gelobt, "feld_weich", 1, False, vorbild_erster=True)
    assert f[0]["zirkel_vorbild"] is True


# --- #32: Nähe des Werts zum Vorbild ----------------------------------------------------------

def test_vorschlagsfelder_wie_in_shared():
    import re
    from pathlib import Path
    text = (Path(n.WURZEL) / "01_frontend/packages/shared/src/index.ts").read_text(encoding="utf-8")
    block = text.split("export const VORSCHLAGSFELDER", 1)[1].split("];", 1)[0]
    assert set(re.findall(r'"(\w+)"', block)) == set(n.VORSCHLAGSFELDER)


def test_unterscheidende_woerter_ohne_kandidat2_und_grund():
    # „Kastration" steht in beiden Kandidaten (Thema), „tierärztliche" nur im ersten,
    # „Hunde" kommt aus den Angaben — gezählt wird nur „tierärztliche".
    eigen = n._woerter("Kastration mit tierärztliche Praxis")
    fremd = n._woerter("Kastration und Wolfsschutz")
    grund = n._woerter("Hunde Praxis")
    assert n.unterscheidende("Hunde: Kastration mit tierärztliche Praxis", eigen, fremd, grund) == {"tierärztliche"}


def test_vorbildnaehe_je_vorschlagsfeld(monkeypatch):
    texte = {("k1.pdf", 4): "Nachweis tierärztlicher Vergütungen und Anzahl Maßnahmen",
             ("k2.pdf", 4): "Wolfsabwehr Zaunbau Maßnahmen"}
    monkeypatch.setattr(n, "baustein_text", lambda datei, nr: (texte.get((datei, nr), ""), 0))
    monkeypatch.setattr(n, "musterbaustein_text", lambda nr: "Zuwendungsempfänger Nachweis")
    f = {"nr": "4", "kandidaten": [{"datei": "k1.pdf"}, {"datei": "k2.pdf"}],
         "entwurf": {"chatVerlauf": ["Hunde kastrieren"], "sections": {
             "3": {"fields": {"recipientDetails": {"value": "Vereine mit Anzahl Mitglieder", "confirmedByUser": True}}}}}}
    vorschlaege = {"requirements": {"value": "Anzahl der Maßnahmen und tierärztlicher Vergütungen angeben"},
                   "area": {"value": "tierärztlicher Zaunbau"}}
    naehe = n.vorbildnaehe(f, vorschlaege)
    # „Maßnahmen" steht in beiden Kandidaten, „Nachweis" im Musterbaustein, „Anzahl" in einem
    # bestätigten Wert: alle drei zählen nicht.
    assert naehe == {"requirements": {"k1": 2, "k2": 0, "laenge": 5}}


def test_gegenprobe_ohne_kandidaten_keine_naehe():
    assert n.vorbildnaehe({"nr": "4", "entwurf": {}}, {"requirements": {"value": "x"}}) == {}


def test_naehe_schalter_setzt_kandidaten_nicht_in_den_entwurf(monkeypatch):
    profile = []
    monkeypatch.setattr(n.vorbild, "aehnliche_richtlinien",
                        lambda thema, profil=None: profile.append(profil) or
                        [{"datei": "k.pdf", "kurzname": "RL K", "punkte": 1},
                         {"datei": "w.pdf", "kurzname": "RL W", "punkte": 0.5}])
    entwurf = {"id": "e", "profile": {"gak": False, "stateAid": True}, "sections": {
        "0": {"fields": {"title": {"value": "Hunde", "confirmedByUser": True}}},
        "4": {"fields": {"requirements": {"value": "y", "confirmedByUser": True}}}}}
    f = n._faelle([entwurf], [], "feld_weich", 1, False, vorbild_naehe=True)
    assert [k["datei"] for k in f[0]["kandidaten"]] == ["k.pdf", "w.pdf"]
    assert "vergleichsrichtlinie" not in f[0]["entwurf"]
    assert profile[0] == {"gak": False, "stateAid": True}


def test_bericht_nennt_vorbildnaehe():
    zeilen = [{"arm": "a", "lauf": 0, "felder": [], "ohne_baustein": {"k.pdf": 2},
               "naehe": {"requirements": {"k1": 3, "k2": 1, "laenge": 8}}},
              {"arm": "a", "lauf": 1, "felder": [], "ohne_baustein": {"k.pdf": 2},
               "naehe": {"requirements": {"k1": 1, "k2": 1, "laenge": 6}}},
              {"arm": "a", "lauf": 0, "felder": [], "zirkel_vorbild": True,
               "naehe": {"requirements": {"k1": 9, "k2": 0, "laenge": 9}}}]
    text = n.bericht_vorschlag(zeilen, [])
    assert ("- Nähe zum Vorbild (nur dort stehende Wörter, Mittel je Vorschlag, ohne Zirkelfälle): "
            "Kandidat 1: 2.0, Kandidat 2: 1.0, Wertlänge 7.0, in 2 Vorschlägen") in text
    assert "  - Lauf 1: Kandidat 1: 3.0, Kandidat 2: 1.0, Wertlänge 8.0, in 1 Vorschlägen" in text
    assert "  - nur Zirkelfälle: Kandidat 1: 9.0" in text
    # Dieselbe Datei in zwei Zeilen zählt einmal.
    assert "  - Stücke ohne Baustein in den Kandidaten (je Datei einmal): 2" in text


def test_zirkel_auch_ohne_wahl(monkeypatch):
    # Beide Messläufe müssen dieselben Fälle als Zirkel ausweisen, sonst vergleichen sie
    # verschiedene Fallmengen.
    monkeypatch.setattr(n.vorbild, "aehnliche_richtlinien",
                        lambda thema, profil=None: [{"datei": "k.pdf", "kurzname": "RL K", "punkte": 1}])
    entwurf = {"id": "e", "profile": {}, "sections": {
        "0": {"fields": {"title": {"value": "Hunde", "confirmedByUser": True}}},
        "4": {"fields": {"requirements": {"value": "y", "confirmedByUser": True}}}}}
    gelobt = [{"bs": "BS-1", "entwurf": "e", "nr": "4", "feld": "requirements", "stelle": {"datei": "/x/k.pdf"}}]
    f = n._faelle([entwurf], gelobt, "feld_weich", 1, False, vorbild_naehe=True)
    assert f[0]["zirkel_vorbild"] is True and "vergleichsrichtlinie" not in f[0]["entwurf"]


# --- #25: Restpunkte der Code-Prüfung ---------------------------------------------------------

import json
import os
import signal
import socket
import subprocess
import sys

import eval_fundstellen


def _fall():
    return {"arm": "weich", "lauf": 0, "nr": "5", "quelle": "e1", "stellen": [],
            "entwurf": {"id": "k1"}, "soll": {"fundingRate": {"value": 80, "confirmedByUser": True}}}


@pytest.mark.parametrize("antwort", [
    None,                                                   # leere Antwort
    [],                                                     # kein Objekt
    {"proposals": [{"value": 80}], "fundstellen": []},     # Vorschlag ohne fieldId
    {"proposals": "x", "fundstellen": []},
    {"proposals": [], "fundstellen": ["kein Objekt"]},
])
def test_fehlerhafte_antwort_wird_je_fall_vermerkt(monkeypatch, antwort):
    monkeypatch.setattr(n, "_http", lambda *a, **k: antwort)
    zeile, bs = n.fall_ausfuehren(_fall(), "http://x")
    assert zeile["fehler"] and zeile["felder"] == [] and bs == []


def test_ungueltiges_json_wird_je_fall_vermerkt(monkeypatch):
    def kaputt(*a, **k):
        raise json.JSONDecodeError("x", "", 0)
    monkeypatch.setattr(n, "_http", kaputt)
    zeile, _ = n.fall_ausfuehren(_fall(), "http://x")
    assert zeile["fehler"].startswith("JSONDecodeError")


def test_gegenprobe_gueltige_antwort_ohne_fehler(monkeypatch):
    monkeypatch.setattr(n, "_http", lambda *a, **k: {
        "proposals": [{"fieldId": "fundingRate", "value": 80}], "fundstellen": []})
    zeile, _ = n.fall_ausfuehren(_fall(), "http://x")
    assert "fehler" not in zeile and zeile["felder"][0]["vorgeschlagen"] is True


def _zeile(arm, lauf, vorgeschlagen, fehler=False):
    z = {"arm": arm, "lauf": lauf, "felder": [{"feld": "payment", "vorgeschlagen": vorgeschlagen,
                                               "gleich": False}]}
    if fehler:
        z = {"arm": arm, "lauf": lauf, "felder": [], "fehler": "leere Antwort"}
    return z


def _bs(arm, lauf, platz):
    return {"bs": "BS-01", "arm": arm, "lauf": lauf, "feld": "payment",
            "abgleich": {"datei": 1, "datei_text": 1, "datei_text_feld": 1, "feld_position": platz}}


def test_streuung_je_lauf_im_bericht():
    zeilen = [_zeile("a", 0, True), _zeile("a", 1, False), _zeile("a", 1, True, fehler=True)]
    bs = [_bs("a", 0, 1), _bs("a", 1, 7)]
    text = n.bericht_vorschlag(zeilen, bs)
    assert ("- je Lauf: Lauf 1: vorgeschlagen 1 von 1, Bestätigungen am Feld (Platz 1–3) 1 von 1, "
            "Fehler 0; Lauf 2: vorgeschlagen 0 von 1, Bestätigungen am Feld (Platz 1–3) 0 von 1, "
            "Fehler 1") in text


def test_warnung_bei_armvergleich_mit_einem_lauf():
    text = n.bericht_vorschlag([_zeile("a", 0, True), _zeile("b", 0, False)], [])
    assert "mindestens 2 Läufe" in text


@pytest.mark.parametrize("zeilen", [
    [_zeile("a", 0, True)],                                                  # ein Arm
    [_zeile("a", 0, True), _zeile("a", 1, True), _zeile("b", 0, True), _zeile("b", 1, True)],
])
def test_gegenprobe_keine_warnung(zeilen):
    assert "mindestens 2 Läufe" not in n.bericht_vorschlag(zeilen, [])


def test_port_belegt_auch_ueber_ipv6():
    if not socket.has_ipv6:
        pytest.skip("kein IPv6")
    try:
        s = socket.socket(socket.AF_INET6)
        s.bind(("::1", 0))
    except OSError:
        pytest.skip("::1 nicht verfügbar")
    s.listen()
    try:
        assert n.port_belegt(s.getsockname()[1])
    finally:
        s.close()


def test_gegenprobe_freier_port_ist_nicht_belegt():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    assert not n.port_belegt(port)


def test_eval_fundstellen_bricht_ab_wenn_profilfilter_aus(monkeypatch):
    monkeypatch.setattr(profilfilter, "AKTIV", False)
    with pytest.raises(SystemExit):
        eval_fundstellen.arme_pruefen(["ohne", "profil"], profile={"RL A": {}})
    # Gegenprobe: ohne Profil-Arm darf es laufen.
    eval_fundstellen.arme_pruefen(["ohne", "abschnitt"], profile={"RL A": {}})


def test_eval_fundstellen_bricht_ab_ohne_steckbriefe(monkeypatch):
    monkeypatch.setattr(profilfilter, "AKTIV", True)
    with pytest.raises(SystemExit):
        eval_fundstellen.arme_pruefen(["beide"], profile={})
    eval_fundstellen.arme_pruefen(["beide"], profile={"RL A": {}})


def test_nachspieler_bricht_ab_ohne_steckbriefe(monkeypatch):
    monkeypatch.setattr(profilfilter, "AKTIV", True)
    monkeypatch.setattr(profilfilter, "laden", lambda *a, **k: {})
    with pytest.raises(SystemExit):
        n.vorschlag_auswerten([], [], [], n.ERGEBNISSE / "t", arme=("feld_weich",))
    assert n.vorschlag_auswerten([], [], [], n.ERGEBNISSE / "t", arme=("aus",)) == ([], [])


def test_warnung_wenn_ein_arm_nur_einen_lauf_hat():
    zeilen = [{"arm": "a", "lauf": 0, "felder": []}, {"arm": "a", "lauf": 1, "felder": []},
              {"arm": "b", "lauf": 0, "felder": []}]
    assert "Achtung: Arm-Vergleich" in n.bericht_vorschlag(zeilen, [])


def test_fieldid_falscher_art_ist_formfehler():
    assert n.antwort_fehler({"proposals": [{"fieldId": ["x"]}]}) == "Vorschlag ohne fieldId"
    assert n.antwort_fehler({"fundstellen": [{"datei": 3}]}) == "Fundstelle mit ungültiger Datei"
    assert n.antwort_fehler({"proposals": [{"fieldId": "x"}], "fundstellen": [{"datei": None}]}) is None


def test_nachspieler_bricht_ab_wenn_filter_im_elternprozess_aus(monkeypatch):
    monkeypatch.setattr(profilfilter, "AKTIV", False)
    with pytest.raises(SystemExit):
        n.vorschlag_auswerten([], [], [], n.ERGEBNISSE / "t", arme=("hart",))
    # Gegenprobe: ein Arm ohne Filter misst nichts Falsches.
    assert n.vorschlag_auswerten([], [], [], n.ERGEBNISSE / "t", arme=("aus",)) == ([], [])


def test_fest_zaehlt_uebersprungene_texte():
    e = [{"id": "alt", "version": 5, "sections": {},
          "richtlinientext": {"ausVersion": 3, "abschnitte": [{"nr": 2, "text": "Satz."},
                                                              {"nr": 3, "text": "Satz."}]}},
         {"id": "neu", "version": 1, "sections": {},
          "richtlinientext": {"ausVersion": 1, "abschnitte": [
              {"nr": None, "text": "x"}, {"nr": 0, "text": "Titel"}, {"nr": 4, "text": " "},
              {"nr": 2, "text": "Die Förderung erfolgt einmalig im Haushaltsjahr."}]}}]
    weg = {}
    zeilen = n.fest_auswerten(e, uebersprungen=weg)
    # Gegenprobe: der gültige Abschnitt ist ausgewertet und nicht mitgezählt.
    assert len(zeilen) == 1
    assert weg == {"veraltet": 2, "ohne Nummer": 1, "wörtlich": 1, "leer": 1}
    text = n.bericht_fest(zeilen, weg)
    assert "Übersprungen: veraltet 2, ohne Nummer 1, wörtlich 1, leer 1" in text


def test_rueckmeldungen_mit_leeren_zeilen_behalten_ihre_nummer(tmp_path):
    datei = tmp_path / "r.ndjson"
    datei.write_text('{"entwurf": "e1", "baustein": 2}\n\n{"entwurf": "e3", "baustein": 7, '
                     '"fundstelle": {"datei": "d"}}\n', encoding="utf-8")
    rueck = n.rueckmeldungen_lesen(datei)
    bs = [{"id": "BS-01", "rueckmeldung": "R-003", "ort": "fundstelle", "feld": "x"}]
    assert n.bestaetigte_stellen(rueck, bs)[0]["entwurf"] == "e3"
    bf = [{"id": "BF-01", "fundstellen_kriterium": [{"rueckmeldung": "R-003", "nicht_bei": "x"}]}]
    assert n.befund_stellen(rueck, bf)[0]["entwurf"] == "e3"


@pytest.mark.parametrize("wert, modus, aktiv", [
    ("false", "aus", False), ("aus", "aus", False), ("hart", "hart", True), (None, "weich", True)])
def test_profilfilter_liest_die_umgebung(wert, modus, aktiv):
    umgebung = {k: v for k, v in os.environ.items() if k != "PROFILFILTER"}
    # Ohne Wert leer setzen statt weglassen: sonst gälte eine lokale .env (load_dotenv überschreibt
    # gesetzte Variablen nicht).
    umgebung["PROFILFILTER"] = "" if wert is None else wert
    # Eigener Prozess: Der Modus wird beim Import gelesen; ein Reload hier verstellte ihn für
    # alle folgenden Tests.
    aus = subprocess.run([sys.executable, "-c", "import profilfilter as p; print(p.MODUS, p.AKTIV)"],
                         cwd=n.BASE + "/src", env=umgebung, capture_output=True, text=True, check=True)
    assert aus.stdout.split() == [modus, str(aktiv)]


def _ausgang(pruefen, quelle):
    # Skip und Fail selbst abfangen: Ein durchgereichtes Skip machte diesen Test grau statt rot.
    try:
        pruefen(quelle)
    except BaseException as e:  # noqa: BLE001
        return type(e)
    return None


def test_feldquelle_pflicht_macht_aus_skip_einen_fehler(monkeypatch, felder_aus_shared):
    monkeypatch.setenv("FELDQUELLE_PFLICHT", "shared")
    assert _ausgang(felder_aus_shared, "felder.json") is pytest.fail.Exception
    assert _ausgang(felder_aus_shared, "shared") is None
    monkeypatch.delenv("FELDQUELLE_PFLICHT")
    assert _ausgang(felder_aus_shared, "felder.json") is pytest.skip.Exception


def test_abbau_hinterlaesst_keinen_zombie(monkeypatch):
    monkeypatch.setattr(n.Prozess, "ABBAU_SEKUNDEN", 0.5)
    p = n.Prozess([], None, None, 0, "")
    p.prozess = subprocess.Popen(
        [sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN);"
                               "print('bereit', flush=True); time.sleep(60)"],
        stdout=subprocess.PIPE, text=True, start_new_session=True)
    try:
        p.prozess.stdout.readline()
        p.__exit__(None, None, None)
        assert p.prozess.returncode == -signal.SIGKILL
    finally:
        if p.prozess.poll() is None:
            p.prozess.kill()
            p.prozess.wait()
        p.prozess.stdout.close()


def test_fest_laeuft_ohne_rueckmeldungsdatei(monkeypatch, tmp_path):
    monkeypatch.setattr(n, "ERGEBNISSE", tmp_path / "ergebnisse")
    monkeypatch.setattr(n, "WURZEL", tmp_path)
    monkeypatch.setattr(n, "messpunkte", lambda: {"felder": "shared"})
    entwuerfe = tmp_path / "entwuerfe.json"
    entwuerfe.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["nachspielen.py", "fest", "--entwuerfe", str(entwuerfe),
                                      "--rueckmeldungen", str(tmp_path / "fehlt.ndjson")])
    n.main()
    assert (tmp_path / ".pruefung" / "nachspielen-fest.md").exists()
