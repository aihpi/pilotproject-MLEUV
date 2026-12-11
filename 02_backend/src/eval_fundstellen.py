"""Taugen die Fundstellen, die der Formular-Knopf liefert?

Für diesen Weg gibt es keine Gold-Fundstellen: Der Eval-Katalog kennt Fragen, keine Entwürfe
mit offenen Feldern. Bewertet wird deshalb jede gelieferte Stelle einzeln, von einem anderen
Modell als dem vorschlagenden (`fundstelle_tauglich`).

Die Fälle sind Momentaufnahmen echter Entwürfe: welcher Abschnitt, welche Felder noch offen,
welche Werte schon gesetzt. Format je Fall:

    {"abschnitt": 2, "felder": ["subject", ...], "bedingungen": "...", "heute": "<Suchtext>",
     "profil": {"financingType": "share", ...}, "foerderprofil": {"gak": false, "stateAid": false},
     "suchkontext": "...", "vergleichsrichtlinie": "<Datei>"}

`felder` sind Kennungen aus packages/shared; Beschriftung und Feldgruppe kommen von dort.
`profil` sind die bestätigten Werte des Entwurfs; ohne sie findet kein Profilabgleich statt.
`foerderprofil` fehlt: Landesförderung ohne Beihilfe. `suchkontext`, `vergleichsrichtlinie`
und `heute` sind optional. Bekannte Abweichung: Ein nur im Chat genanntes Vorbild
(`vorbildtext`) kennt das Fallformat nicht.

Gesucht wird über `vorschlag.fundstellen_suchen`, dieselbe Funktion wie im Formular, und je
Feldgruppe getrennt wie im Node-Dienst (`server.ts`, Übernahme- und Vorschlagsfelder).

    python src/eval_fundstellen.py --faelle <datei.json> --arme feld-je-feld
    python src/eval_fundstellen.py --faelle <datei.json> --arme ohne profil beide

Alle Arme laufen über dieselben Fälle im selben Lauf. Ein Wert aus einem früheren Lauf taugt
nicht zum Vergleich — zwischen den Läufen ändern sich Index und Einstellungen.
"""
import argparse
import json

import messung
import nachspielen
import profilfilter
import vorschlag

# Ohne packages/shared fehlen Beschriftungen und Feldgruppen, und die Messung sucht anders als
# das Werkzeug. Nur mit --ohne-shared ausdrücklich zulassen.
OHNE_SHARED = False

# Die vergleichbaren Einstellungen. Zwei Stufen, einzeln und zusammen — nur so ist zu sehen,
# ob eine von beiden allein schon trägt. Ohne Feldbindung läuft eine gemeinsame Suche je
# Feldgruppe; das Formular sucht immer je Feld, diese Arme messen also nicht das Werkzeug.
ARME = {
    "ohne": ("ohne Filter (nicht Werkzeug)", {"abschnittsbindung": False, "profilabgleich": False}),
    "abschnitt": ("nur Abschnittsbindung (nicht Werkzeug)",
                  {"abschnittsbindung": True, "profilabgleich": False}),
    "profil": ("nur Profilabgleich (nicht Werkzeug)",
               {"abschnittsbindung": False, "profilabgleich": True}),
    "beide": ("Abschnitt + Profil (nicht Werkzeug)",
              {"abschnittsbindung": True, "profilabgleich": True}),
    # None heißt: wie das Formular, also nach `config.ABSCHNITTSBINDUNG` und `FELDBINDUNG`.
    "feld": ("Abschnitt + Profil + Feld", {"abschnittsbindung": None, "profilabgleich": True,
                                           "feldbindung": None}),
    # Dieselbe Einstellung, aber jede Stelle wird gegen IHR Feld beurteilt statt gegen alle
    # offenen Felder des Abschnitts. Die beiden Zahlen gehören zusammen: Die erste ist mit den
    # übrigen Armen vergleichbar, die zweite sagt, was die Bearbeiterin tatsächlich sieht.
    "feld-je-feld": ("Abschnitt + Profil + Feld (Urteil je Feld)",
                     {"abschnittsbindung": None, "profilabgleich": True,
                      "feldbindung": None, "urteil_je_feld": True}),
}


