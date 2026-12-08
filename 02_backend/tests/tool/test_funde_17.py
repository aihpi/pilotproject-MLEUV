"""Prüffälle zu #17: Funde der Code-Prüfung zu #6, #8 und #14 (Backend)."""
import richtlinie

FAKT = "nicht in Ihren Angaben"
RAHMEN = [{"nummer": "7.1", "text": "Der Antrag ist innerhalb von 3 Monaten zu stellen."}]


def fakten(text, bausteine=(), werte=(), felder=None, weitere=None):
    return [b for b in richtlinie.pruefe_text(text, list(bausteine), list(werte), felder,
                                              weitere=weitere)
            if b.startswith("„") and FAKT in b]


# --- Fund 1: Quellen der Faktenprüfung -----------------------------------------------------

def test_normzitat_mit_fundstelle_ist_kein_fakt():
    text = ("Rechtsgrundlage sind die §§ 23 und 44 der LHO in der Fassung der Bekanntmachung "
            "vom 21. April 1999 (GVBl. I S. 106).")
    assert fakten(text) == []


def test_verweis_auf_nummern_ist_kein_fakt():
    assert fakten("Die Ausgaben nach Nummer 5.1 und 5.2 sind zuwendungsfähig.") == []


def test_fakt_aus_musterbaustein_gilt_als_gedeckt():
    assert fakten("Der Antrag ist innerhalb von 3 Monaten zu stellen.", RAHMEN) == []


def test_fakt_aus_anderem_abschnitt_gilt_als_gedeckt():
    weitere = [{"feld": "title", "wert": "Richtlinie des Ministeriums für Landwirtschaft, "
                                         "Umwelt und Klimaschutz über Tests"}]
    text = "Das Ministerium für Landwirtschaft, Umwelt und Klimaschutz gewährt Zuwendungen."
    assert fakten(text, weitere=weitere) == []


def test_betrag_mit_cent_und_tausenderpunkt_deckt_den_wert():
    werte = [{"feld": "betrag", "wert": 2500}]
    assert fakten("Der Zuschuss beträgt 2.500,00 Euro je Vorhaben.", werte=werte) == []


def test_gegenprobe_erfundener_betrag_wird_weiter_gemeldet():
    werte = [{"feld": "betrag", "wert": 2500}]
    befunde = fakten("Der Zuschuss beträgt höchstens 7 300 Euro je Vorhaben.", RAHMEN, werte)
    assert len(befunde) == 1 and "7 300 Euro" in befunde[0]


def test_gegenprobe_erfundene_frist_wird_weiter_gemeldet():
    befunde = fakten("Anträge sind bis zum 30. Juni 2028 zu stellen.", RAHMEN)
    assert len(befunde) == 1 and "30. Juni 2028" in befunde[0]


def test_gegenprobe_jahr_einer_verordnung_ist_kein_fakt_aber_ein_stichtag_schon():
    assert fakten("Es gilt die Verordnung (EU) 2021/2115 vom 2. Dezember 2021.") == []
    assert len(fakten("Die Maßnahme muss bis zum 2. Dezember 2021 abgeschlossen sein.")) == 1


def test_abschnitt_bauen_gibt_andere_abschnitte_als_quelle_mit(monkeypatch):
    gesehen = {}

    def pruefe_text(text, bausteine, werte, felder=None, weitere=None):
        gesehen["weitere"] = weitere
        return []
    monkeypatch.setattr(richtlinie, "pruefe_text", pruefe_text)
    monkeypatch.setattr(richtlinie, "chat",
                        lambda *a, **k: ('{"text": "Ein Satz.", "begruendungen": []}', "m"))
    monkeypatch.setattr(richtlinie, "satzrahmen", lambda *a, **k: [])
    entwurf = {"sections": {
        "0": {"fields": {"title": {"value": "Titel X", "confirmedByUser": True}}},
        "7": {"fields": {"authority": {"value": "LELF", "confirmedByUser": True}}}},
        "vermerk": [], "validation": {"issues": []}}
    richtlinie.abschnitt_bauen(entwurf, 7, titel="Verfahren")
    assert any(w["wert"] == "Titel X" for w in gesehen["weitere"])


