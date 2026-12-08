"""Die Richtlinie zusammenbauen — der letzte Schritt des Prozessmodells.

Dort heißt er: „Erstellung der Richtlinie mit Begründungen je Entscheidung, die in den Text
einfloss (ob Musterbaustein, ob Eingabe, welche rechtliche Prüfung ggf. durchgeführt wurde)
anhand der Informationen aus dem RL-Modell im Zustand der Anwendung."

Bis hierher erhebt und prüft das Werkzeug nur. Am Ende steht eine Liste von Feldwerten,
keine Richtlinie — und damit fehlt genau das Arbeitsergebnis, um dessentwillen es gebaut
wurde.

ZWEI TEILE MIT UNTERSCHIEDLICHER VERLÄSSLICHKEIT, und das ist der Kern dieses Moduls:

- Die BEGRÜNDUNGEN werden gerechnet, nicht erzeugt. Woher ein Wert kam, welcher
  Musterbaustein den Rahmen gab, welche Prüfung ihn berührt hat — das steht alles im
  Entwurf und wird nur eingesammelt. Kein Modellaufruf, kein Spielraum.
- Der TEXT wird formuliert, je Abschnitt ein Modellaufruf, eingeklemmt zwischen die
  Musterbausteine als Satzrahmen und die bestätigten Werte als Inhalt.

Dazu die Gegenprüfung: `pruefe_text` meldet Fakten (Beträge, Daten, Behörden) und
Einschränkungen, die sich auf keine Angabe und keinen Musterbaustein zurückführen lassen.
Dieselbe Idee wie in vorschlag.py, nur in die andere Richtung — dort verhindert sie das
Abschreiben, hier das Dazudichten.

    python src/richtlinie.py --entwurf entwurf.json
"""
import argparse
import json
import re
import time
import unicodedata
from pathlib import Path

from bmds_prompt_loader import PromptLoader
from bmds_prompt_security import sanitize_and_wrap

import behoerden
import musterbausteine
import vorschlag
from llm import chat
from config import BASE

loader = PromptLoader(Path(BASE) / "prompts", lang="de")

# Platzhalter der Musterrichtlinie. `XX` in allen Längen, dazu spitze Klammern.
#
# Dazu die Ausfüllhinweise, die KEINE Klammern tragen und deshalb wie Text aussehen. Der
# Mustersatz zum Antragsverfahren nennt die Bewilligungsstelle als spitze Klammer und hängt
# zwei weitere Lücken an: eine mit „ggf." eingeleitete Aufzählung dessen, was die Bearbeiterin
# an Anschrift und Ansprechpartner ergänzen soll, und eine als „(variabel: …)" markierte
# Frist. Im Durchlauf vom 24.09.2026 hat das Modell die spitze Klammer sauber durch die
# Behörde ersetzt und den Rest stehen lassen — im fertigen Richtlinientext stand hinter dem
# Behördennamen noch die Aufforderung, Ansprechpartner und Adresse einzusetzen. Eine
# Anweisung an die Bearbeiterin, die in keine Richtlinie gehört.
PLATZHALTER = re.compile(r"X{2,}|<[^>]{2,60}>|\bggf\.|\(variabel:", re.I)

# Redaktionshinweise der Musterrichtlinie — Anweisungen an die Schreiberin, kein Regelungstext.
#
# Die Vorlage mischt beides in EINER Zelle. Der Eintrag zu den Förderausschlüssen ist 702
# Zeichen lang und enthält nacheinander: eine Anweisung („Nennung von Förderausschlüssen"),
# eine echte Regelung („Doppelförderung zu anderen Förderbereichen"), eine Beispielliste
# („Beispielsweise auch: Erbbauzinsen, Grunderwerbsteuer …"), zwei Varianten zur Auswahl und
# einen Platzhalter für das, was das Fachreferat noch ergänzen soll.
#
# Im Durchlauf vom 08.10.2026 schrieb das Modell das Ganze ab — in einer Richtlinie über
# Katzenkastration standen daraufhin Erbbauzinsen und Grunderwerbsteuer als Förderausschluss,
# gefolgt von den Variantenmarken und dem Platzhalter für das Fachreferat.
# Dasselbe dreimal: bei den Zuwendungsvoraussetzungen, den Ausschlüssen und den
# zuwendungsfähigen Ausgaben.
#
# Abgegrenzt gegen `PLATZHALTER`: Der erkennt LÜCKEN („XX Euro"), dieser ANWEISUNGEN. Beide
# sind Vorlagenreste, aber eine Lücke lässt sich füllen, eine Anweisung muss weg.
#
# Eng gefasst, weil jeder Treffer einen Vorschlag verwirft: Es sind wörtliche Wendungen der
# Vorlage, nicht Wörter, die in einer Richtlinie vorkommen könnten. „beispielsweise" allein
# steht in echten Richtlinien, „Beispielsweise auch:" als Listeneinleitung nicht.
REDAKTIONSHINWEIS = re.compile(
    r"Variante\s*\d\s*:"
    r"|Vom Fachreferat"
    r"|Beispielsweise auch\s*:"
    r"|\(bspw\.\)\s*:"
    r"|\bNennung (?:von|der)\b"
    r"|Folgende Varianten",
    re.I)


def ist_redaktionshinweis(text):
    """Enthält dieser Text eine Anweisung aus der Vorlage statt Regelungstext?"""
    return bool(REDAKTIONSHINWEIS.search(str(text or "")))


# Wo eine Anweisung beginnt, hört die Regelung auf. Alles ab dem Marker fällt weg; was davor
# steht, bleibt — im Eintrag zu den Förderausschlüssen ist das „Doppelförderung zu anderen
# Förderbereichen", die einzige echte Regelung in 702 Zeichen.
_ANWEISUNG_AB = re.compile(
    r"(Beispielsweise auch\s*:|\(bspw\.\)\s*:|Variante\s*\d\s*:|Vom Fachreferat"
    r"|Folgende Varianten|Fachspezifische [A-ZÄÖÜ])", re.I)

# Ab wie vielen Wörtern ein gekürzter Mustersatz noch etwas aussagt.
REST_MINDESTWOERTER = 3

# Eine einleitende Anweisung steht VORN und wird abgeschnitten, nicht der Rest dahinter.
_ANWEISUNG_VORN = re.compile(r"^\s*Nennung (?:von|der)\s+\w+[^-–]*[-–]\s*", re.I)


def ohne_redaktionshinweise(text):
    """Den Mustersatz um die Anweisungen der Vorlage kürzen.

    Gedacht für den Prompt: Was das Modell nicht sieht, kann es nicht abschreiben. Der
    Wächter `ist_redaktionshinweis` fängt den Fehler hinterher ab und lässt das Feld leer;
    hier wird er vorher unwahrscheinlich gemacht, ohne die Regelung zu verlieren, die im
    selben Eintrag steht.

    Bleibt nichts Brauchbares übrig, ergibt sich die leere Zeichenkette — dann trägt der
    Eintrag nur eine Anweisung und gehört nicht in den Prompt.
    """
    roh = str(text or "")
    if not REDAKTIONSHINWEIS.search(roh):
        # Nichts zu kürzen. Unverändert zurück, und zwar WÖRTLICH: Sonst fiele
        # „Zuwendungsart: Projektförderung" unter die Mindestlänge und verschwände, obwohl
        # daran nichts auszusetzen ist.
        return roh
    t = _ANWEISUNG_VORN.sub("", roh).strip()
    t = _ANWEISUNG_AB.split(t)[0].strip()
    t = re.sub(r"\s+", " ", t).strip(" -–,;:")
    # Was nach dem Kürzen übrig bleibt, muss noch etwas aussagen. „Zuwendungsfähig sind" ist
    # die Einleitung der gerade entfernten Liste und als Satzrahmen nur verwirrend.
    return t if len(t.split()) >= REST_MINDESTWOERTER else ""


# Wo ein Satz endet — und wo eine Ordnungszahl nur so aussieht.
#
# Der Punkt in „31. Dezember 2031" ist kein Satzende. Ohne die Rücksicht darauf zerfiel
# Abschnitt 8 in „… gilt bis zum 31." und „Dezember 2031.", und der Fragmentwächter meldete
# den zweiten Teil als Zwischenüberschrift — ein Fehlalarm, den erst die Umstellung auf
# deutsche Datumsschreibweise überhaupt möglich gemacht hat.
_SATZZEICHEN = re.compile(r"[.!?]\s+")
# Punkt hinter einer ein- oder zweistelligen Zahl ist eine Ordnungszahl („31. Dezember“);
# hinter einer Jahreszahl endet der Satz.
_ORDNUNGSZAHL = re.compile(r"\d{1,2}")
# Abkürzungen, die nie einen Satz beenden.
_ABKUERZUNGEN = {
    "bzw", "ggf", "gem", "vgl", "evtl", "inkl", "zzgl", "ca", "sog", "max", "min", "ff",
    "mio", "mrd", "tsd",
    "z", "b", "u", "a", "i", "v", "m", "d", "h", "o", "e",
}
# Abkürzungen und Ordnungszahlen, auf die eine Zahl, ein Monat oder Kleingeschriebenes folgt.
# Folgt ein großgeschriebenes Wort, endet dort der Satz („… nach Nummer 6. Die …“).
_ABKUERZUNGEN_VOR_ZAHL = {"art", "abs", "nr", "ziff", "buchst", "lit", "s", "usw", "etc",
                          "gvbl", "bgbl", "abl"}
