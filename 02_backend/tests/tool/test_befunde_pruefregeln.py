"""Prüffälle zu den Befunden BF-01 bis BF-05 (Issue #6).

Je Befund der Fall aus der Rückmeldung und eine Gegenprobe, die zeigt, dass die Prüfung
dabei nicht stumpf wird. Die Sätze sind erfunden und bilden nur die Form der Fälle nach.
"""
import richtlinie

FRAGMENT = "kein vollständiger Satz"


def fragmente(text):
    return [b for b in richtlinie.pruefe_fragmente(text) if FRAGMENT in b]


# --- BF-01 Punkt nach Ordnungszahl oder Abkürzung -----------------------------------------

def test_bf01_datum_ist_kein_satzende():
    text = "Die Zuwendung wird als Zuschuss gewährt und gilt bis zum 31. Dezember 2029."
    assert fragmente(text) == []


def test_bf01_normverweis_ist_kein_satzende():
    text = ("Rechtsgrundlage ist Art. 1 Abs. 1 der Verordnung (EU) Nr. 1408/2013 in der "
            "jeweils geltenden Fassung.")
    assert fragmente(text) == []


def test_bf01_gegenprobe_ueberschrift_mit_punkt_wird_gemeldet():
    text = "Die Zuwendung wird als Zuschuss gewährt und gilt bis zum 31. Dezember 2029. Weitere Bestimmungen."
    assert any("Weitere Bestimmungen" in b for b in fragmente(text))


def test_bf01_gegenprobe_satzende_nach_jahreszahl_bleibt():
    text = ("Die Zuwendung wird als Zuschuss gewährt bis zum Jahr 2029. Danach "
            "Weiteres.")
    assert any("Danach Weiteres" in b for b in fragmente(text))


# --- BF-02 Steuerzeichen im Zitat ---------------------------------------------------------

def test_bf02_zitat_zeigt_schmales_leerzeichen_als_leerzeichen():
    text = "Die Zuwendung wird als Zuschuss für jedes Vorhaben gewährt. Höchstens 2 500 Euro."
    befunde = fragmente(text)
    assert befunde, "Gegenstück fehlt: das Fragment muss gemeldet werden"
    assert not any("\\u202f" in b or "'" in b for b in befunde)
    assert any("2 500 Euro" in b or "2 500 Euro" in b for b in befunde)


# --- BF-03 Kurzer vollständiger Satz ------------------------------------------------------

def test_bf03_kurzer_satz_mit_verb_ist_kein_fragment():
    text = ("Die Förderung erfolgt projektbezogen und einmalig im Haushaltsjahr. "
            "Empfänger sind weitere Gruppen.")
    assert fragmente(text) == []


def test_bf03_gegenprobe_zweiwoertrige_ueberschrift_wird_gemeldet():
    text = ("Die Förderung erfolgt projektbezogen und einmalig im Haushaltsjahr. "
            "Weitere Bestimmungen.")
    assert len(fragmente(text)) == 1


def test_bf03_gegenprobe_vierwoertrige_ueberschrift_ohne_verb_wird_gemeldet():
    text = ("Die Förderung erfolgt projektbezogen und einmalig im Haushaltsjahr. "
            "Sonstige Bestimmungen und Hinweise.")
    assert len(fragmente(text)) == 1


# --- BF-04 Zahl in Worten -----------------------------------------------------------------

FRIST = [{"id": "bindung", "label": "Zweckbindungsfrist", "kind": "number"}]


def test_bf04_ausgeschriebene_zahl_deckt_den_wert():
    befunde = richtlinie.pruefe_fehlende_werte(
        "Die Zweckbindung endet nach fünf Jahren.", FRIST, [{"feld": "bindung", "wert": 5}])
    assert befunde == []


def test_bf04_gegenprobe_fehlende_frist_wird_gemeldet():
    befunde = richtlinie.pruefe_fehlende_werte(
        "Die Zweckbindung ist im Bescheid geregelt.", FRIST, [{"feld": "bindung", "wert": 5}])
    assert len(befunde) == 1


def test_bf04_gegenprobe_fuenfzehn_deckt_fuenf_nicht():
    befunde = richtlinie.pruefe_fehlende_werte(
        "Die Zweckbindung endet nach fünfzehn Jahren.", FRIST, [{"feld": "bindung", "wert": 5}])
    assert len(befunde) == 1


def test_bf04_gegenprobe_artikel_ein_deckt_eins_nicht():
    befunde = richtlinie.pruefe_fehlende_werte(
        "Die Zweckbindung ist in einem Bescheid geregelt.", FRIST,
        [{"feld": "bindung", "wert": 1}])
    assert len(befunde) == 1


# --- BF-05 Satz ohne Rückhalt -------------------------------------------------------------

FINANZIERUNG = [{"id": "art", "label": "Finanzierungsart"},
                {"id": "betrag", "label": "Festbetrag", "kind": "number"}]
WERTE = [{"feld": "art", "wert": "Festbetragsfinanzierung"}, {"feld": "betrag", "wert": 1000}]


def test_bf05_umformulierter_satz_wird_nicht_gemeldet():
    text = ("Die Förderung erfolgt im Wege der Festbetragsfinanzierung, eine Bagatellgrenze "
            "bleibt dabei außer Betracht.")
    befunde = richtlinie.pruefe_text(text, [], WERTE, FINANZIERUNG)
    assert befunde == []


def test_bf05_keine_prozentzahl_im_befund():
    text = ("Die Förderung erfolgt im Wege der Festbetragsfinanzierung und beträgt "
            "2 500 Euro je Vorhaben.")
    befunde = richtlinie.pruefe_text(text, [], WERTE, FINANZIERUNG)
    assert not any("%" in b for b in befunde)