# --- Allgemeiner Fix: sauberer Musterabschnitt ---------------------------------------------
#
# Ein realistischer, fehlerfreier Abschnitt. Jede Prüfung, deren Befunde ans Modell
# zurückgehen, muss darauf schweigen; sonst bessert die Nachbesserung Richtiges weg.

MUSTER_RAHMEN = [
    {"nummer": "7.1", "text": "Der Antrag wird in Papierform an die Bewilligungsbehörde gerichtet. "
                              "Lückenhafte oder zu spät gestellte Anträge kann die Behörde "
                              "nicht berücksichtigen."},
    {"nummer": "7.3", "text": "Der Verwendungsnachweis ist innerhalb von 3 Monaten nach Abschluss "
                              "des Vorhabens vorzulegen."},
]
MUSTER_FELDER = [
    {"id": "authority", "label": "Bewilligungsbehörde", "kind": "text"},
    {"id": "applicationDeadline", "label": "Antragsfrist", "kind": "date"},
    {"id": "payment", "label": "Anforderungs- und Auszahlungsverfahren", "kind": "radio",
     "options": [{"value": "advance", "label": "Vorschussprinzip"},
                 {"value": "refund", "label": "Erstattungsprinzip"}]},
]
MUSTER_WERTE = [{"feld": "authority", "wert": "LELF"},
                {"feld": "applicationDeadline", "wert": "2027-03-31"},
                {"feld": "payment", "wert": "refund"}]
MUSTER_WEITERE = [
    {"feld": "title", "wert": "Richtlinie des Ministeriums für Land- und Ernährungswirtschaft, "
                              "Umwelt und Verbraucherschutz über die Gewährung von Zuwendungen "
                              "zur Kastration freilebender Katzen"},
    {"feld": "fundingRate", "wert": 80},
]
MUSTER_TEXT = (
    "Für das Verfahren gelten die §§ 23 und 44 der Landeshaushaltsordnung (LHO) in der Fassung "
    "der Bekanntmachung vom 21. April 1999 (GVBl. I S. 106) und die Verwaltungsvorschriften "
    "hierzu.\n\n"
    "Der Antrag wird bis zum 31. März 2027 in Papierform an das Landesamt für Ländliche "
    "Entwicklung, Landwirtschaft und Flurneuordnung (LELF) gerichtet. Lückenhafte oder zu "
    "spät gestellte Anträge kann die Behörde nicht berücksichtigen.\n\n"
    "Die Auszahlung erfolgt im Erstattungsprinzip. Der Verwendungsnachweis ist innerhalb von "
    "3 Monaten nach Abschluss des Vorhabens vorzulegen. Abweichungen nach Nr. 4.1 und Nr. 4.2 "
    "der VV zu § 44 LHO bedürfen der Zustimmung des Ministeriums für Land- und "
    "Ernährungswirtschaft, Umwelt und Verbraucherschutz."
)


def alle_befunde(text):
    return (richtlinie.pruefe_text(text, MUSTER_RAHMEN, MUSTER_WERTE, MUSTER_FELDER,
                                   weitere=MUSTER_WEITERE)
            + richtlinie.pruefe_verworfene_optionen(text, MUSTER_FELDER, MUSTER_WERTE,
                                                    MUSTER_RAHMEN)
            + richtlinie.pruefe_fehlende_werte(text, MUSTER_FELDER, MUSTER_WERTE)
            + richtlinie.pruefe_selbstbezeichnung(text, MUSTER_WERTE)
            + richtlinie.pruefe_aufzaehlung(text, 7))


def test_sauberer_musterabschnitt_ergibt_keinen_befund():
    assert alle_befunde(MUSTER_TEXT) == []