_FORTSETZUNG = re.compile(
    r"(?:\d|[a-zäöüß(]|[IVX]+[\s/]|[LC],?\s|(?:LHO|VVG?|AGVO|AgrarGVO|ANBest|GAK|EU|EG)\b|(?:" + "|".join(
        ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
         "Oktober", "November", "Dezember")) + r")\b)")


def _satzteile(text):
    """Text an Satzenden teilen, nicht an Ordnungszahlen und Abkürzungen (BF-01)."""
    teile, anfang = [], 0
    for m in _SATZZEICHEN.finditer(text):
        if text[m.start()] == ".":
            wort = re.search(r"(\w+)$", text[anfang:m.start()])
            wort = (wort.group(1) if wort else "").lower()
            if wort in _ABKUERZUNGEN:
                continue
            if ((wort in _ABKUERZUNGEN_VOR_ZAHL or _ORDNUNGSZAHL.fullmatch(wort))
                    and _FORTSETZUNG.match(text, m.end())):
                continue
            # Ordnungszahl vor großgeschriebenem Wort: Satzende nur nach einem Verweiswort
            # („… nach Nummer 6. Die …“), sonst Fortsetzung („im 2. Halbjahr“).
            # Vorangehende Gliederungsziffern weg, damit „Nummer 5.1. Die …“ als Verweis gilt.
            vor = re.sub(r"[\d.]+$", "", text[anfang:m.start() - len(wort)])
            if _ORDNUNGSZAHL.fullmatch(wort) and not _NORMVERWEIS.search(vor):
                continue
        teile.append(text[anfang:m.start() + 1])
        anfang = m.end()
    teile.append(text[anfang:])
    return teile

# Ab wie vielen Wörtern ein eigenständiger Satz beginnt.
#
# Die Musterrichtlinie ist eine Tabelle, und in ihren Zellen steht die Zwischenüberschrift
# ohne Absatz vor oder hinter dem Mustersatz. docling macht daraus eine Zeile: auf den
# Mustersatz zum Inkrafttreten folgt unmittelbar die Überschrift des nächsten
# Gliederungspunkts, drei Wörter ohne Satzzeichen. Das Modell gibt sie getreu wieder, und im
# Richtlinientext vom 24.09.2026 endete Abschnitt 8 mit genau diesem Fragment.
#
# Nicht in der Ingestion getrennt, sondern hier gemeldet: welcher Teil der Zelle Überschrift
# ist und welcher Regelung, steht nirgends: ein Trennversuch würde Regelungstext löschen —
# derselbe Grund, aus dem `pruefe_verworfene_optionen` feststellt statt zu filtern.
SATZ_MINDESTWOERTER = 5

# Gebeugte Verben, die in kurzen Regelungssätzen vorkommen. Eine Überschrift trägt keins.
_FINITE_VERBEN = {
    "ist", "sind", "wird", "werden", "war", "waren", "kann", "können", "muss", "müssen",
    "soll", "sollen", "darf", "dürfen", "hat", "haben", "gilt", "gelten", "erfolgt",
    "erfolgen", "bleibt", "bleiben", "entfällt", "entfallen", "besteht", "bestehen",
    "beträgt", "betragen", "umfasst", "umfassen", "gibt", "zählt", "zählen", "trägt",
    "tragen", "richtet", "richten", "endet", "enden", "beginnt", "beginnen",
}

# Wie oft ein beanstandeter Abschnitt neu geschrieben werden darf.
#
# Einer. Ein Abschnitt dauert rund eine Minute, elf Abschnitte machen den Unterschied
# zwischen „mehrere Minuten" und „Kaffeepause". Und die Erfahrung mit dem Satzfilter gilt
# auch hier: was ein zweiter Anlauf nicht behebt, behebt ein dritter selten — es ist dann
# meist die Angabe, die fehlt, und nicht die Formulierung.
NACHBESSERUNG_VERSUCHE = 1


def _norm(s):
    s = unicodedata.normalize("NFKC", str(s or ""))
    s = re.sub(r"\s+", " ", s.replace("­", "")).strip().lower()
    # Tausendertrennung innerhalb einer Zahl entfernen. Im ersten vollständigen Lauf hat
    # die Textprüfung „Die maximale Fördersumme beträgt 500 000 Euro" als unbelegt gemeldet,
    # obwohl 500000 ein bestätigter Wert war — getrennt durch ein schmales geschütztes
    # Leerzeichen, das NFKC zu einem gewöhnlichen macht. Ein Fehlalarm an genau der Stelle,
    # an der die Prüfung Vertrauen schaffen soll.
    return re.sub(r"(?<=\d)[ .](?=\d{3}\b)", "", s)


def bestaetigte_werte(entwurf, abschnitt_nr):
    """Die bestätigten Felder eines Abschnitts als [{feld, wert, ...}].

    Nur bestätigte: ein Vorschlag, den niemand angenommen hat, gehört nicht in den Text.
    Der Unterschied ist an dieser Stelle besonders wichtig — was hier hineinkommt, liest
    später jemand als Regelung.
    """
    daten = (entwurf.get("sections") or {}).get(str(abschnitt_nr)) or {}
    raus = []
    for feld_id, feld in (daten.get("fields") or {}).items():
        if not feld.get("confirmedByUser"):
            continue
        wert = feld.get("value")
        if wert is None or wert == "" or wert == []:
            continue
        raus.append({
            "feld": feld_id,
            "wert": wert,
            # Herkunft, wie sie der Vorschlagsdienst hinterlassen hat. `source` ist ein Feld
            # des Frontends (user-form, user-chat, ki), `musterbaustein` und `fundstelle`
            # kommen aus unserer Naht.
            "herkunft": feld.get("source"),
            "musterbaustein": feld.get("musterbaustein"),
            "fundstelle": feld.get("fundstelle"),
            "belegzitat": feld.get("belegzitat"),
        })
    return raus


def begruendungen(entwurf, abschnitt_nr):
    """Je Feld: woher der Wert kam und welche Prüfung ihn berührt hat. Gerechnet, nicht erzeugt."""
    vermerk = entwurf.get("vermerk") or []
    befunde = ((entwurf.get("validation") or {}).get("issues")) or []
    raus = []
    for w in bestaetigte_werte(entwurf, abschnitt_nr):
        pruefungen = [v.get("regel") for v in vermerk
                      if v.get("sectionId") == str(abschnitt_nr) and v.get("regel")]
        hinweise = [b.get("regel") or b.get("message") for b in befunde
                    if b.get("sectionId") == str(abschnitt_nr)
                    and b.get("fieldId") == w["feld"]]
        raus.append({**w, "pruefungen": pruefungen, "hinweise": hinweise})
    return raus


def ist_ueberschrift(baustein):
    """Ist dieser Eintrag eine Gliederungsüberschrift statt eines Satzrahmens?

    Die Musterrichtlinie ist eine Tabelle, und in der Spalte „Textbausteine" stehen zwei
    verschiedene Dinge: die Gliederungspunkte des Abschnitts und die Mustersätze selbst.
    `musterbausteine.py` trennt sie nicht, und im Prompt sahen beide gleich aus.

    Die Folge war im Text zu besichtigen: „Finanzierungsart: Anteilfinanzierung. Form der
    Zuwendung: Zuschuss." — das Modell gab die Überschriften als Sätze wieder, weil es sie
    als Satzrahmen bekommen hatte. Es hat nichts falsch gemacht.

    Erkennung über Länge und fehlendes Satzende, nicht über die Nummer: das `.n`-Suffix
    trennt die beiden nicht (9 von 19 Einträgen ohne `.n` sind lange Mustersätze). Die
    längste so erkannte Überschrift hat 66 Zeichen, der kürzeste echte Mustersatz deutlich
    mehr — die Grenze bei 80 liegt komfortabel dazwischen.
    """
    text = (baustein.get("text") or "").strip()
    return len(text) < 80 and not re.search(r"[.!?]\s*$", text)


