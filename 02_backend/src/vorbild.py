"""Welche Richtlinie aus dem Bestand die Bearbeiterin als Vorbild nennt (BF-14).

Fest geprüft, ohne Modell: Eine Fehlerkennung schiebt eine fremde Richtlinie nach vorn, und das
muss sich nachvollziehen lassen. Gelesen wird nur, was die Bearbeiterin selbst geschrieben hat —
in Text des Werkzeugs stehen Fundstellen, und ein Vorschlag würde sich sonst selbst zum Vorbild.

Erkannt wird
- der Kurzname oder ein Alias wörtlich, oder der Name im selben Wort wie „Richtlinie“/„RL“
  („Bienenweiderichtlinie“, „Bienenweide-RL“) — auch ohne Bezugswort („Nimm die RL
  Bienenweide“), außer der Satz spricht von der eigenen Richtlinie („unsere …“, „heißt …“);
- sonst die Namenswörter nahe an einem „Richtlinie“/„RL“, VOR dem ein Bezugswort steht
  („wie“, „nach“, „orientieren“, „als Vorlage“ …): bis zu FENSTER Wörter danach (förmliche
  Titel) oder drei davor („der für die Bienenweide geltenden Richtlinie“). Das Fenster endet an
  Komma, „nur“, „aber“: In „wie die Streuobstrichtlinie, nur für die Bienenweide“ ist die
  Bienenweide das eigene Thema. Ein „Richtlinie“ ohne Bezugswort davor („Die Richtlinie zur
  Bienenweide soll wie …“) beschreibt den eigenen Entwurf.
Die Bearbeiterin zitiert nicht nach Register; eingeführte Kurzformen gibt es bei
Landesrichtlinien meist nicht. Selbstbezüge („diese/unsere/neue …richtlinie“) fallen vorher
aus dem Satz.

Nur Einträge mit `art: richtlinie`: Nebenbestimmungen und Verwaltungsvorschriften gelten
ohnehin, ein Vorbild sind sie nicht. Verneinte Nennungen („nicht wie …“) werden nicht erkannt;
das Werkzeug bevorzugt nur und sagt es an, entscheiden tut die Bearbeiterin.
"""
import re

import adressierung
import profilfilter
from retrieval import hybrid_search

# Satzgrenze, außer nach Abkürzungen und Einzelbuchstaben („Nr. 3“, „z. B.“): sonst stehen
# „Richtlinie“ und Name in zwei Teilsätzen. Dieselbe Liste wie ABKUERZUNGEN in shared (Test).
ABKUERZUNGEN = frozenset({"nr", "abs", "bzw", "ggf", "gem", "art", "ziff", "buchst", "lit", "vgl",
                          "ca", "mio", "mrd", "tsd", "usw", "evtl", "inkl", "zzgl", "max", "min"})
_GRENZE = re.compile(r"[.!?]\s+|\n+")
_LETZTES_WORT = re.compile(r"([A-Za-zÄÖÜäöüß]+)\.$")


def _saetze(text):
    saetze, anfang = [], 0
    for m in _GRENZE.finditer(text):
        stueck = text[anfang:m.start() + 1]
        davor = _LETZTES_WORT.search(stueck)
        # Ein Zeilenumbruch trennt immer: Dort endet eine Chatnachricht, auch nach „usw.“.
        # Sonst nicht nach Abkürzung, Einzelbuchstabe oder Zahl („vom 12. März“), wie in shared.
        if m.group().startswith(".") and "\n" not in m.group() and (
                re.search(r"\d\.$", stueck) or (davor and (
                    len(davor.group(1)) == 1 or davor.group(1).lower() in ABKUERZUNGEN))):
            continue
        saetze.append(text[anfang:m.start() + 1])
        anfang = m.end()
    saetze.append(text[anfang:])
    return [s for s in saetze if s.strip()]