def test_gegenprobe_musterabschnitt_mit_erfundenem_betrag_wird_gemeldet():
    text = MUSTER_TEXT + " Der Zuschuss beträgt höchstens 9 900 Euro."
    assert any("9 900 Euro" in b for b in alle_befunde(text))


# --- Fund 7: Behördenkürzel nur im Prompt ausschreiben -------------------------------------

import behoerden

ILB_FELD = [{"id": "authority", "label": "Bewilligungsbehörde", "kind": "text"}]


def test_woertlicher_abschnitt_bleibt_woertlich():
    entwurf = {"sections": {"9": {"fields": {"other": {"value": "Die ILB berät.",
                                                       "confirmedByUser": True}}}}}
    text, _ = richtlinie.abschnitt_bauen(entwurf, 9)
    assert text == "Die ILB berät."


def test_kuerzel_im_text_deckt_die_angabe():
    befunde = richtlinie.pruefe_fehlende_werte(
        "Bewilligungsbehörde ist das LELF.", ILB_FELD, [{"feld": "authority", "wert": "LELF"}])
    assert befunde == []


# --- Fund 9: Satzende nach Abkürzung und Ordnungszahl --------------------------------------

def teile(text):
    return [t.strip() for t in richtlinie._satzteile(text)]


def test_satzende_nach_nummer_vor_neuem_satz():
    assert len(teile("Das regelt Nummer 6. Die Bewilligungsbehörde entscheidet.")) == 2
    assert len(teile("Es gilt § 3 Abs. 1. Anträge sind schriftlich zu stellen.")) == 2


def test_gegenprobe_normverweis_und_datum_bleiben_ein_satz():
    assert len(teile("Es gilt Art. 1 Abs. 1 der Verordnung bis zum 31. Dezember 2029.")) == 1
    assert len(teile("Bekanntmachung (GVBl. I S. 106) Zuwendungen werden gewährt.")) == 1


def test_satzende_nach_usw():
    assert len(teile("Gefördert werden Hunde, Katzen usw. Die Förderung ist freiwillig.")) == 2


# --- Fund 10: Behördenprüfung ohne Fehlalarme ----------------------------------------------

def test_zusatz_vor_dem_kuerzel_ist_kein_fehler():
    assert behoerden.pruefe("Zuständig ist das Landesamt für Umwelt Brandenburg (LfU).") == []


def test_kuerzel_in_klammern_hinter_dem_kuerzel_ist_kein_fehler():
    assert behoerden.pruefe("Anträge gehen an die ILB (ILB).") == []


def test_kuerzel_mit_bindestrich_wird_nicht_ausgeschrieben():
    assert behoerden.ausschreiben("Die LfU-Stellungnahme liegt vor.") == "Die LfU-Stellungnahme liegt vor."


def test_gegenprobe_falscher_name_wird_weiter_gemeldet():
    assert len(behoerden.pruefe("Zuständig ist das Landesamt für Energie (LELF).")) == 1


# --- Fund 13: Einschränkung nur einmal je Satz melden --------------------------------------

def test_doppelter_satz_ergibt_einen_befund():
    satz = "Antragsberechtigt sind ausschließlich Vereine mit Sitz in Potsdam."
    befunde = [b for b in richtlinie.pruefe_text(f"{satz} {satz}", [], [], [])
               if "Einschränkung" in b]
    assert len(befunde) == 1


# --- Nachprüfung #17: Funde der zweiten Code-Prüfung ---------------------------------------

def fragmente(text):
    return [b for b in richtlinie.pruefe_fragmente(text) if "kein vollständiger Satz" in b]


def test_fehlende_behoerde_wird_gemeldet():
    befunde = richtlinie.pruefe_fehlende_werte(
        "Anträge sind schriftlich zu stellen.", ILB_FELD, [{"feld": "authority", "wert": "LELF"}])
    assert len(befunde) == 1