def _bausteine_text(bausteine):
    """Gliederung und Satzrahmen getrennt — sie haben verschiedene Rollen."""
    gliederung = [t for t in bausteine if ist_ueberschrift(t)]
    saetze = [t for t in bausteine if not ist_ueberschrift(t)]

    teile = []
    if gliederung:
        punkte = "\n".join(f"- {t['nummer']}: {t['text']}" for t in gliederung)
        teile.append("GLIEDERUNG des Abschnitts (Überschriften, KEINE Sätze — sie ordnen "
                     f"den Text, stehen aber nicht in ihm):\n{punkte}")
    for t in saetze:
        block = f"[Musterbaustein {t['nummer']}]\n{t['text']}"
        if t.get("hinweis"):
            block += f"\nHinweis an den Ersteller: {t['hinweis']}"
        teile.append(block)
    return "\n\n".join(teile) if teile else "(keine Musterbausteine für diesen Abschnitt)"


_MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August",
           "September", "Oktober", "November", "Dezember")


def _datum(wert):
    """Ein Datumsfeld als deutsches Datum. Ohne erkennbares Datum unverändert.

    Im Durchlauf vom 24.09.2026 stand in Abschnitt 8 „Die Richtlinie tritt mit Wirkung zum
    2027-01-01 in Kraft". Das Datumsfeld liefert ISO, und ISO ging ungefiltert durch bis in
    den Richtlinientext — eine Form, die in keiner Rechtsvorschrift des Landes vorkommt.
    """
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(wert or "").strip())
    if not m:
        return None
    jahr, monat, tag = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not 1 <= monat <= 12:
        return None
    return f"{tag}. {_MONATE[monat - 1]} {jahr}"


def _klartext(wert, feld):
    """Den Wert so schreiben, wie er im Text erscheinen soll.

    Auswahlfelder tragen Kennungen — `share`, `actual`, `refund`. Die sagen dem Modell
    nichts; es muss aus dem Feldnamen erraten, was gemeint ist. Mit der Beschriftung aus
    der Optionsliste steht stattdessen „Anteilfinanzierung" da.
    """
    if (feld or {}).get("kind") == "date":
        return _datum(wert) or str(wert)
    optionen = {o.get("value"): (o.get("label") or o.get("value"))
                for o in (feld or {}).get("options") or []}
    if isinstance(wert, list):
        return ", ".join(str(optionen.get(w, w)) for w in wert)
    return str(optionen.get(wert, wert))


def _ohne_angabe_text(werte, felder=None):
    """Die Felder des Abschnitts, zu denen KEINE bestätigte Angabe vorliegt."""
    gefuellt = {w["feld"] for w in werte}
    offen = [f for f in felder or [] if f.get("id") not in gefuellt]
    if not offen:
        return ""
    namen = "\n".join(f"- {f.get('label') or f['id']}" for f in offen)
    return ("OHNE ANGABE GEBLIEBEN — dazu gehört NICHTS in den Text, auch kein "
            f"Musterbaustein:\n{namen}")


def _werte_text(werte, felder=None):
    """Die bestätigten Angaben für den Prompt — mit Beschriftung, nicht mit Feldkennung.

    Vorher stand hier `minimum: 5000`. Im ersten vollständigen Lauf blieb die Bagatellgrenze
    daraufhin als „XX Euro" stehen, obwohl der Wert bestätigt vorlag: das Modell konnte den
    Platzhalter im Musterbaustein nicht mit einer Feldkennung zusammenbringen, die es noch
    nie gesehen hat. Mit „Bagatellgrenze in Euro: 5000" ist der Bezug offensichtlich.
    """
    if not werte:
        return "(keine bestätigten Angaben)"
    nach_id = {f.get("id"): f for f in felder or []}
    # BF-27: Die Einheit gehört an den Betrag je Einheit („450 je Hektar"). Als eigene Zeile
    # hinge es am Modell, beides zu verbinden.
    einheit = next((str(w["wert"]).strip() for w in werte
                    if w["feld"] == "maximumUnit" and str(w["wert"] or "").strip()), None)
    hat_betrag = any(w["feld"] == "maximumPerUnit" for w in werte)
    zeilen = []
    for w in werte:
        if w["feld"] == "maximumUnit" and einheit and hat_betrag:
            continue
        feld = nach_id.get(w["feld"])
        name = (feld or {}).get("label") or w["feld"]
        wert = _klartext(w["wert"], feld)
        if w["feld"] == "maximumPerUnit" and einheit:
            wert = f"{wert} je {einheit}"
        # Kürzel nur hier ausschreiben (BF-22): im Prompt, nicht in wörtlichen Abschnitten.
        zeilen.append(f"- {name}: {behoerden.ausschreiben(wert)}")
    return "\n".join(zeilen)


# Felder, bei denen ein Vorkommen im Satzrahmen den Wächter entlastet.
#
# Nur `legalBasis`, und dafür gibt es einen Grund. Die Standardformel jeder Richtlinie nennt
# die Verwaltungsvorschriften als QUELLE („… und der Verwaltungsvorschriften zu § 44 LHO"),
# nicht als Dokumentart. Das ist kein Widerspruch zur Wahl „Zuwendung nach § 44 LHO", und die
# Gefahr, die hier wirklich droht — dass sich das Dokument selbst Verwaltungsvorschrift nennt
# — deckt `pruefe_selbstbezeichnung` gezielt ab.
#
# Für jedes andere Feld wäre die Entlastung verhängnisvoll, und sie war es: die
# Musterrichtlinie führt zu Baustein 5 ALLE Finanzierungsarten auf, also steht
# „Festbetragsfinanzierung" immer im Satzrahmen. Der Wächter schwieg damit genau in dem Fall,
# für den er gebaut wurde — im Durchlauf vom 22.09.2026 stand ein Festbetragssatz samt
# Platzhaltern im Text, obwohl Anteilfinanzierung bestätigt war, und gemeldet wurde nichts.
_RAHMEN_ENTLASTET = {"legalBasis"}


def pruefe_verworfene_optionen(text, felder, werte, bausteine=None):
    """Behauptet der Text etwas, das ausdrücklich nicht gewählt wurde?

    Der Fehler, den der erste vollständige Lauf zutage gefördert hat: in Baustein 5 stand
    `financingType: share`, und im Text stand trotzdem ein Satz zur Festbetragsfinanzierung.
    Er stammte aus einem Musterbaustein, war also sauber gedeckt — `pruefe_text` musste ihn
    durchlassen. Ein Widerspruch zu einer ausdrücklichen Entscheidung, der die Kontrolle
    passiert, ist der teuerste Fehler dieses Werkzeugs.

    Warum hier festgestellt und nicht vorher gefiltert: die Musterrichtlinie sagt nicht,
    welcher Satz zu welchem Zweig gehört — von 68 nennen sechs ihren Zweig. Ein Filter
    bräuchte eine Zuordnung, die es nicht gibt, und würde bei einem Fehlgriff eine Regelung
    still aus der Richtlinie entfernen. Ein sichtbarer Widerspruch ist besser als ein
    unsichtbarer Verlust.

    `felder` sind die Felddefinitionen des Abschnitts, wie sie der Aufrufer ohnehin führt —
    daraus stammen die Beschriftungen der verworfenen Optionen.
    """
    gewaehlt = {w["feld"]: w["wert"] for w in werte}
    befunde = []
    kleintext = _norm(text)
    # Was schon im Satzrahmen steht, ist kein Hinweis auf eine Entscheidung.
    #
    # Erster Lauf über die Oberfläche: gewählt war „Zuwendung nach § 44 LHO", und der Text
    # enthielt „nach Maßgabe dieser Richtlinie und der Verwaltungsvorschriften zu § 44 LHO"
    # — die Standardformel jeder Richtlinie. Gemeldet wurde ein Widerspruch zur Option
    # „Verwaltungsvorschriften". Ein Wächter, der so etwas meldet, wird nicht mehr gelesen.
    rahmen = _norm(" ".join((t.get("text") or "") for t in bausteine or []))
    for f in felder or []:
        optionen = f.get("options") or []
        wert = gewaehlt.get(f.get("id"))
        if not optionen or wert is None:
            continue
        # Der Satzrahmen entlastet NUR die Felder aus `_RAHMEN_ENTLASTET`, siehe dort.
        entlastet = f.get("id") in _RAHMEN_ENTLASTET
        angenommen = wert if isinstance(wert, list) else [wert]
        # Die Beschriftungen der GEWÄHLTEN Optionen, gegen die geprüft wird.
        #
        # „Nicht zulässig" enthält „Zulässig" als Teilwort. Der Wächter meldete deshalb, der
        # Text nenne die abgewählte Option — obwohl dort „ist nicht zulässig" stand. Ein
        # Fehlalarm ausgerechnet an der Stelle, an der die Prüfung Vertrauen schaffen soll.
        gewaehlt_text = " ".join(
            _norm(o.get("label") or "") for o in optionen if o.get("value") in angenommen)
        for o in optionen:
            if o.get("value") in angenommen:
                continue
            beschriftung = (o.get("label") or "").strip()
            # Steckt die abgewählte Beschriftung in einer gewählten, sagt ihr Vorkommen im
            # Text nichts: „Zulässig" in „Nicht zulässig" ist kein Widerspruch.
            if _norm(beschriftung) and _norm(beschriftung) in gewaehlt_text:
                continue
            # Kurze Beschriftungen („Ja", „Nein", „Land") treffen zu häufig zufällig.
            if len(beschriftung) < 8 or _norm(beschriftung) not in kleintext:
                continue
            if entlastet and _norm(beschriftung) in rahmen:
                continue
            befunde.append(
                f"{f['id']}: Der Text nennt „{beschriftung}“, gewählt wurde aber "
                f"„{_beschriftung(optionen, angenommen)}“")
    return befunde