_WORT = re.compile(r"[A-Za-zÄÖÜäöüß]+")
_RICHTLINIE = re.compile(r"richtlinie", re.IGNORECASE)
_RL = re.compile(r"\bRL\b")
# Ohne Bezugswort beschreibt „Die Richtlinie soll Streuobst fördern“ den EIGENEN Entwurf, und
# eine gleichnamige Richtlinie des Bestands würde ungefragt zum Vorbild.
# „nach dieser Richtlinie“, „eine neue Bienenweiderichtlinie“: Selbstbezug auf den Entwurf, der
# gerade entsteht. Er wird aus dem Satz gestrichen; was danach noch genannt ist, zählt.
_SELBST = re.compile(r"\b(diese[rnms]?|unsere[rnms]?|neue[rnms]?|eigene[rnms]?)\s+[\wäöüß-]*richtlinie",
                     re.IGNORECASE)
# Nicht „aus der“: „Förderung aus der X-Richtlinie ausgeschlossen“ ist Abgrenzung, kein Vorbild.
# „Vorlage“ und „Beispiel“ nur fest verbunden: Allein heißen sie in Förderrichtlinien meist
# Einreichen von Unterlagen bzw. „beispielsweise“.
_BEZUG = re.compile(r"\b(wie|nach|vorbild\w*|orientier\w*|anlehn\w*|angelehnt|analog|entsprechend|gemäß|"
                    r"übernehm\w*|übernommen|als vorlage|als beispiel|ähnlich\w*|vergleichbar\w*|"
                    r"heranzieh\w*|herangezogen|übertrag\w*|zugrunde)\b",
                    re.IGNORECASE)
_TOKEN = re.compile(r"\S+")
# Wie viele Wörter nach „Richtlinie“ der Name stehen darf: Der förmliche Titel „Richtlinie über
# die Gewährung von Zuwendungen zur Förderung der Bienenweide“ braucht neun.
FENSTER = 12
_STOPP = re.compile(r"^(nur|aber|sondern|jedoch)$", re.IGNORECASE)
_EIGEN = re.compile(r"\b(heißt|lautet|betitelt)\b", re.IGNORECASE)


def _ist_nennung(w):
    return bool(_RICHTLINIE.search(w) or _RL.search(w))


def _namensfenster(satz):
    """Je „…richtlinie“/„RL“ mit Bezugswort davor (seit der vorigen Nennung): drei Wörter davor,
    das Wort selbst und bis zu FENSTER danach, bis Komma oder „nur/aber“."""
    t = _TOKEN.findall(satz)
    fenster, seit = [], 0
    for i, w in enumerate(t):
        if not _ist_nennung(w):
            continue
        if _BEZUG.search(" ".join(t[seit:i])):
            nach = []
            if not w.endswith((",", ";", ":")):
                for x in t[i + 1:i + 1 + FENSTER]:
                    if _STOPP.match(x):
                        break
                    nach.append(x)
                    if x.endswith((",", ";", ":")):
                        break
            fenster.append(" ".join(t[max(seit, i - 3):i] + [w] + nach))
        seit = i + 1
    return fenster


# Wie viele Stücke je Richtlinie in die Punkte eingehen. Ohne Grenze gewinnt die längste
# Richtlinie mit vielen schwachen Treffern gegen eine kurze mit wenigen starken.
STUECKE_JE_RICHTLINIE = 3