def test_gegenprobe_behoerde_als_kuerzel_oder_ausgeschrieben_deckt_die_angabe():
    werte = [{"feld": "authority", "wert": "LELF"}]
    assert richtlinie.pruefe_fehlende_werte("Zuständig ist das LELF.", ILB_FELD, werte) == []
    assert richtlinie.pruefe_fehlende_werte(
        "Zuständig ist das Landesamt für Ländliche Entwicklung, Landwirtschaft und "
        "Flurneuordnung.", ILB_FELD, werte) == []


def test_anderer_behoerdenname_mit_bekanntem_kuerzel_wird_gemeldet():
    assert len(behoerden.pruefe("Zuständig ist das Landesamt für Umwelt und Naturschutz (LfU).")) == 1


def test_ordnungszahl_vor_substantiv_beendet_keinen_satz():
    for satz in ("Die Auszahlung erfolgt im 2. Halbjahr.",
                 "Anträge sind bis zum Ende des 1. Quartals zu stellen.",
                 "Gefördert wird im Rahmen der 2. Säule der Gemeinsamen Agrarpolitik."):
        assert fragmente("Die Förderung wird jährlich gewährt. " + satz) == [], satz


def test_amtsblattzitate_bleiben_ein_satz_und_sind_keine_fakten():
    for satz in (
        "Es gilt die Verordnung (EU) Nr. 702/2014 (ABl. L 193 vom 1.7.2014, S. 1) in der "
        "jeweils geltenden Fassung.",
        "Es gilt die Verordnung (EU) 2023/2831 (ABl. L, 2023/2831, 15.12.2023) in der "
        "jeweils geltenden Fassung.",
        "Es gilt die Bekanntmachung vom 21. April 1999 (GVBl. I/99, [Nr. 08], S. 106) in der "
        "jeweils geltenden Fassung.",
        "Zuwendungen werden nach §§ 23, 44 ff. LHO gewährt und betragen höchstens 1,5 Mio. "
        "Euro je Vorhaben.",
    ):
        assert fragmente(satz) == [], satz
        assert fakten(satz, werte=[{"feld": "b", "wert": 1500000}]) == [], satz


def test_betraege_mit_nachkommastellen_decken_den_wert():
    assert fakten("Der Zuschuss beträgt 1.234,56 Euro.", werte=[{"feld": "b", "wert": 1234.56}]) == []
    assert fakten("Der Fördersatz beträgt 2,5 Prozent.", werte=[{"feld": "b", "wert": 2.5}]) == []


def test_gegenprobe_anderer_centbetrag_wird_gemeldet():
    assert len(fakten("Der Zuschuss beträgt 1.234,57 Euro.",
                      werte=[{"feld": "b", "wert": 1234.56}])) == 1


def test_zeitraum_im_normsatz_ist_kein_fassungsdatum():
    befunde = fakten("Nach § 44 LHO gefördert werden Vorhaben im Zeitraum vom 1. Januar 2027 "
                     "bis zum 31. Dezember 2028.")
    assert len(befunde) == 2


def test_aufzaehlung_ist_kein_fragment():
    text = ("Gefördert werden:\n1. die Kastration freilebender Katzen,\n"
            "2. die Kennzeichnung und Registrierung der Tiere.\n"
            "Zuwendungsempfangende sind:\na) eingetragene Tierschutzvereine;\nb) Kommunen.")
    assert fragmente(text) == []


def test_gegenprobe_ueberschrift_neben_aufzaehlung_wird_gemeldet():
    text = "Gefördert werden:\n1. die Kastration freilebender Katzen.\nWeitere Bestimmungen."
    assert any("Weitere Bestimmungen" in b for b in fragmente(text))


def test_gegenprobe_ja_nein_ohne_wort_im_text_ist_kein_befund():
    feld = [{"id": "inventory", "label": "Inventarisierungspflicht", "kind": "radio",
             "options": [{"value": "yes", "label": "Ja"}, {"value": "no", "label": "Nein"}]}]
    assert richtlinie.pruefe_fehlende_werte(
        "Die Gegenstände sind zu inventarisieren.", feld, [{"feld": "inventory", "wert": "yes"}]) == []