# Wie sich das Dokument selbst nennen darf, je Rechtsgrundlage. Aus den Optionswerten von
# `legalBasis` in packages/shared.
_SELBSTBEZEICHNUNG = {
    "lho44": ("Richtlinie", ("verwaltungsvorschrift",)),
    "lho53": ("Richtlinie", ("verwaltungsvorschrift",)),
    "administrative": ("Verwaltungsvorschrift", ("richtlinie",)),
}


def pruefe_selbstbezeichnung(text, werte):
    """Nennt sich der Text so, wie es die Rechtsgrundlage verlangt?

    Der Fall aus dem ersten Word-Export: gewählt war „Zuwendung nach § 44 LHO", im Text stand
    „nach Maßgabe dieser Verwaltungsvorschrift". Die Musterrichtlinie führt beide Varianten
    und lässt die Begriffe über einen Hinweis austauschen — das Modell hat den Hinweis
    verkehrt herum angewandt.

    Ein Wächter über Musterbausteine kann das nicht fangen: beide Varianten SIND
    Musterbausteine, der falsche Text ist also gedeckt. Deshalb hier eine engere Regel, die
    nicht am Satzrahmen hängt, sondern an der Sache — ein Dokument, das sich selbst falsch
    bezeichnet, ist falsch, auch wenn jeder einzelne Satz aus der Vorlage stammt.

    Bewusst nur die Selbstbezeichnung („diese Verwaltungsvorschrift"), nicht der
    Begriffstausch Zuwendung/Finanzierung: „Finanzierung" steht in zu vielen zulässigen
    Zusammenhängen, dort wäre die Regel ein Fehlalarmwerk.
    """
    rgl = next((w["wert"] for w in werte if w["feld"] == "legalBasis"), None)
    eintrag = _SELBSTBEZEICHNUNG.get(rgl)
    if not eintrag:
        return []
    richtig, verboten = eintrag
    kleintext = _norm(text)
    befunde = []
    for wort in verboten:
        # Nur die SELBSTbezeichnung: „dieser Richtlinie", nicht jede Erwähnung. „der
        # Verwaltungsvorschriften zu § 44 LHO" ist die Standardformel und bleibt zulässig.
        for form in (f"diese{n} {wort}" for n in ("r", "")):
            if form in kleintext:
                befunde.append(
                    f"legalBasis: Der Text bezeichnet sich als „{wort.capitalize()}“, "
                    f"nach der gewählten Rechtsgrundlage ist es eine {richtig}")
                break
    return befunde


# Kein Wächter gegen „Bemessungsgrundlage: Spitzabrechnung".
#
# Am 24.09.2026 gebaut und am selben Tag wieder entfernt. Die Annahme war, eine Zeile aus
# Beschriftung, Doppelpunkt und Wert sei ein ausgefülltes Formular und keine Regelung.
#
# Der Abgleich mit dem Korpus hat sie widerlegt: **26 Richtlinien** schreiben genau so —
# „5.1 Zuwendungsart: Projektförderung", „5.2 Finanzierungsart: Anteilfinanzierung". Das ist
# die übliche Form in Brandenburger Förderrichtlinien, nicht ihr Gegenteil.
#
# Die Lehre daran ist allgemeiner als der Fall: Was ein Rechtstext darf, steht in den
# Rechtstexten, nicht in meinem Sprachgefühl. Vor dem nächsten Wächter dieser Art gehört ein
# Blick in den Korpus.


# Ab wie vielen gemeinsamen Anfangszeichen zwei Wörter als dasselbe gelten.
#
# Zehn, und die Zahl ist an den Fehlern geeicht. Die Werte sind Komposita mit austauschbarem
# Zweitglied: „Erstattungsprinzip" im Formular, „Erstattungsverfahren" im Text — dasselbe
# Verfahren, anderes Grundwort. Kürzer angesetzt träfe „Zuwendungszweck" auf
# „Zuwendungsempfangende", und der Wächter würde blind.
_STAMM_MINDESTLAENGE = 10


def _ist_zahlenfeld(wert, feld):
    """Trägt dieses Feld eine Zahl, auf die es ankommt?

    Die Unterscheidung ist nötig, seit die Zahlenprüfung streng ist: fehlt eine Zahl im Text,
    gilt die Angabe als fehlend — ohne Spielraum. Für einen Fördersatz ist das richtig, für
    ein Auswahlfeld nicht. „Variante 1 — nur noch nicht begonnene Vorhaben (Grundsatz nach
    § 44 LHO)" trägt die Ziffern 1 und 44, und beide sind Kennungen des Formulars, keine
    Regelung. Am 24.09.2026 wurde die Angabe deshalb als fehlend gemeldet, obwohl der Text
    den Grundsatz wörtlich wiedergab.

    Am WERT erkannt, nicht nur an `kind`: die Felddefinitionen sind freiwillig, und ohne sie
    fiele die Zahlenprüfung sonst ganz aus.
    """
    if isinstance(wert, bool):
        return False
    if isinstance(wert, (int, float)):
        return True
    if (feld or {}).get("kind") in ("number", "date"):
        return True
    # BF-26: Festbeträge sind Text mit einem Betrag je Zeile; jeder davon muss im Text stehen.
    if (feld or {}).get("id") == "fixedAmount":
        return True
    return bool(re.fullmatch(r"[\d .,]+", str(wert or "").strip()))


def _wort_gedeckt(wort, kleintext, textwoerter):
    """Kommt dieses Wort im Text vor — auch als anderes Kompositum?

    Drei Stufen, von streng nach großzügig. Als Teilwort suchen, nicht als ganzes: der Wert
    „Zuständiges Ministerium" erscheint im Text als „Fachministerium" — dasselbe Organ,
    anderes Kompositum. Deutsche Komposita machen den Wortvergleich zur Falle, und eine
    Falschmeldung ist hier teurer als ein übersehener Fund.

    Die dritte Stufe kam aus dem Durchlauf vom 24.09.2026 dazu: bestätigt war
    „Erstattungsprinzip", im Text stand „Erstattungsverfahren" und „im Wege der Erstattung".
    Kein Teilwort traf, und der Wächter meldete die Angabe als fehlend — mitten in einem
    Abschnitt, der sie über zwei Absätze ausbreitet.
    """
    if wort in kleintext:
        return True
    if len(wort) < _STAMM_MINDESTLAENGE:
        return False
    stamm = wort[:_STAMM_MINDESTLAENGE]
    return any(t.startswith(stamm) for t in textwoerter)


_ZAHLWOERTER = {
    # Für 1 nur „eins“: der Artikel „ein“ steht in fast jedem Satz.
    1: ("eins",), 2: ("zwei",),
    3: ("drei",), 4: ("vier",), 5: ("fünf",), 6: ("sechs",), 7: ("sieben",), 8: ("acht",),
    9: ("neun",), 10: ("zehn",), 11: ("elf",), 12: ("zwölf",), 15: ("fünfzehn",),
    20: ("zwanzig",), 24: ("vierundzwanzig",), 25: ("fünfundzwanzig",), 30: ("dreißig",),
    36: ("sechsunddreißig",), 40: ("vierzig",), 50: ("fünfzig",), 100: ("hundert",),
}


def _als_wort(zahl, kleintext):
    """Steht die Zahl ausgeschrieben im Text? Ganzes Wort, sonst deckt „fünfzehn“ die 5 (BF-04)."""
    return any(re.search(rf"\b{w}\b", kleintext) for w in _ZAHLWOERTER.get(int(zahl), ()))