def aehnliche_richtlinien(thema, foerderprofil=None, anzahl=3):
    """Die Richtlinien des Bestands, die dem Thema am nächsten sind: [{datei, kurzname, punkte}].

    R-039: Die Testerin nannte kein Vorbild und erwartete trotzdem, dass das Werkzeug die
    naheliegende Richtlinie heranzieht. Es schlägt deshalb vor — drei, weil Platz 1 und 2 bei
    manchen Entwürfen dicht beieinander liegen — und die Bearbeiterin wählt.

    Punkte: Σ 1/(Rang+1) über die besten Stücke je Richtlinie. Holdout gilt wie in jeder Suche.
    Bei einem Landesentwurf (ohne GAK) fallen EU-kofinanzierte Richtlinien weg, wie an den
    EU-Feldern (BF-18/19).
    """
    if not (thema or "").strip():
        return []
    reg = adressierung.register()
    eu = profilfilter.eu_quellen() if foerderprofil and not foerderprofil.get("gak") else set()
    # Ohne Begrenzung je Dokument: Die Punkte unten zählen selbst bis STUECKE_JE_RICHTLINIE.
    treffer = hybrid_search(thema, top_k=20, rerank=False, nur_arten=["richtlinie"], je_dokument=0)
    je, zaehler = {}, {}
    for rang, p in enumerate(treffer):
        q = (p.payload or {}).get("quelle")
        if q not in reg or reg[q].get("art") != "richtlinie" or q in eu:
            continue
        if zaehler.get(q, 0) >= STUECKE_JE_RICHTLINIE:
            continue
        zaehler[q] = zaehler.get(q, 0) + 1
        je[q] = je.get(q, 0.0) + 1 / (rang + 1)
    beste = sorted(je.items(), key=lambda x: -x[1])[:anzahl]
    return [{"datei": q, "kurzname": reg[q].get("kurzname") or q, "punkte": round(w, 2)}
            for q, w in beste]


def gewaehlte(datei, reg=None):
    """{Dateiname: Kurzname} der gewählten Vergleichsrichtlinie — nur eine Richtlinie des Registers."""
    reg = adressierung.register() if reg is None else reg
    e = reg.get(datei or "")
    return {datei: e.get("kurzname") or datei} if e and e.get("art") == "richtlinie" else {}


def namenswoerter(kurzname):
    """Unterscheidende Wörter des Kurznamens. Kürzel aus Großbuchstaben bleiben, sonst ab 4 Buchstaben."""
    return [w for w in _WORT.findall(kurzname or "")
            if w.lower() not in ("rl", "richtlinie")
            and (len(w) >= 4 or (len(w) >= 2 and w.isupper()))]


def _kommt_vor(wort, satz):
    # Kürzel nur als ganzes Wort mit Groß/Klein: „EBI“ steht sonst in „Gebiet“.
    if wort.isupper():
        return re.search(rf"(?<![A-Za-zÄÖÜäöüß]){re.escape(wort)}(?![A-Za-zÄÖÜäöüß])", satz) is not None
    # Sonst als Wortteil: Komposita und Beugung („Bienenweiderichtlinie“, „der Bienenweide“).
    return wort.lower() in satz.lower()


def genannte_vorbilder(text, reg=None):
    """{Dateiname: Kurzname} der Richtlinien, die `text` als Vorbild nennt."""
    if not text:
        return {}
    reg = adressierung.register() if reg is None else reg
    # Der Selbstbezug fällt aus dem Satz, nicht der ganze Satz: „Wie in der X-Richtlinie gilt
    # nach dieser Richtlinie …“ nennt X weiterhin.
    saetze = []
    for s in _saetze(text):
        b = _SELBST.sub(" ", s)
        # Eindeutige Nennungen (wörtlich, im selben Wort) gelten ohne Bezugswort — außer der
        # Satz spricht von der eigenen Richtlinie und nennt keinen Bezug.
        eindeutig_ok = not (_SELBST.search(s) or _EIGEN.search(s)) or bool(_BEZUG.search(b))
        saetze.append((b, eindeutig_ok))
    klein = [b.lower() for b, ok in saetze if ok]
    worte = [w for b, ok in saetze if ok for w in _TOKEN.findall(b) if _ist_nennung(w)]
    fenster = [f for b, _ in saetze for f in _namensfenster(b)]
    treffer = {}
    for datei, e in reg.items():
        if e.get("art") != "richtlinie":
            continue
        namen = [e.get("kurzname") or ""] + list(e.get("aliase") or [])
        kurz = e.get("kurzname") or datei
        woerter = namenswoerter(e.get("kurzname"))
        if (any(len(n) >= 4 and n.lower() in k for n in namen for k in klein)
                or (woerter and any(all(_kommt_vor(x, w) for x in woerter) for w in worte))
                or (woerter and any(all(_kommt_vor(x, f) for x in woerter) for f in fenster))):
            treffer[datei] = kurz
    return treffer
