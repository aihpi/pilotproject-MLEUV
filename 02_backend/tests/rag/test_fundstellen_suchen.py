"""Suchargumente des Formulars (#4). Ohne Qdrant und Modell.

`vorschlagen` und das Messskript müssen dieselbe Suche auslösen. Diese Tests zeichnen die
Argumente auf, mit denen `belege_je_feld` oder `belege_holen` aufgerufen wird, und halten den
Lauf danach an. Sie gelten unabhängig davon, wo die Argumente gebildet werden.
"""
import pytest

import profilfilter
import vorbild
import vorschlag


class Halt(Exception):
    pass


@pytest.fixture
def aufzeichnung(monkeypatch):
    aufrufe = []

    def je_feld(felder, kontext, abschnitt_nr, **k):
        aufrufe.append(("je_feld", [f.get("label") for f in felder], k))
        return [], []

    def holen(suchtext, abschnitt_nr, top_k, **k):
        aufrufe.append(("holen", suchtext, k))
        return [], []

    def anhalten(*a, **k):
        raise Halt
    monkeypatch.setattr(vorschlag, "belege_je_feld", je_feld)
    monkeypatch.setattr(vorschlag, "belege_holen", holen)
    # Läuft nach der Suche immer, mit oder ohne Belege: ein sicherer Haltepunkt vor dem Modell.
    monkeypatch.setattr(vorschlag, "sanitize_and_wrap", anhalten)
    monkeypatch.setattr(vorschlag, "rahmen", lambda *a, **k: [])
    monkeypatch.setattr(profilfilter, "passende_quellen", lambda profil: ({"RL A"}, {"RL A": 2}))
    monkeypatch.setattr(profilfilter, "eu_quellen", lambda *a: {"EU X"})
    monkeypatch.setattr(vorbild, "gewaehlte", lambda d, reg=None: {d: "Vorbild"} if d else {})
    return aufrufe


FELD = [{"id": "requirements", "label": "Zuwendungsvoraussetzungen", "kind": "textarea"}]


def _lauf(**k):
    with pytest.raises(Halt):
        vorschlag.vorschlagen(k.pop("abschnitt_nr", 4), "", k.pop("felder", FELD), **k)


def test_vorschlagsfelder_suchen_nur_in_richtlinien(aufzeichnung):
    _lauf(abfrageart="vorschlagen", suchkontext="x")
    (art, labels, k), = aufzeichnung
    assert art == "je_feld" and labels == ["Zuwendungsvoraussetzungen"]
    assert k["nur_arten"] == ["richtlinie", "rahmenplan"] and k["nur_baustein"] == 4


def test_gegenprobe_uebernahmefelder_in_allen_arten(aufzeichnung):
    _lauf(suchkontext="x")
    assert aufzeichnung[0][2]["nur_arten"] is None


def test_abschnitt_ohne_baustein_sucht_nicht(aufzeichnung):
    _lauf(abschnitt_nr=9, suchkontext="x")
    assert aufzeichnung == []


def test_ohne_suchkontext_gemeinsame_suche(aufzeichnung):
    _lauf(suchkontext=None, suchtext="frage")
    assert aufzeichnung[0][0] == "holen" and aufzeichnung[0][1] == "frage"


def test_profil_weich_bevorzugt_statt_zu_filtern(aufzeichnung, monkeypatch):
    monkeypatch.setattr(profilfilter, "MODUS", "weich")
    _lauf(suchkontext="x", profil={"financingType": "share"})
    k = aufzeichnung[0][2]
    assert k["nur_quellen"] is None and k["bevorzugte_quellen"] == {"RL A"}


def test_gegenprobe_profil_hart_filtert(aufzeichnung, monkeypatch):
    monkeypatch.setattr(profilfilter, "MODUS", "hart")
    _lauf(suchkontext="x", profil={"financingType": "share"})
    k = aufzeichnung[0][2]
    assert k["nur_quellen"] == ["RL A"] and k["bevorzugte_quellen"] is None


def test_landesfoerderung_ohne_eu_quellen(aufzeichnung):
    _lauf(suchkontext="x", foerderprofil={"gak": False, "stateAid": False})
    assert aufzeichnung[0][2]["eu_ohne"] == {"EU X"}
    aufzeichnung.clear()
    _lauf(suchkontext="x", foerderprofil={"gak": True, "stateAid": False})
    assert aufzeichnung[0][2]["eu_ohne"] is None


def test_vorbild_nur_bei_vorschlagsfeldern(aufzeichnung):
    _lauf(suchkontext="x", abfrageart="vorschlagen", vergleichsrichtlinie="rl.pdf")
    assert aufzeichnung[0][2]["vorbild_quellen"] == {"rl.pdf"}
    aufzeichnung.clear()
    _lauf(suchkontext="x", vergleichsrichtlinie="rl.pdf")
    assert aufzeichnung[0][2]["vorbild_quellen"] is None