def pruefe_fehlende_werte(text, felder, werte):
    """Kommt jede bestätigte Angabe im Text vor?

    Das Gegenstück zu `pruefe_verworfene_optionen`, und der Wächter gegen den gefährlicheren
    der beiden Fehler. Als die Regel „ein Musterbaustein ohne Angabe bleibt weg" eingeführt
    wurde, verschwand der bestätigte Fördersatz von 60 Prozent aus Abschnitt 5 — lautlos.
    Ein Widerspruch im Text fällt beim Lesen auf, eine fehlende Regelung nicht.

    Zahlen werden gesucht, Freitext über seine tragenden Wörter: ein Wert wird beim
    Formulieren umgeschrieben, seine Substantive überleben das aber. Die Schranke ist mit
    einem Drittel niedrig angesetzt — gesucht wird das vollständige Fehlen, nicht die
    ungenaue Wiedergabe.
    """
    nach_id = {f.get("id"): f for f in felder or []}
    kleintext = _norm(text)
    textwoerter = set(re.findall(r"\w{5,}", kleintext))
    befunde = []
    for w in werte:
        feld = nach_id.get(w["feld"])
        name = (feld or {}).get("label") or w["feld"]
        klartext = _norm(_klartext(w["wert"], feld))
        if not klartext:
            continue

        # Zahlen NUR bei Zahlenfeldern suchen.
        #
        # Vorher galt: enthält der Klartext irgendeine Ziffer, muss jede davon im Text
        # stehen. Bei einem Auswahlfeld ist das falsch, und im Durchlauf vom 24.09.2026 war
        # es ein Fehlalarm: die Option „Variante 1 — nur noch nicht begonnene Vorhaben
        # (Grundsatz nach § 44 LHO)" trägt die Ziffern 1 und 44. Der Text gab den Grundsatz
        # vollständig wieder, aber ohne die Nummer der Variante — die ist eine Kennung des
        # Formulars, keine Regelung. Gemeldet wurde trotzdem „steht nicht im Text".
        zahlen = re.findall(r"\d+", klartext) if _ist_zahlenfeld(w["wert"], feld) else []
        if zahlen:
            # Als ganze Zahl, nicht als Teil einer anderen: „12" steckt in „120", steht dort aber
            # nicht (BF-26, zwei Festbeträge 12 und 120).
            fehlend = [z for z in zahlen if not re.search(rf"(?<!\d){z}(?!\d)", kleintext)
                       and not _als_wort(z, kleintext)]
            if fehlend:
                befunde.append(f"{w['feld']}: „{name}“ ist bestätigt "
                               f"({_klartext(w['wert'], feld)}), steht aber nicht im Text")
            continue

        woerter = set(re.findall(r"\w{5,}", klartext))
        roh = str(w["wert"]).strip()
        if not woerter and roh in behoerden.BEHOERDEN and not (feld or {}).get("options"):
            # Ein Behördenkürzel ist kürzer als jedes Prüfwort; gesucht wird es als Wort oder
            # ausgeschrieben. Nur bekannte Kürzel, sonst träfe es „Ja“ und „Nein“.
            if not (re.search(rf"\b{re.escape(roh)}\b", text or "")
                    or behoerden.BEHOERDEN[roh] in behoerden.ohne_genitiv(text or "")):
                befunde.append(f"{w['feld']}: „{name}“ ist bestätigt, kommt im Text aber "
                               f"nicht vor")
            continue
        if not woerter:
            continue
        gefunden = sum(1 for wort in woerter if _wort_gedeckt(wort, kleintext, textwoerter))
        if gefunden / len(woerter) < 1 / 3:
            befunde.append(f"{w['feld']}: „{name}“ ist bestätigt, kommt im Text aber "
                           f"nicht vor")
    return befunde


def _beschriftung(optionen, werte):
    namen = [o.get("label") or o.get("value") for o in optionen if o.get("value") in werte]
    return ", ".join(namen) or ", ".join(str(w) for w in werte)


_MONATSMUSTER = "|".join(_MONATE)
_FAKT_DATUM = re.compile(
    rf"\b(\d{{1,2}})\.\s?({_MONATSMUSTER})\s(\d{{4}})\b|\b(\d{{1,2}})\.(\d{{1,2}})\.(\d{{4}})\b")
_FAKT_ZAHL = re.compile(
    r"(?<![\w§./])\d+(?:[ .\u202f\u00a0]\d{3})*(?:,\d+)?(?!\d)"
    r"(?:\s?(?:Euro|EUR|€|Prozent|%|Jahren|Jahre|Monaten|Monate|Wochen|Tagen|Tage)\b)?")
# Zahlen hinter diesen Wörtern sind Fundstellen einer Norm, keine Angabe — auch in
# Aufzählungen wie „§§ 23 und 44“ oder „Nummer 5.1 und 5.2“.
_NORMVERWEIS = re.compile(
    r"(?:§§?|Art\.|Artikel|Abs\.|Absatz|Nr\.|Nummer|Ziff\.|Ziffer|Satz|Buchst\.|Anlage|"
    r"Anhang|\(EU\)|\(EG\)|VV|Teil|Abschnitt|Kapitel|S\.|GVBl\.|BGBl\.|ABl\.)"
    r"\s*(?:[IVX]+\s+|[LC],?\s+)?(?:[\d./]+\s*(?:,|und|bis|sowie|oder)\s*)*$")
# Ein Datum nach „vom“ ist die Fassung einer Norm, wenn davor nur ihre Bezeichnung steht
# („Verordnung (EU) Nr. 1407/2013 der Kommission vom …“) und kein „bis“ folgt.
_FASSUNG = re.compile(
    # Auch Zusammensetzungen („Durchführungsverordnung“, „Haushaltsgesetz“, „Neufassung“,
    # „Landesverfassung“), aber nicht „Erfassung“.
    r"(?:\w*(?:[Bb]ekanntmachung|[Vv]erordnung|[Gg]esetz(?:es)?|[Ee]rlass(?:es)?)"
    r"|\w*(?<![Ee]r)[Ff]assung|\w*[Vv]erfassung|\bLHO|\bVVG?)"
    r"(?:\s+(?:\(EU\)|\(EG\)|Nr\.|Nummer|[\d/]+|der|des|Kommission|Rates|Europäischen|"
    r"Parlaments|und|Landes|Brandenburg))*\s+vom\s*$")
# Fundstellen in Klammern („(ABl. L 193 vom 1.7.2014, S. 1)“, „(GVBl. I/99, [Nr. 08], S. 106)“)
# tragen keinen Fakt der Richtlinie.
_NORMZITAT_KLAMMER = re.compile(r"\([^()]*\b(?:ABl|GVBl|BGBl)\.[^()]*\)")
_MILLION = re.compile(
    r"\s*(Mio\b\.?|Millionen\b|Million\b|Mrd\b\.?|Milliarden\b|Milliarde\b|Tsd\b\.?|Tausend\b)")


def _behoerdenschluessel(text):
    """Genitiv weg: „des Ministeriums für X“ nennt dasselbe Ministerium wie „das Ministerium“."""
    return re.sub(r"\b(ministerium|landesamt|bundesamt|landesbetrieb|landesverwaltungsamt)e?s\b",
                  r"\1", _norm(text))


def _zahlschluessel(zahl, faktor=1):
    """„2.500,00“, „2 500“ und 2500 auf dieselbe Form bringen; „1,5“ mit Faktor 10⁶."""
    ganz, _, rest = re.sub(r"[ .\u202f\u00a0]", "", str(zahl)).partition(",")
    return _zahlwertschluessel(float(f"{ganz}.{rest or 0}") * faktor)


def _zahlwertschluessel(wert):
    """Eine Zahl als Schlüssel: ganze Zahlen ohne Nachkommastellen, sonst ohne Endnullen."""
    wert = round(float(wert), 6)
    return str(int(wert)) if wert.is_integer() else f"{wert:.6f}".rstrip("0").rstrip(".")


def _wertschluessel(wert):
    """Zahlschlüssel eines Angabewerts, ohne Umweg über Text (1234.56, Listen; keine bool)."""
    if isinstance(wert, bool):
        return set()
    if isinstance(wert, (int, float)):
        return {("zahl", _zahlwertschluessel(wert))}
    if isinstance(wert, list):
        return set().union(*(_wertschluessel(x) for x in wert)) if wert else set()
    return set()
_FAKT_BEHOERDE = re.compile(
    r"\b(?:Landesamt|Bundesamt|Ministerium|Landesanstalt|Landesbetrieb|Landesverwaltungsamt|"
    r"Investitionsbank)(?:\s+(?:für|des|der|und)\s+[A-ZÄÖÜ][\w-]*)+")