def _felder(fall):
    """Felddefinitionen des Falls aus shared. Bricht ab, wenn die Messung sonst anders sucht."""
    # Die Quelle steht erst nach dem Laden fest, deshalb zuerst laden, dann prüfen.
    alle = {f["id"]: f for f in nachspielen.felddefinitionen()}
    if nachspielen.FELDQUELLE.get("quelle") != "shared" and not OHNE_SHARED:
        raise SystemExit("packages/shared nicht gebaut oder Node fehlt: ohne Beschriftungen und "
                         "Feldgruppen misst das Skript eine andere Suche. `npm run build -w "
                         "@richtlinie/shared` oder ausdrücklich --ohne-shared.")
    raus = []
    for fid in fall["felder"]:
        f = alle.get(fid)
        if f is None or f.get("abschnitt") != int(fall.get("abschnitt")):
            raise SystemExit(f"Feld {fid!r} gibt es in Abschnitt {fall.get('abschnitt')} nicht.")
        raus.append(f)
    return raus


def stellen(fall, einstellung):
    nr = fall.get("abschnitt")
    felder = _felder(fall)
    # Wie der Node-Dienst: Übernahme- und Vorschlagsfelder in getrennten Anfragen, nur die
    # zweite mit der Abfrageart „vorschlagen".
    gruppen = [([f for f in felder if not f.get("vorschlag")], None),
               ([f for f in felder if f.get("vorschlag")], "vorschlagen")]
    bloecke = []
    for gruppe, abfrageart in gruppen:
        if not gruppe:
            continue
        such = vorschlag.fundstellen_suchen(
            nr, [{"id": f["id"], "label": f["label"], "kind": f.get("kind")} for f in gruppe],
            abfrageart=abfrageart, suchtext=fall.get("heute"),
            suchkontext=fall.get("suchkontext", ""),
            abschnittsbindung=einstellung.get("abschnittsbindung"),
            feldbindung=einstellung.get("feldbindung", False),
            profil=fall.get("profil") if einstellung.get("profilabgleich") else None,
            foerderprofil=fall.get("foerderprofil") or {"gak": False, "stateAid": False},
            vergleichsrichtlinie=fall.get("vergleichsrichtlinie"))
        # Wie der Dienst: Beide Anfragen suchen getrennt, dieselbe Fundstelle zählt einmal.
        bloecke += [b for b in such["bloecke"]
                    if b.get("fundstelle") is None
                    or b.get("fundstelle") not in {x.get("fundstelle") for x in bloecke}]

    alle_labels = ", ".join(f["label"] for f in felder)
    urteile = []
    for b in bloecke:
        text = (b.get("kurz") or b.get("roh") or "")[:1200]
        # Gegen das eigene Feld oder gegen alle offenen — siehe `ARME`.
        feld = (b.get("feld_label") if einstellung.get("urteil_je_feld") and b.get("feld_label")
                else alle_labels)
        urteil, warum = messung.urteil_holen(
            "fundstelle_tauglich", text,
            feld=feld, bedingungen=fall["bedingungen"])
        urteile.append({
            "urteil": urteil,
            "feld": feld,
            "warum": warum,
            "abschnitt": nr,
            "quelle": (b["punkt"].payload or {}).get("quelle"),
            "nummer": (b["punkt"].payload or {}).get("nummer"),
            "baustein": (b["punkt"].payload or {}).get("baustein"),
        })
    return urteile


def arme_pruefen(namen, profile=None):
    """Bricht ab, wenn ein Profil-Arm still ohne Filter liefe und dann „ohne“ misst."""
    mit_profil = [k for k in namen if ARME[k][1].get("profilabgleich")]
    if not mit_profil:
        return
    if not profilfilter.AKTIV:
        raise SystemExit(f"PROFILFILTER ist aus, Arme {mit_profil} liefen ohne Profilabgleich. "
                         "Variable entfernen oder diese Arme weglassen.")
    if not (profilfilter.laden() if profile is None else profile):
        raise SystemExit(f"Keine Steckbriefe geladen, Arme {mit_profil} liefen ohne "
                         "Profilabgleich.")


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--faelle", required=True, help="JSON-Datei mit den Fällen")
    p.add_argument("--arme", nargs="+", choices=sorted(ARME), default=["feld-je-feld"])
    p.add_argument("--urteile", help="Pfad für die Rohurteile samt Begründung")
    p.add_argument("--ohne-shared", action="store_true",
                   help="auch ohne packages/shared messen: Beschriftungen aus felder.json, "
                        "keine Vorschlagsgruppe, keine Abfrageart. Misst nicht das Werkzeug.")
    a = p.parse_args()
    global OHNE_SHARED
    OHNE_SHARED = a.ohne_shared
    arme_pruefen(a.arme)

    with open(a.faelle, encoding="utf-8") as f:
        faelle = json.load(f)

    arme = [(ARME[k][0], ARME[k][1]) for k in a.arme]

    messung.lauf("formular-fundstellen", faelle, arme, stellen, urteile_nach=a.urteile)


if __name__ == "__main__":
    main()