def test_bf05_gegenprobe_fremder_betrag_wird_in_worten_gemeldet():
    text = ("Die Förderung erfolgt im Wege der Festbetragsfinanzierung und beträgt "
            "2 500 Euro je Vorhaben.")
    befunde = richtlinie.pruefe_text(text, [], WERTE, FINANZIERUNG)
    assert any(("2 500 Euro" in b or "2 500 Euro" in b) and "nicht in Ihren Angaben" in b
               for b in befunde)


def test_bf05_gegenprobe_fremde_frist_wird_gemeldet():
    text = ("Die Förderung erfolgt im Wege der Festbetragsfinanzierung, Anträge sind bis zum "
            "30. Juni 2028 einzureichen.")
    befunde = richtlinie.pruefe_text(text, [], WERTE, FINANZIERUNG)
    assert any("30. Juni 2028" in b and "nicht in Ihren Angaben" in b for b in befunde)


def test_bf05_gegenprobe_fremde_behoerde_wird_gemeldet():
    text = ("Die Förderung erfolgt im Wege der Festbetragsfinanzierung, Bewilligungsbehörde "
            "ist das Landesamt für Wasserwirtschaft.")
    befunde = richtlinie.pruefe_text(text, [], WERTE, FINANZIERUNG)
    assert any("Landesamt für Wasserwirtschaft" in b and "nicht in Ihren Angaben" in b
               for b in befunde)


def test_bf05_genannte_behoerde_wird_nicht_gemeldet():
    felder = FINANZIERUNG + [{"id": "authority", "label": "Bewilligungsbehörde"}]
    werte = WERTE + [{"feld": "authority", "wert": "Landesamt für Wasserwirtschaft"}]
    text = ("Die Förderung erfolgt im Wege der Festbetragsfinanzierung, Bewilligungsbehörde "
            "ist das Landesamt für Wasserwirtschaft.")
    befunde = richtlinie.pruefe_text(text, [], werte, felder)
    assert not any("nicht in Ihren Angaben" in b for b in befunde)


# --- BF-05 Einschränkungen ----------------------------------------------------------------

RAHMEN = [{"nummer": "3.1", "text": "Nicht gefördert werden Unternehmen in Schwierigkeiten."}]
EMPFAENGER = [{"id": "recipientDetails", "label": "Zuwendungsempfangende"}]


def test_bf05_erfundene_einschraenkung_wird_gemeldet():
    text = "Antragsberechtigt sind ausschließlich eingetragene Vereine mit Sitz in Potsdam."
    befunde = richtlinie.pruefe_text(text, RAHMEN, [], EMPFAENGER)
    assert any("Einschränkung steht nicht in Ihren Angaben" in b for b in befunde)
    assert not any("%" in b for b in befunde)


def test_bf05_gegenprobe_angegebene_einschraenkung_wird_nicht_gemeldet():
    werte = [{"feld": "recipientDetails", "wert": "eingetragene Vereine mit Sitz in Potsdam"}]
    text = "Antragsberechtigt sind ausschließlich eingetragene Vereine mit Sitz in Potsdam."
    assert not any("Einschränkung" in b
                   for b in richtlinie.pruefe_text(text, RAHMEN, werte, EMPFAENGER))


def test_bf05_gegenprobe_einschraenkung_aus_musterbaustein_wird_nicht_gemeldet():
    text = "Unternehmen in Schwierigkeiten werden nicht gefördert."
    assert not any("Einschränkung" in b
                   for b in richtlinie.pruefe_text(text, RAHMEN, [], EMPFAENGER))


# BF-25: Stichpunkte ohne Satzzeichen sind kein Fragment, wenn ein Satz sie einleitet.
def test_stichpunkte_ohne_satzzeichen_sind_kein_fragment():
    import richtlinie
    text = ("Gefördert werden folgende Maßnahmen:\n- Kastration von Katern\n"
            "- Kastration von Katzen\n\nDie Zuwendung wird als Zuschuss gewährt.")
    assert richtlinie.pruefe_fragmente(text) == []


def test_stichpunkte_nach_leerzeile_bleiben_in_der_liste():
    import richtlinie
    text = ("Zuwendungsempfänger sind:\n\n- Gemeinden\n- eingetragene Vereine\n\n"
            "Die Zuwendung wird als Zuschuss gewährt.")
    assert richtlinie.pruefe_fragmente(text) == []


def test_gegenprobe_stichpunkt_ohne_einleitung_wird_gemeldet():
    import richtlinie
    text = "Die Zuwendung wird als Zuschuss gewährt.\n- Kastration von Katern"
    assert richtlinie.pruefe_fragmente(text)


def test_gegenprobe_ueberschrift_nach_liste_wird_weiter_gemeldet():
    import richtlinie
    text = ("Gefördert werden folgende Maßnahmen:\n- Kastration von Katern\n\n"
            "Sonstige Bestimmungen\n\nDie Zuwendung wird als Zuschuss gewährt.")
    assert any("Sonstige Bestimmungen" in b for b in richtlinie.pruefe_fragmente(text))


def test_einleitung_am_zeilenende_ist_kein_fragment():
    import richtlinie
    text = ("Die Zuwendung wird als Zuschuss gewährt. Die Festbeträge betragen:\n"
            "- Kastration Kater: 120 Euro\n- Kastration Katze: 180 Euro")
    assert richtlinie.pruefe_fragmente(text) == []