def test_de_minimis_formel_ist_kein_fakt_aber_ein_stichtag_schon():
    assert fakten("Es gilt die Verordnung (EU) Nr. 1407/2013 der Kommission vom 18. Dezember "
                  "2013 über die Anwendung der Artikel 107 und 108.") == []
    assert len(fakten("Die Richtlinie gilt vom 1. Januar 2027 an.")) == 1


def test_gegenprobe_falscher_millionenbetrag_wird_gemeldet():
    assert len(fakten("Der Zuschuss beträgt höchstens 2 Mio. Euro.",
                      werte=[{"feld": "b", "wert": 1500000}])) == 1


def test_gegenprobe_variantenmarker_und_nummerierte_ueberschrift_werden_gemeldet():
    text = ("Die Förderung erfolgt projektbezogen und einmalig im Haushaltsjahr.\n"
            "Erstattungsverfahren:\n5. Zuwendungsvoraussetzungen")
    befunde = fragmente(text)
    assert any("Erstattungsverfahren" in b for b in befunde)
    assert any("Zuwendungsvoraussetzungen" in b for b in befunde)


def test_gegenprobe_ueberschrift_hinter_listenpunkt_wird_gemeldet():
    text = ("Gefördert werden:\n1. die Kastration freilebender Katzen. Weitere Bestimmungen.")
    assert any("Weitere Bestimmungen" in b for b in fragmente(text))


def test_gegenprobe_genitiv_und_ilb_sind_kein_fehler():
    assert behoerden.pruefe("Zuständig ist die Stelle des Landesamtes für Umwelt (LfU).") == []
    assert behoerden.pruefe("Bewilligt wird durch die Investitionsbank des Landes "
                            "Brandenburg (ILB).") == []


# --- #19 -----------------------------------------------------------------------------------

def test_satzende_nach_mehrstelliger_gliederungsnummer():
    assert len(teile("Das regelt Nummer 5.1. Die Bewilligungsbehörde entscheidet.")) == 2


def test_gegenprobe_aufzaehlung_mit_grossgeschriebenem_listenanfang():
    text = ("Gefördert werden:\n1. Die Kastration freilebender Katzen,\n"
            "2. Die Kennzeichnung der Tiere.")
    assert fragmente(text) == []
    assert len(teile("1. Die Zuwendung wird als Zuschuss gewährt.")) == 1


def test_behoerde_im_genitiv_deckt_die_angabe():
    werte = [{"feld": "authority", "wert": "LfU"}]
    assert richtlinie.pruefe_fehlende_werte(
        "Die Bewilligung obliegt der Leitung des Landesamtes für Umwelt.", ILB_FELD, werte) == []


def test_aufzaehlung_mit_leerzeilen_ist_kein_fragment():
    text = ("Gefördert werden:\n\n1. die Kastration freilebender Katzen,\n\n"
            "2. die Kennzeichnung der Tiere.")
    assert fragmente(text) == []


def test_zusammengesetzte_normwoerter_haben_ein_fassungsdatum():
    for satz in ("Es gilt die Durchführungsverordnung (EU) 2022/2472 der Kommission vom "
                 "14. Dezember 2022.",
                 "Maßgeblich ist das Haushaltsgesetz vom 20. Dezember 2024.",
                 "Es gilt die Neufassung vom 3. Mai 2022."):
        assert fakten(satz) == [], satz


def test_gegenprobe_erfassung_ist_keine_norm():
    assert len(fakten("Die Erfassung vom 1. März 2027 an ist Pflicht.")) == 1


def test_tausend_und_mio_ohne_punkt_mit_faktor():
    assert fakten("Der Zuschuss beträgt 15 Tsd. Euro.", werte=[{"feld": "b", "wert": 15000}]) == []
    assert fakten("Der Zuschuss beträgt 2 Mio Euro.", werte=[{"feld": "b", "wert": 2000000}]) == []