def _fakten(satz):
    """Daten, Zahlen und Behörden in einem Satz, je mit Vergleichsschlüssel."""
    fakten = []
    satz = _NORMZITAT_KLAMMER.sub(lambda m: " " * len(m.group(0)), satz)
    rest = satz
    for m in _FAKT_DATUM.finditer(satz):
        if m.group(1):
            tag, monat, jahr = int(m.group(1)), _MONATE.index(m.group(2)) + 1, m.group(3)
        else:
            tag, monat, jahr = int(m.group(4)), int(m.group(5)), m.group(6)
        normdatum = (_FASSUNG.search(satz[:m.start()])
                     and not re.match(r"\s*bis\b", satz[m.end():]))
        if 1 <= monat <= 12 and not normdatum:
            fakten.append((m.group(0), ("datum", tag, monat, jahr)))
        rest = rest.replace(m.group(0), " " * len(m.group(0)))
    for m in _FAKT_ZAHL.finditer(rest):
        if _NORMVERWEIS.search(rest[:m.start()]):
            continue
        zahl = re.match(r"[\d .,\u202f\u00a0]*\d", m.group(0)).group(0)
        gross = _MILLION.match(rest, m.end())
        faktor = 1
        if gross:
            g = gross.group(1)
            faktor = 1e9 if g.startswith(("Mrd", "Milliard")) else 1e3 if g.startswith(("Tsd", "Tausend")) else 1e6
        fakten.append(((m.group(0) + (gross.group(0) if gross else "")).strip(),
                       ("zahl", _zahlschluessel(zahl, faktor))))
    for m in _FAKT_BEHOERDE.finditer(satz):
        fakten.append((m.group(0), ("behoerde", _behoerdenschluessel(m.group(0)))))
    return fakten


def _quellschluessel(quelltext):
    schluessel = {s for _, s in _fakten(quelltext)}
    # Zahlen der Angaben auch ohne Einheit und unabhängig vom Normverweis-Filter.
    schluessel |= {("zahl", _zahlschluessel(z))
                   for z in re.findall(r"\d+(?:[ .\u202f\u00a0]\d{3})*(?:,\d+)?", quelltext)}
    for m in re.finditer(r"(\d{4})-(\d{2})-(\d{2})", quelltext):
        schluessel.add(("datum", int(m.group(3)), int(m.group(2)), m.group(1)))
    return schluessel


_EINSCHRAENKUNG = re.compile(
    r"\b(?:nur|ausschließlich|lediglich|nicht|kein|keine|keinen|keiner|ausgeschlossen|"
    r"ausgenommen|mindestens|höchstens|maximal|sofern|soweit|vorausgesetzt)\b", re.I)


def _einschraenkung_ungedeckt(satz, quelle, quellwoerter):
    """Schränkt der Satz etwas ein, das weder in Angaben noch Musterbausteinen vorkommt?"""
    if not _EINSCHRAENKUNG.search(satz):
        return False
    woerter = set(re.findall(r"\w{5,}", _norm(_EINSCHRAENKUNG.sub(" ", satz))))
    if not woerter:
        return False
    gefunden = sum(1 for w in woerter if _wort_gedeckt(w, quelle, quellwoerter))
    return gefunden / len(woerter) < 0.5


def pruefe_text(text, bausteine, werte, felder=None, weitere=None):
    """Steht im Text etwas, das in keiner Angabe steht? (BF-05)

    Zwei Prüfungen, beide ohne Prozentzahl:

    - Fakten (Daten, Zahlen, Beträge, Behörden) müssen in einer Quelle stehen: den
      bestätigten Angaben dieses Abschnitts, denen anderer Abschnitte (`weitere`) oder den
      Musterbausteinen. Normzitate samt Fassungsdatum sind keine Fakten. Gemeldet wird, was
      das Modell aus keiner Quelle haben kann; sonst streicht die Nachbesserung Mustersätze.
    - Einschränkungen („nur“, „ausschließlich“, „nicht förderfähig“ …) müssen sich in Angaben
      oder Musterbausteinen wiederfinden; die Vorlage bringt eigene Ausschlüsse mit.

    Umformulierungen ohne Fakt und ohne Einschränkung werden nicht gemeldet.
    """
    nach_id = {f.get("id"): f for f in felder or []}
    quelltext = " ".join(
        f"{(nach_id.get(w['feld']) or {}).get('label') or ''} "
        f"{_klartext(w['wert'], nach_id.get(w['feld']))} {w['wert']}"
        for w in werte)
    quelltext += " " + " ".join(_klartext(w["wert"], None) for w in weitere or [])
    quelltext += " " + " ".join(t.get("text") or "" for t in bausteine)
    quelltext = behoerden.ausschreiben(quelltext)
    quelle = _quellschluessel(quelltext)
    for w in list(werte) + list(weitere or []):
        quelle |= _wertschluessel(w["wert"])
    behoerden_quelle = _behoerdenschluessel(quelltext)
    rahmen_woerter = set(re.findall(r"\w{5,}", _norm(quelltext)))
    rahmen_quelle = " ".join(sorted(rahmen_woerter))
    befunde, gemeldet = [], set()
    for zeile in (text or "").split("\n"):
        for satz in _satzteile(zeile.strip()):
            for fakt, schluessel in _fakten(satz):
                if schluessel in gemeldet:
                    continue
                gedeckt = (schluessel[1] in behoerden_quelle if schluessel[0] == "behoerde"
                           else schluessel in quelle)
                if not gedeckt:
                    gemeldet.add(schluessel)
                    befunde.append(f"„{fakt}“ steht nicht in Ihren Angaben: „{satz.strip()[:120]}“")
            if satz.strip() not in gemeldet and _einschraenkung_ungedeckt(
                    satz, rahmen_quelle, rahmen_woerter):
                gemeldet.add(satz.strip())
                befunde.append(f"Diese Einschränkung steht nicht in Ihren Angaben: "
                               f"„{satz.strip()[:120]}“")

    befunde += behoerden.pruefe(text)
    befunde += pruefe_fragmente(text)

    offen = sorted({m.group(0) for m in PLATZHALTER.finditer(text or "")})
    if offen:
        befunde.append(f"nicht gefüllte Platzhalter: {', '.join(offen)}")

    anweisungen = sorted({m.group(0) for m in REDAKTIONSHINWEIS.finditer(text or "")})
    if anweisungen:
        befunde.append(f"Redaktionshinweis der Vorlage im Text: {', '.join(anweisungen)}")
    return befunde


_LISTENPUNKT = re.compile(r"(?:\d{1,2}\.|[a-z]\)|[-•–*])\s+\S")
# Stichpunkt mit Aufzählungszeichen (BF-25). Anders als nummerierte Punkte braucht er kein
# Satzzeichen am Ende: Eine Überschrift beginnt nie mit „- ", eine Nummer „5.1" dagegen schon.
_STICHPUNKT = re.compile(r"[-•–*]\s+\S")
_NUMMER = re.compile(r"(\d{1,2})\.\s|([a-z])\)\s")


def _nummer(zeile):
    """Art und Wert der Listennummer: ("z", 2) für „2.“, ("b", "b") für „b)“, sonst None."""
    m = _NUMMER.match(zeile)
    if not m:
        return None
    return ("z", int(m.group(1))) if m.group(1) else ("b", m.group(2))


def _naechste_nummer(letzte, zeile):
    """Trägt `zeile` die Nummer nach der letzten ihrer Art, mit mindestens drei Wörtern Text?

    Ziffern und Buchstaben zählen getrennt („2.“ folgt auf „1.“, auch wenn dazwischen „a)“
    und „b)“ standen). Drei Wörter, weil eine kurze nummerierte Überschrift mit Punkt
    („8. Sonstige Bestimmungen.“) sonst als Listenpunkt durchginge.

    Bewusst hingenommen: Listenpunkte unter drei Wörtern nach einer Leerzeile werden weiter als
    Fragment gemeldet, und eine längere nummerierte Überschrift mit Punkt, die zufällig die
    nächste Nummer trägt („5. Art und Umfang der Zuwendung.“), gilt als Listenpunkt.
    """
    n = _nummer(zeile)
    if not n or n[0] not in letzte:
        return False
    v = letzte[n[0]]
    passt = n[1] == v + 1 if n[0] == "z" else ord(n[1]) == ord(v) + 1
    # Nur der erste Satzteil: Klebt an der Überschrift ein Mustersatz, zählten sonst dessen Wörter.
    erster = next((t for t in _satzteile(zeile) if t.strip()), zeile)
    return passt and len(_NUMMER.sub("", erster.strip(), count=1).split()) >= 3


def pruefe_fragmente(text):
    """Steht im Text etwas, das kein Satz ist?

    Gemeint sind die Zwischenüberschriften der Musterrichtlinie, die beim Einlesen an ihrem
    Mustersatz kleben bleiben (siehe `SATZ_MINDESTWOERTER`). `pruefe_text` sieht sie nicht:
    sie tragen keinen Fakt und keine Einschränkung, und gedeckt sind sie ohnehin — sie
    stammen wörtlich aus einem Musterbaustein.

    Zwei Formen, beide aus dem Durchlauf vom 24.09.2026:

    - Am Ende von Abschnitt 8 eine dreiwörtrige Überschrift OHNE Satzzeichen.
    - In Abschnitt 7 eine zweiwörtrige MIT Punkt; ein Satz mit Regelungsgehalt ist sie nicht.
    """
    def ist_satz(stueck):
        # Ein Satz endet auf ein Satzzeichen UND trägt genug Wörter. Beides ist nötig:
        # die eine Überschrift scheitert am fehlenden Satzzeichen, die andere trägt einen
        # Punkt und scheitert allein an der Wortzahl.
        if not re.search(r"[.!?]$", stueck):
            return False
        woerter = stueck.split()
        if len(woerter) >= SATZ_MINDESTWOERTER:
            return True
        # Kürzere Sätze zählen mit gebeugtem Verb (BF-03); Überschriften haben keins.
        return len(woerter) >= 3 and any(
            w.strip(".,;:!?").lower() in _FINITE_VERBEN for w in woerter)

    stuecke, befreit = [], set()
    zeilen = [z.strip() for z in (text or "").strip().split("\n")]
    in_liste = liste_offen = False
    letzte = {}
    for i, zeile in enumerate(zeilen):
        teile = [t.strip() for t in _satzteile(zeile) if t.strip()]
        if not teile:
            # Eine Leerzeile beendet die Aufzählung, wenn ihr letzter Punkt abgeschlossen ist —
            # sonst ginge eine nummerierte Überschrift danach als Listenpunkt durch. Außer die
            # nächste Zeile zählt weiter: Listen mit Punkt und Leerzeile zwischen den Punkten.
            naechste = next((z for z in zeilen[i + 1:] if z), "")
            in_liste = in_liste and (liste_offen or _naechste_nummer(letzte, naechste))
            if not in_liste:
                letzte = {}
            continue
        naechste = next((z for z in zeilen[i + 1:] if z), "")
        # Aufzählung: Einleitung mit gebeugtem Verb und Doppelpunkt, darauf Listenpunkte mit
        # „,“, „;“ oder „.“ am Ende. Befreit ist nur das Stück mit dem Doppelpunkt, und nur mit
        # gebeugtem Verb: Steht davor ein ganzer Satz („… gewährt. Die Festbeträge
        # betragen:“), ist er selbst ein Satz; eine Überschrift ohne Verb wird weiter gemeldet.
        einleitung = len(stuecke) + len(teile) - 1
        if (zeile.endswith(":") and _LISTENPUNKT.match(naechste)
                and any(w.strip(".,;:").lower() in _FINITE_VERBEN for w in teile[-1].split())):
            befreit.add(einleitung)
            in_liste = liste_offen = True
        elif in_liste and _STICHPUNKT.match(zeile):
            befreit.update(range(len(stuecke), len(stuecke) + len(teile)))
            liste_offen = True
        elif in_liste and _LISTENPUNKT.match(zeile) and re.search(r"[,;.]$", teile[0]):
            befreit.add(len(stuecke))
            liste_offen = bool(re.search(r"[,;]$", teile[-1]))
            n = _nummer(zeile)
            if n:
                letzte[n[0]] = n[1]
        else:
            in_liste = False
            letzte = {}
        stuecke.extend(teile)
    # Nur dort, wo der Abschnitt überhaupt aus Sätzen besteht.
    #
    # Ein Text ganz ohne Satz ist kein Regelungstext, sondern eine Formel — die Schlussformel
    # „Potsdam, den 1. Januar 2027 / Ministerium … / Im Auftrag" besteht aus nichts anderem.
    # Sie wird wörtlich übernommen und hat mit diesem Wächter nichts zu tun.
    if not any(ist_satz(s) for s in stuecke):
        return []
    return [f"kein vollständiger Satz, vermutlich eine Zwischenüberschrift aus der Vorlage: "
            f"„{s[:120]}“" for i, s in enumerate(stuecke) if i not in befreit and not ist_satz(s)]


# Abschnitte, die wörtlich übernommen werden — ohne Modellaufruf.
#
# Präambel, Sonstiges und Schlussformel haben keine Musterbausteine und nichts zu
# formulieren: was die Bearbeiterin dort schreibt, IST der Text. Ein Modell könnte hier nur
# umformulieren, und umformulieren heißt hier verfälschen — „Potsdam, den 1. Januar 2027"
# verträgt keine Verbesserung.
#
# Liefe `bauen` nur über `range(1, 9)`, fehlten diese drei: Die Schlussformel wäre im
# Formular bestätigt, im Prüfvermerk als vollständig geführt — und in der Word-Datei
# ersatzlos weg.
_WOERTLICH = {0, 9, 10}

# Felder, die im Dokument schon woanders stehen und im Abschnittstext nur doppelt wären.
_NICHT_IN_DEN_TEXT = {"title"}


def _woertlicher_abschnitt(entwurf, abschnitt_nr, felder=None):
    """Einen wörtlichen Abschnitt zusammensetzen. Ergibt (text, nachweis)."""
    werte = bestaetigte_werte(entwurf, abschnitt_nr)
    nach_id = {f.get("id"): f for f in felder or []}
    absaetze = [str(_klartext(w["wert"], nach_id.get(w["feld"]))).strip()
                for w in werte if w["feld"] not in _NICHT_IN_DEN_TEXT]
    text = "\n\n".join(a for a in absaetze if a)
    if not text:
        return "", {"uebersprungen": "keine bestätigten Angaben", "begruendungen": [],
                    "befunde": [], "modelle": []}
    return text, {
        "begruendungen": begruendungen(entwurf, abschnitt_nr),
        "verwendete_bausteine": [], "offene_platzhalter": [],
        # Keine Prüfung, und das ist kein Versäumnis: geprüft wird, ob das Modell von den
        # Angaben abgewichen ist. Hier war kein Modell beteiligt.
        "befunde": [], "modelle": [], "woertlich": True,
    }


# Abschnitte, in denen eine Landesrichtlinie die ELER/GAK-Mustersätze zusätzlich bekommt.
# Verfahren: Die Landes-Vorlage regelt unvollständige und verspätete Anträge nicht, die
# ELER/GAK-Vorlage schon; die Testerin hat sie dafür ausdrücklich empfohlen (BF-23).
_GAK_ERGAENZUNG = {7}


def satzrahmen(entwurf, abschnitt_nr, nur_landesrecht=True):
    """Mustersätze für den Richtlinientext je nach Finanzierungsquelle.

    GAK: die ELER/GAK-Musterrichtlinie. Land: die Landes-Musterrichtlinie, im Verfahren
    ergänzt um die ELER/GAK-Sätze. Fehlt die ELER/GAK-Datei, bleibt es bei der Landes-Vorlage.
    Nur für den Richtlinientext; Prüfmodus und Feldvorschläge nehmen weiter `vorschlag.rahmen`.
    """
    land = vorschlag.rahmen(abschnitt_nr, nur_landesrecht)
    gak = vorschlag.rahmen(abschnitt_nr, nur_landesrecht, pfad=musterbausteine.ZIEL_GAK)
    if not gak:
        return land
    if (entwurf.get("profile") or {}).get("gak"):
        return gak
    if abschnitt_nr in _GAK_ERGAENZUNG:
        return land + [{**t, "nummer": f"ELER/GAK {t['nummer']}"} for t in gak]
    return land


# BF-25: Abschnitte, in denen Aufzählungen üblich sind — Fördergegenstände, Empfängerkreis,
# Beträge, Nebenbestimmungen. Anderswo (Zweck, Voraussetzungen, Verfahren) trägt jede Zeile
# eine eigene Regelung, und Stichpunkte nähmen ihr den Satz.
STICHPUNKT_ABSCHNITTE = {2, 3, 5, 6}
AUFZAEHLUNG = ("stichpunkte", "fliesstext")
_STICHPUNKTZEILE = re.compile(r"^\s*[-•–*]\s+\S", re.M)


def aufzaehlung_regel(abschnitt_nr, modus="stichpunkte"):
    """Die Regel zu Aufzählungen für den Prompt dieses Abschnitts."""
    if modus == "stichpunkte" and abschnitt_nr in STICHPUNKT_ABSCHNITTE:
        return ("Aufzählungen von mehreren gleichartigen Gliedern (etwa Fördergegenstände, "
                "Zuwendungsempfangende, Beträge, Nebenbestimmungen) als Stichpunkte: ein "
                "einleitender Satz mit Doppelpunkt, darunter je Glied eine eigene Zeile, die "
                "mit „- “ beginnt; nach der Liste eine Leerzeile. Einzelne Regelungen bleiben "
                "ganze Sätze.")
    return "Keine Aufzählungszeichen; Aufzählungen stehen im Satz."