def test_gegenprobe_nummerierte_ueberschrift_nach_abgeschlossener_liste():
    text = ("Gefördert werden:\n1. die Kastration freilebender Katzen,\n"
            "2. die Kennzeichnung der Tiere.\n\n3. Zuwendungsempfänger.")
    assert any("Zuwendungsempfänger" in b for b in fragmente(text))


def test_gegenprobe_tausendstel_ist_keine_einheit():
    assert len(fakten("Der Anteil beträgt 3 Tausendstel.", werte=[{"feld": "b", "wert": 3}])) == 0


def test_verfassung_hat_ein_fassungsdatum():
    assert fakten("Es gilt die Verfassung des Landes Brandenburg vom 20. August 1992.") == []


# --- #21: Restpunkte -------------------------------------------------------------------------

def test_landesverfassung_hat_ein_fassungsdatum():
    assert fakten("Maßgeblich ist die Landesverfassung vom 20. August 1992.") == []


def test_gegenprobe_datenerfassung_und_verfassung_mit_bis_bleiben_fakten():
    assert len(fakten("Die Datenerfassung vom 1. März 2027 an ist Pflicht.")) == 1
    # „vom … bis …“ ist ein Zeitraum, keine Fassung — auch direkt nach „Landesverfassung“.
    assert len(fakten("Gefördert wird nach der Landesverfassung vom 1. Januar 2027 bis "
                      "31. Dezember 2027.")) == 2


def test_liste_mit_punkten_und_leerzeilen_laeuft_weiter():
    # Kurze Punkte ohne Verb: nur sie würden ohne Listenzusammenhang als „kein Satz“ gemeldet.
    text = ("Gefördert werden folgende Maßnahmen:\n\n1. Kastration freilebender Katzen.\n\n"
            "2. Kennzeichnung der Tiere.\n\n3. Registrierung der Tiere.\n\n"
            "Die Zuwendung wird als Zuschuss gewährt.")
    assert fragmente(text) == []


def test_gegenprobe_kurze_ueberschrift_mit_naechster_nummer_wird_gemeldet():
    text = ("Gefördert werden folgende Maßnahmen:\n\n1. die Kastration freilebender Katzen.\n\n"
            "2. Sonstige Bestimmungen.\n\nDie Zuwendung wird als Zuschuss gewährt.")
    assert any("Sonstige Bestimmungen" in b for b in fragmente(text))


def test_gegenprobe_nummernsprung_und_neubeginn_beenden_die_liste():
    for weiter in ("5. Kennzeichnung der Tiere.", "1. Kennzeichnung der Tiere."):
        text = ("Gefördert werden folgende Maßnahmen:\n\n1. Kastration freilebender Katzen.\n\n"
                f"{weiter}\n\nDie Zuwendung wird als Zuschuss gewährt.")
        assert any("Kennzeichnung" in b for b in fragmente(text)), weiter


def test_verschachtelte_liste_zaehlt_ziffern_und_buchstaben_getrennt():
    text = ("Gefördert werden folgende Maßnahmen:\n1. Kastration von Katern und Katzen,\n"
            "a) im Stadtgebiet,\nb) im Umland.\n\n2. Kennzeichnung der Tiere.\n\n"
            "Die Zuwendung wird als Zuschuss gewährt.")
    assert fragmente(text) == []


def test_gegenprobe_ueberschrift_am_mustersatz_nach_leerzeile_wird_gemeldet():
    # Überschrift und Mustersatz in einer Zeile: gezählt wird nur der erste Satzteil.
    text = ("Gefördert werden folgende Maßnahmen:\n\n1. Kastration freilebender Katzen.\n\n"
            "2. Sonstige Bestimmungen. Die Zuwendung wird als Zuschuss gewährt.")
    assert any("Sonstige Bestimmungen" in b for b in fragmente(text))