def pruefe_aufzaehlung(text, abschnitt_nr, modus="stichpunkte"):
    """Stichpunkte, wo keine hingehören. Fest geprüft, weil das Modell die Wahl übergehen kann."""
    if not _STICHPUNKTZEILE.search(text or ""):
        return []
    if modus == "stichpunkte" and abschnitt_nr in STICHPUNKT_ABSCHNITTE:
        return []
    grund = ("gewählt ist Fließtext" if modus == "fliesstext"
             else "in diesem Abschnitt stehen Regelungen als ganze Sätze")
    return [f"Stichpunkte im Text, aber {grund}: die Aufzählung als Satz schreiben."]


def abschnitt_bauen(entwurf, abschnitt_nr, titel=None, nur_landesrecht=True, felder=None,
                    aufzaehlung="stichpunkte"):
    """Einen Abschnitt ausformulieren. Ergibt (text, nachweis).

    `felder`: die Felddefinitionen des Abschnitts aus `packages/shared`. Sie werden nur für
    die Prüfung auf verworfene Optionen gebraucht und sind deshalb freiwillig — fehlen sie,
    entfällt diese eine Prüfung, der Rest läuft.
    """
    if abschnitt_nr in _WOERTLICH:
        return _woertlicher_abschnitt(entwurf, abschnitt_nr, felder)

    bausteine = satzrahmen(entwurf, abschnitt_nr, nur_landesrecht)
    werte = bestaetigte_werte(entwurf, abschnitt_nr)

    # Ohne bestätigte Angaben wird nichts geschrieben. Ein Abschnitt allein aus
    # Musterbausteinen wäre die Musterrichtlinie, nicht diese Richtlinie — und er sähe
    # fertig aus, ohne es zu sein.
    if not werte:
        return "", {"uebersprungen": "keine bestätigten Angaben", "begruendungen": [],
                    "befunde": [], "modelle": []}

    prompt = loader.load(
        "richtlinie_abschnitt",
        baustein_nr=abschnitt_nr,
        baustein_titel=titel or f"Abschnitt {abschnitt_nr}",
        musterbausteine=_bausteine_text(bausteine),
        # Die Werte stammen aus einer Chat-Eingabe und sind damit Fremdtext im Prompt —
        # dieselbe Absicherung wie in vorschlag.py und rag_query.py.
        werte=sanitize_and_wrap(_werte_text(werte, felder), tag_name="angaben",
                                max_length=50000).wrapped_content,
        # Die leeren Felder ausdrücklich benennen. Das Modell sah bisher nur, WAS da ist —
        # und ergänzte zu einem leeren Feld bereitwillig den Musterbaustein, weil dessen
        # Aufzählung vollständig und passend aussah. Die Regel dagegen steht im Prompt seit
        # jeher; ihr fehlte nur die Liste, auf die sie sich beziehen kann.
        ohne_angabe=_ohne_angabe_text(werte, felder),
        aufzaehlung=aufzaehlung_regel(abschnitt_nr, aufzaehlung),
    )
    weitere = [w for nr in (entwurf.get("sections") or {}) if str(nr) != str(abschnitt_nr)
               for w in bestaetigte_werte(entwurf, nr)]

    def pruefen(text):
        return (pruefe_text(text, bausteine, werte, felder, weitere=weitere)
                + pruefe_verworfene_optionen(text, felder, werte, bausteine)
                + pruefe_fehlende_werte(text, felder, werte)
                + pruefe_selbstbezeichnung(text, werte)
                + pruefe_aufzaehlung(text, abschnitt_nr, aufzaehlung))

    t0 = time.monotonic()
    verlauf = [{"role": "system", "content": prompt.system},
               {"role": "user", "content": prompt.user}]
    modelle, bester = [], None

    # Nachbessern statt nur melden.
    #
    # Die Wächter fanden im Durchlauf vom 22.09.2026 alles Richtige — einen Abschnitt ohne
    # den bestätigten Fördergegenstand, einen Festbetragssatz trotz Anteilfinanzierung — und
    # der fehlerhafte Text blieb trotzdem stehen. Ein Befund, den nur ein Mensch beheben
    # kann, verschiebt die Arbeit, statt sie abzunehmen.
    #
    # Die Befunde sind zeichengenau und damit als Auftrag brauchbar: sie benennen, welcher
    # bestätigte Wert fehlt und welche verworfene Option im Text steht. Genau das geht zurück
    # ans Modell.
    #
    # Behalten wird der bessere Versuch, nicht der letzte. Ein zweiter Durchgang kann etwas
    # anderes kaputtmachen, und ein Nachbesserungsschritt darf das Ergebnis nie
    # verschlechtern.
    for versuch in range(NACHBESSERUNG_VERSUCHE + 1):
        antwort, modell = chat(verlauf, temperature=0, mit_modell=True)
        modelle.append(modell)
        try:
            daten = json.loads(re.sub(r"^```(?:json)?|```$", "", (antwort or "").strip(),
                                      flags=re.M))
        except json.JSONDecodeError as e:
            if bester:
                break
            return "", {"fehler": f"Antwort war kein JSON: {e}", "begruendungen": [],
                        "befunde": [], "modelle": modelle,
                        "dauer_s": round(time.monotonic() - t0, 1)}

        text = (daten.get("text") or "").strip()
        befunde = pruefen(text)
        if bester is None or len(befunde) < len(bester[2]):
            bester = (text, daten, befunde)
        if not befunde or versuch == NACHBESSERUNG_VERSUCHE:
            break
        verlauf = verlauf + [
            {"role": "assistant", "content": antwort or ""},
            {"role": "user", "content":
                "Die Nachprüfung hat an deinem Abschnitt Folgendes beanstandet:\n\n"
                + "\n".join(f"- {b}" for b in befunde)
                + "\n\nSchreibe den Abschnitt erneut und behebe genau diese Punkte. "
                  "Es gelten unverändert dieselben Quellen: Musterbausteine als Satzrahmen, "
                  "bestätigte Angaben als Inhalt. Erfinde nichts hinzu, um einen Punkt zu "
                  "erledigen — fehlt dir eine Angabe, lass die Stelle weg. Antworte wieder "
                  "ausschließlich im vorgegebenen JSON-Schema."},
        ]

    text, daten, befunde = bester
    return text, {
        "begruendungen": begruendungen(entwurf, abschnitt_nr),
        "verwendete_bausteine": daten.get("verwendete_bausteine") or [],
        "offene_platzhalter": daten.get("offene_platzhalter") or [],
        "befunde": befunde,
        "modelle": modelle,
        "dauer_s": round(time.monotonic() - t0, 1),
    }


def bauen(entwurf, abschnitte=range(0, 11), titel=None, nur_landesrecht=True, felder=None,
          aufzaehlung="stichpunkte"):
    """Die ganze Richtlinie. Ergibt {abschnitte: [...], befunde: [...]}."""
    raus, alle_befunde = [], []
    for nr in abschnitte:
        text, nachweis = abschnitt_bauen(entwurf, nr, (titel or {}).get(nr),
                                         nur_landesrecht, (felder or {}).get(nr),
                                         aufzaehlung=aufzaehlung)
        raus.append({"nr": nr, "text": text, **nachweis})
        alle_befunde += [f"Abschnitt {nr}: {b}" for b in nachweis.get("befunde", [])]
    return {"abschnitte": raus, "befunde": alle_befunde}


def main():
    p = argparse.ArgumentParser(description="Richtlinie aus einem Entwurf bauen.")
    p.add_argument("--entwurf", required=True, help="JSON-Datei mit dem RichtlinieDraft")
    p.add_argument("--abschnitt", type=int, help="nur dieser Abschnitt")
    args = p.parse_args()

    entwurf = json.loads(Path(args.entwurf).read_text(encoding="utf-8"))
    nummern = [args.abschnitt] if args.abschnitt else range(0, 11)
    ergebnis = bauen(entwurf, nummern)

    for a in ergebnis["abschnitte"]:
        print(f"\n{'=' * 70}\nABSCHNITT {a['nr']}")
        if a.get("uebersprungen"):
            print(f"  übersprungen: {a['uebersprungen']}")
            continue
        print(a["text"] or "(kein Text)")
        if a.get("begruendungen"):
            print("\n  Begründungen:")
            for b in a["begruendungen"]:
                herkunft = b.get("herkunft") or "?"
                mb = f", Musterbaustein {b['musterbaustein']}" if b.get("musterbaustein") else ""
                fs = f", {b['fundstelle']}" if b.get("fundstelle") else ""
                print(f"    {b['feld']}: aus {herkunft}{mb}{fs}")
                if b.get("pruefungen"):
                    print(f"      geprüft: {', '.join(b['pruefungen'])}")
    if ergebnis["befunde"]:
        print(f"\n{'=' * 70}\nBEFUNDE")
        for b in ergebnis["befunde"]:
            print(f"  - {b}")


if __name__ == "__main__":
    main()
