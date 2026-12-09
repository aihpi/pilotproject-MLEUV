"""Echte Sitzungen nachspielen und auswerten (#23).

Etappe 1 „fest“: Die heutigen Prüfregeln laufen über die Richtlinientexte, die auf dem Cluster
erzeugt wurden, und werden mit den Befunden verglichen, die die Regeln damals gemeldet haben.
Nur Texte, die zum gespeicherten Stand der Angaben passen; ohne Musterbausteine, wie auf dem
Cluster. Derselbe Text, alte gegen neue Regeln, ohne Modellaufruf.

Etappe 2 „vorschlag“: Je Entwurf und Abschnitt wird „Vorschlag holen“ ausgelöst, mit allen
anderen bestätigten Angaben der Testerin und einem ganz geleerten Abschnitt. Verglichen werden
die Werte mit ihren und die Fundstellen mit den Bestätigungen. Je Arm startet das Skript einen
eigenen Python-Dienst und eine eigene Node-API; die Arme unterscheiden sich nur in den
Schaltern des Dienstes (Profilfilter hart/weich/aus, Ebenenfilter), Eingabe und Sichtbarkeit
bleiben gleich. Dazu die Kriterien `fundstellen_kriterium` der Befunde BF-17/18/19.

Eingaben (Cluster-Entwürfe, Rückmeldungen) werden nur gelesen. Ergebnisse, Entwurfskopien und
Protokolle landen unter `02_backend/.data/nachspielen/` (gitignored, für Agents gesperrt); ein
Zahlenbericht ohne Texte, Dateinamen und Entwurfskennungen zusätzlich unter
`.pruefung/nachspielen-<etappe>.md`.

    python src/nachspielen.py fest
    python src/nachspielen.py vorschlag [--nur-bestaetigungen] [--arme hart aus weich ebenen] [--laeufe 3]
"""
import argparse
import copy
import functools
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path

import yaml

import messung
import musterbausteine
import profilfilter
from korpusordner import ELER_ORDNER, ordner_von
import retrieval
from vorschlag import EU_FELDER, rahmen, _rahmen_text
import richtlinie
import vorbild
from config import BASE, COLLECTION, HOLDOUT_DATEIEN

ERGEBNISSE = Path(BASE) / ".data" / "nachspielen"
WURZEL = Path(BASE).parent
_WOERTLICH = {0, 9, 10}

# Felder, über die die Node-API die Suche eingrenzt (PROFILFELDER in apps/api/src/server.ts;
# ein Test hält beide gleich). Gebraucht für `eingrenzung`.
PROFILFELDER = {"legalBasis", "financingType", "financingForm", "recipients", "payment",
                "eligibleBasis"}

# Arm → (mit Chat-Verlauf, Schalter des Dienstes). „aus“ entspricht dem Cluster bisher.
def _schalter(profil, ebenen="aus", felder="alle"):
    return {"PROFILFILTER": profil, "EBENENFILTER": ebenen, "FILTERFELDER": felder}


ARME = {
    "hart": (True, _schalter("hart")),
    "aus": (True, _schalter("aus")),
    "weich": (True, _schalter("weich")),
    "ebenen": (True, _schalter("aus", ebenen="an")),
    "weich_ebenen": (True, _schalter("weich", ebenen="an")),
    "feld_weich": (True, _schalter("weich", felder="feld")),
    "feld_hart": (True, _schalter("hart", felder="feld")),
    "ohne_chat": (False, _schalter("hart")),
}
# Gelobte Stellen, die nichts beweisen: Die Richtlinie liegt selbst im Index (Zirkel).
ZIRKEL = {"BS-14"}

_ARTEN = [
    ("rueckhalt_alt", lambda m: m.startswith("Satz ohne Rückhalt")),
    ("fakt", lambda m: m.startswith("„") and "steht nicht in Ihren Angaben" in m),
    ("einschraenkung", lambda m: m.startswith("Diese Einschränkung")),
    ("fragment", lambda m: m.startswith("kein vollständiger Satz")),
    ("behoerde", lambda m: "ist falsch ausgeschrieben" in m),
    ("fehlend", lambda m: "ist bestätigt" in m
     and ("steht aber nicht im Text" in m or "kommt im Text aber nicht vor" in m)),
    ("platzhalter", lambda m: m.startswith("nicht gefüllte Platzhalter")),
    ("redaktion", lambda m: m.startswith("Redaktionshinweis")),
    ("verworfen", lambda m: "Der Text nennt" in m and "gewählt wurde aber" in m),
    ("selbstbezeichnung", lambda m: "Der Text bezeichnet sich als" in m),
]


def befundart(meldung):
    """Art eines Befunds nach seinem Wortlaut; ändert sich eine Meldung, hier nachziehen."""
    return next((art for art, passt in _ARTEN if passt(meldung)), "sonst")


def zaehlen(befunde):
    zahl = {}
    for b in befunde:
        art = befundart(b)
        zahl[art] = zahl.get(art, 0) + 1
    return zahl


def sicherer_pfad(pfad):
    """Nur unter dem ignorierten Ergebnisordner schreiben."""
    echt = Path(pfad).resolve()
    if not echt.is_relative_to(ERGEBNISSE.resolve()):
        raise ValueError(f"Ergebnisse nur unter {ERGEBNISSE}, nicht unter {echt}")
    return echt


# --- Felddefinitionen -------------------------------------------------------------------------

_EXPORT = ("import('./packages/shared/dist/index.js').then(m => console.log(JSON.stringify("
           "m.sections.flatMap(s => s.fields.map(f => ({abschnitt: Number(s.id), id: f.id, "
           "label: f.label, kind: f.kind, options: f.options, help: f.help, "
           "vorschlag: m.VORSCHLAGSFELDER.includes(f.id)}))))))")
FELDQUELLE = {"quelle": None}


@functools.lru_cache(maxsize=1)
def felddefinitionen():
    """Felder aus packages/shared, mit Auswahllisten.

    Ohne die Listen stünde für ein Auswahlfeld die Kennung statt der Beschriftung im Vergleich,
    und jede Auswahl gälte als im Text fehlend. Ohne Node bleibt eval/felder.json ohne Listen;
    `main` bricht dann ab, es sei denn, das ist ausdrücklich gewollt.
    """
    try:
        aus = subprocess.run(["node", "-e", _EXPORT], cwd=WURZEL / "01_frontend",
                             capture_output=True, text=True, timeout=60, check=True).stdout
        FELDQUELLE["quelle"] = "shared"
        return json.loads(aus)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        FELDQUELLE["quelle"] = "felder.json"
        try:
            alle = json.load(open(Path(BASE) / "eval" / "felder.json", encoding="utf-8"))
        except FileNotFoundError:
            return []
        return [{"abschnitt": f.get("abschnitt"), "id": fid, "label": f.get("label"),
                 "kind": f.get("kind")} for fid, f in alle.items()]


def _felder(nr):
    return [{k: v for k, v in f.items() if k != "abschnitt" and v is not None}
            for f in felddefinitionen() if f.get("abschnitt") == int(nr)]


def _feld(fid):
    return next((f for f in felddefinitionen() if f.get("id") == fid), {})


# --- Vergleiche -------------------------------------------------------------------------------

_MONATE = ["januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september",
           "oktober", "november", "dezember"]


def _iso(wert):
    s = str(wert or "").strip()
    if m := re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", s):
        return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}"
    if (m := re.fullmatch(r"(\d{1,2})\.\s*(\w+)\s+(\d{4})", s)) and m[2].lower() in _MONATE:
        return f"{m[3]}-{_MONATE.index(m[2].lower()) + 1:02d}-{int(m[1]):02d}"
    return s


def _kennung(wert, fid):
    """Beschriftung eines Auswahlfelds auf ihre Kennung abbilden."""
    for o in _feld(fid).get("options") or []:
        if str(wert).strip().lower() in (str(o.get("label")).lower(), str(o.get("value")).lower()):
            return o.get("value")
    return wert


def wert_gleich(ist, soll, art, feld=None):
    if isinstance(ist, list) != isinstance(soll, list) and art != "checkbox":
        return False
    if art == "checkbox" or isinstance(ist, list):
        ist_l = ist if isinstance(ist, list) else [ist]
        soll_l = soll if isinstance(soll, list) else [soll]
        return sorted(str(_kennung(x, feld)) for x in ist_l) == sorted(str(x) for x in soll_l)
    if art == "number":
        try:
            return float(ist) == float(soll)
        except (TypeError, ValueError):
            return False
    if art == "date":
        return _iso(ist) == _iso(soll)
    if art == "radio":
        return str(_kennung(ist, feld)) == str(soll)
    return str(ist).strip() == str(soll).strip()


def _woerter(text):
    return set(re.findall(r"\w{4,}", str(text or "").lower()))


# Felder, bei denen das Vorbild wirkt — wie VORSCHLAGSFELDER in packages/shared (Test).
VORSCHLAGSFELDER = frozenset({"requirements", "exclusions", "otherConditions", "eligibleBasis",
                              "eligibleCosts"})


def unterscheidende(wert, eigen, fremd, grund):
    """Wörter des Werts, die nur in `eigen` stehen — nicht im Vergleichskandidaten, nicht in den
    Angaben, nicht im Musterbaustein. Gemeinsame Themawörter zählen so nicht als Übernahme."""
    return (_woerter(wert) & eigen) - fremd - grund


@functools.lru_cache(maxsize=None)
def baustein_text(datei, nr):
    """Text der Stücke einer Datei in Baustein `nr` (nach parent_id entdoppelt) und die Zahl
    der Stücke dieser Datei ohne Baustein — die fehlen der Messung."""
    from qdrant_client import models
    filt = models.Filter(must=[models.FieldCondition(key="quelle", match=models.MatchValue(value=datei))])
    teile, gesehen, ohne, weiter = [], set(), 0, None
    while True:
        punkte, weiter = retrieval._c().scroll(COLLECTION, scroll_filter=filt, limit=256,
                                               offset=weiter, with_payload=True, with_vectors=False)
        for p in punkte:
            pl = p.payload or {}
            if pl.get("baustein") is None:
                ohne += 1
            elif int(pl["baustein"]) == int(nr) and pl.get("parent_id") not in gesehen:
                gesehen.add(pl.get("parent_id"))
                teile.append(pl.get("parent_text") or pl.get("text") or "")
        if weiter is None:
            return "\n".join(teile), ohne


@functools.lru_cache(maxsize=None)
def musterbaustein_text(nr):
    return _rahmen_text(rahmen(int(nr)))


def vorbildnaehe(f, vorschlaege):
    """Je Vorschlagsfeld: wie viele nur im Kandidaten 1 (k1) bzw. nur im Kandidaten 2 (k2)
    stehende Wörter der Wert enthält. Steigt k1 mit gewähltem Vorbild und k2 nicht, kommt die
    Regelung des Vorbilds im Wert an — nicht bloß das gemeinsame Thema."""
    kand = f.get("kandidaten") or []
    if not kand:
        return {}
    nr = int(f["nr"])
    t1 = _woerter(baustein_text(kand[0]["datei"], nr)[0])
    t2 = _woerter(baustein_text(kand[1]["datei"], nr)[0]) if len(kand) > 1 else set()
    e = f.get("entwurf") or {}
    bestaetigt = [str(fd.get("value")) for s in (e.get("sections") or {}).values()
                  for fd in (s.get("fields") or {}).values() if fd.get("confirmedByUser")]
    grund = (_woerter(" ".join(e.get("chatVerlauf") or [])) | _woerter(" ".join(bestaetigt))
             | _woerter(musterbaustein_text(nr)))
    return {fid: {"k1": len(unterscheidende(p.get("value"), t1, t2, grund)),
                  "k2": len(unterscheidende(p.get("value"), t2, t1, grund)),
                  "laenge": len(_woerter(p.get("value")))}
            for fid, p in vorschlaege.items() if fid in VORSCHLAGSFELDER and p.get("value")}


def wortueberdeckung(ist, soll):
    """Anteil der Wörter des Sollwerts, die im Istwert stehen."""
    s = _woerter(soll)
    return len(s & _woerter(ist)) / len(s) if s else 0.0


def fundstellen_abgleich(soll, geliefert, feld):
    """Wo der Abgleich scheitert: gleiche Datei, dazu gleicher Textanfang, dazu gleiches Feld.

    Positionen ab 1 über alle gelieferten Stellen; `feld_position` zählt nur die Stellen des
    Felds — so zeigt die Oberfläche sie (je Feld, ohne Kappung).
    """
    datei = Path(soll.get("datei") or "").name
    anfang = re.sub(r"\s+", " ", soll.get("text") or "").strip()[:60]

    def gleiche_datei(g):
        return Path(g.get("datei") or "").name == datei

    def mit_text(g):
        return gleiche_datei(g) and bool(anfang) and anfang in re.sub(r"\s+", " ", g.get("text") or "")

    def erste(bedingung, stellen=geliefert):
        return next((i for i, g in enumerate(stellen, start=1) if bedingung(g)), None)

    eigene = [g for g in geliefert if g.get("feld") == feld]
    return {"datei": erste(gleiche_datei), "datei_text": erste(mit_text),
            "datei_text_feld": erste(lambda g: mit_text(g) and g.get("feld") == feld),
            "feld_position": erste(mit_text, eigene)}


# --- Etappe 1 ---------------------------------------------------------------------------------

def pruefe_abschnitt(entwurf, nr, text, vorlage=False):
    """Die heutigen festen Prüfungen auf einen vorhandenen Abschnittstext.

    `vorlage=False` wie auf dem Cluster, wo keine Musterbausteine lagen.
    """
    felder = _felder(nr)
    werte = richtlinie.bestaetigte_werte(entwurf, nr)
    weitere = [w for sid in (entwurf.get("sections") or {}) if str(sid) != str(nr)
               for w in richtlinie.bestaetigte_werte(entwurf, sid)]
    bausteine = richtlinie.satzrahmen(entwurf, int(nr)) if vorlage else []
    return (richtlinie.pruefe_text(text, bausteine, werte, felder, weitere=weitere)
            + richtlinie.pruefe_verworfene_optionen(text, felder, werte, bausteine)
            + richtlinie.pruefe_fehlende_werte(text, felder, werte)
            + richtlinie.pruefe_selbstbezeichnung(text, werte)
            + richtlinie.pruefe_aufzaehlung(text, int(nr)))


def fest_auswerten(entwuerfe, vorlage=False, uebersprungen=None):
    """Je Abschnitt mit aktuellem Text: Befunde damals gegen Befunde heute.

    `uebersprungen` (dict) zählt die nicht ausgewerteten Texte je Grund; ohne die Zahl wirkt
    ein kleiner Nenner wie ein vollständiger.
    """
    weg = uebersprungen if uebersprungen is not None else {}

    def zaehle(grund, n=1):
        weg[grund] = weg.get(grund, 0) + n

    zeilen = []
    for e in entwuerfe:
        rt = e.get("richtlinientext") or {}
        # Ein Text, der älter ist als die Angaben, würde Datenänderungen als Regeländerung zeigen.
        if rt.get("ausVersion") is not None and rt.get("ausVersion") != e.get("version"):
            zaehle("veraltet", len(rt.get("abschnitte") or []))
            continue
        for a in rt.get("abschnitte") or []:
            try:
                nr = int(a.get("nr"))
            except (TypeError, ValueError):
                zaehle("ohne Nummer")
                continue
            text = (a.get("text") or "").strip()
            if nr in _WOERTLICH:
                zaehle("wörtlich")
                continue
            if not text:
                zaehle("leer")
                continue
            heute = pruefe_abschnitt(e, nr, text, vorlage)
            zeilen.append({"entwurf": e.get("id"), "nr": nr,
                           "damals": zaehlen(a.get("befunde") or []),
                           "heute": zaehlen(heute), "befunde_heute": heute})
    return zeilen


def messpunkte():
    """Womit gemessen wurde: lokal ist nicht Cluster, deshalb mitschreiben."""
    felddefinitionen()
    punkte = {"commit": messung.commit(), "collection": COLLECTION,
              "holdout": HOLDOUT_DATEIEN, "felder": FELDQUELLE["quelle"],
              "steckbriefe": len(profilfilter.laden()),
              "musterbausteine_land": sum(len(v) for v in musterbausteine.laden().values()),
              "musterbausteine_gak": sum(
                  len(v) for v in musterbausteine.laden(musterbausteine.ZIEL_GAK).values())}
    try:
        from qdrant_client import QdrantClient
        from config import QDRANT_URL
        punkte["qdrant_punkte"] = QdrantClient(QDRANT_URL).count(COLLECTION).count
    except Exception as e:  # noqa: BLE001 — ein Messpunkt darf den Lauf nicht abbrechen
        punkte["qdrant_punkte"] = f"nicht erreichbar: {type(e).__name__}"
    return punkte


# --- Etappe 2 ---------------------------------------------------------------------------------

def abschnitt_leeren(sections, nr):
    """Abschnitt `nr` ganz leer, sonst nur Bestätigtes — eingetragene Werte gingen in die Eingabe."""
    raus = {}
    for sid, daten in sections.items():
        if str(sid) == str(nr):
            raus[sid] = {"fields": {}}
            continue
        raus[sid] = {"fields": {fid: f for fid, f in (daten.get("fields") or {}).items()
                                if f.get("confirmedByUser")}}
    return raus


def fall_entwurf(entwurf, nr, mit_chat=True):
    """Kopie für einen Fall: neue Kennung, Abschnitt geleert, ohne erzeugten Text."""
    kopie = copy.deepcopy(entwurf)
    kopie["id"] = str(uuid.uuid4())
    kopie["sections"] = abschnitt_leeren(entwurf.get("sections") or {}, nr)
    kopie["chatVerlauf"] = list(entwurf.get("chatVerlauf") or []) if mit_chat else []
    kopie.pop("richtlinientext", None)
    kopie.pop("freigabe", None)
    return kopie


def _http(methode, url, daten=None, zeit=600):
    anfrage = urllib.request.Request(
        url, method=methode, data=json.dumps(daten).encode() if daten is not None else None,
        headers={"content-type": "application/json"} if daten is not None else {})
    with urllib.request.urlopen(anfrage, timeout=zeit) as antwort:
        return json.loads(antwort.read() or b"null")


def port_belegt(port):
    """Auch über IPv6: Ein fremder Dienst nur auf `::1` bliebe sonst unbemerkt, und der Lauf
    sprach den falschen Prozess an. Vorsicht, keine bekannte Störung."""
    for familie, adresse in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
        try:
            with socket.socket(familie) as s:
                s.settimeout(2)
                if s.connect_ex((adresse, port)) == 0:
                    return True
        except OSError:
            continue  # ohne IPv6 bleibt nur der erste Versuch
    return False


class Prozess:
    """Ein Dienst als eigene Prozessgruppe; wird auch bei Fehlern im Start beendet."""

    ABBAU_SEKUNDEN = 30

    def __init__(self, befehl, cwd, umgebung, port, gesund):
        self.befehl, self.cwd, self.umgebung = befehl, cwd, umgebung
        self.port, self.gesund = port, gesund

    def __enter__(self):
        if port_belegt(self.port):
            raise RuntimeError(f"Port {self.port} ist belegt; anderer Dienst läuft noch")
        self.prozess = subprocess.Popen(self.befehl, cwd=self.cwd, env=self.umgebung,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        start_new_session=True)
        try:
            for _ in range(180):
                if self.prozess.poll() is not None:
                    raise RuntimeError(f"Dienst auf Port {self.port} hat sich beendet")
                try:
                    _http("GET", f"http://127.0.0.1:{self.port}{self.gesund}", zeit=5)
                    return self
                except OSError:
                    time.sleep(1)
            raise RuntimeError(f"Dienst auf Port {self.port} antwortet nicht")
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *_):
        try:
            os.killpg(self.prozess.pid, signal.SIGTERM)
            self.prozess.wait(timeout=self.ABBAU_SEKUNDEN)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(self.prozess.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            # Ohne `wait` bliebe das getötete Kind als Zombie bis zum Ende des Laufs.
            try:
                self.prozess.wait(timeout=self.ABBAU_SEKUNDEN)
            except subprocess.TimeoutExpired:
                pass


def eingrenzung(entwurf, profile=None):
    """Auf wie viele Steckbriefe der Profilfilter die Suche eingrenzt; 0 heißt: gar nicht.

    Dieselbe Funktion wie im Dienst, mit den bestätigten Profilfeldern wie in der Node-API.
    """
    werte = {fid: f.get("value") for daten in (entwurf.get("sections") or {}).values()
             for fid, f in (daten.get("fields") or {}).items()
             if fid in PROFILFELDER and f.get("confirmedByUser")}
    return len(profilfilter.passende_quellen(werte, profile)[0])


_ANGEFRAGT = ("let s='';process.stdin.on('data',d=>s+=d).on('end',()=>"
              "import('./packages/shared/dist/index.js').then(m=>{"
              "const faelle=JSON.parse(s);console.log(JSON.stringify(faelle.map(({nr,entwurf})=>{"
              "const def=m.sections.find(x=>x.id===String(nr));const w=m.bestaetigteWerte(entwurf);"
              "return def.fields.filter(f=>m.fieldVisible(f,entwurf.profile,w)).map(f=>f.id);})))}))")


def angefragte_felder(faelle):
    """Welche Felder „Vorschlag holen“ je Fall anfragt — nach `fieldVisible` aus shared.

    Ohne Node None; dann wird nichts aus dem Nenner genommen.
    """
    try:
        aus = subprocess.run(["node", "-e", _ANGEFRAGT], cwd=WURZEL / "01_frontend",
                             input=json.dumps([{"nr": f["nr"], "entwurf": f["entwurf"]} for f in faelle]),
                             capture_output=True, text=True, timeout=120, check=True).stdout
        return [set(x) for x in json.loads(aus)]
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return [None] * len(faelle)


def rueckmeldungen_lesen(pfad):
    """Je Zeile eine Rückmeldung, leere Zeilen als None — R-nnn ist die Zeilennummer."""
    with open(pfad, encoding="utf-8") as datei:
        return [json.loads(z) if z.strip() else None for z in datei]


def bestaetigte_stellen(rueckmeldungen, bestaetigungen):
    """Bestätigungen mit Fundstelle; R-nnn ist die Zeile nnn der Rückmeldungen (leere mitgezählt)."""
    stellen = []
    for b in bestaetigungen:
        if b.get("ort") != "fundstelle":
            continue
        r = rueckmeldungen[int(b["rueckmeldung"][2:5]) - 1] or {}
        stellen.append({"bs": b["id"], "entwurf": r.get("entwurf"), "nr": str(r.get("baustein")),
                        "feld": b["feld"], "stelle": r.get("fundstelle") or {}})
    return stellen


def befund_stellen(rueckmeldungen, befunde):
    """Stellen aus `fundstellen_kriterium` der Befunde; R-nnn ist Zeile nnn der Rückmeldungen."""
    stellen = []
    for b in befunde:
        for k in b.get("fundstellen_kriterium") or []:
            r = rueckmeldungen[int(k["rueckmeldung"][2:5]) - 1] or {}
            stellen.append({"bf": b["id"], "r": k["rueckmeldung"], "entwurf": r.get("entwurf"),
                            "nr": str(r.get("baustein")), "nicht_bei": k["nicht_bei"],
                            "bei": k.get("bei"), "stelle": r.get("fundstelle") or {}})
    return stellen


def befund_erfuellt(falsch, richtig, bei, plaetze=3):
    """Nicht unter den ersten `plaetze` am falschen Feld; wenn `bei`, dort darunter."""
    weg = falsch is None or falsch > plaetze
    return weg and (bei is None or (richtig is not None and richtig <= plaetze))


def eu_anteil(geliefert, feld, plaetze=3):
    """Von den ersten Stellen am Feld: wie viele aus dem ELER-Ordner (BF-18/19).

    Derselbe Ordner, den `korpusprofile.eu_markieren` markiert. Drei Plätze sind alles, was je
    Feld ankommt (`vorschlag.TREFFER_JE_FELD`).
    """
    eigene = [g for g in geliefert if g.get("feld") == feld][:plaetze]
    return sum(ordner_von(g.get("datei")) == ELER_ORDNER for g in eigene), len(eigene)


# Woran die ähnlichsten Richtlinien gesucht werden — wie THEMAFELDER in packages/shared (ein
# Test hält beide gleich).
THEMAFELDER = (("0", "title"), ("1", "goal"), ("1", "purpose"), ("2", "subject"))


def vergleichsthema(entwurf):
    """Bestätigte Werte zu Titel, Ziel, Zweck, Gegenstand — wie `vergleichsthema` in shared."""
    teile = []
    for sid, fid in THEMAFELDER:
        f = (((entwurf.get("sections") or {}).get(sid) or {}).get("fields") or {}).get(fid) or {}
        if f.get("confirmedByUser") and isinstance(f.get("value"), str) and f["value"].strip():
            teile.append(f["value"].strip())
    return "\n".join(teile)


def _faelle(entwuerfe, soll_stellen, arm, laeufe, nur_bestaetigungen, bf_stellen=(),
            abschnitte=None, vorbild_erster=False, vorbild_naehe=False):
    mit_chat, _ = ARME[arm]
    faelle = []
    kandidaten = {}
    for e in entwuerfe:
        for nr, daten in sorted((e.get("sections") or {}).items(), key=lambda x: int(x[0])):
            soll = {fid: f for fid, f in (daten.get("fields") or {}).items()
                    if f.get("confirmedByUser") and f.get("value") not in (None, "", [])}
            if not soll or int(nr) in _WOERTLICH:
                continue
            if abschnitte and int(nr) not in abschnitte:
                continue
            stellen = [s for s in soll_stellen if s["entwurf"] == e.get("id") and s["nr"] == str(nr)]
            befunde = [s for s in bf_stellen if s["entwurf"] == e.get("id") and s["nr"] == str(nr)]
            if nur_bestaetigungen and not stellen and not befunde:
                continue
            for lauf in range(laeufe):
                kopie = fall_entwurf(e, nr, mit_chat)
                # Ohne Schalter misst der Lauf den Stand ohne Vorbild, auch wenn der Entwurf
                # auf dem Cluster eins gewählt hatte.
                kopie.pop("vergleichsrichtlinie", None)
                zirkel = False
                k = []
                if vorbild_erster or vorbild_naehe:
                    # Das Thema aus der Fallkopie, damit nichts aus dem geleerten Abschnitt
                    # einfließt. Beide Messläufe (mit und ohne Wahl) bekommen dieselben Kandidaten.
                    profil = kopie.get("profile") or {}
                    schluessel = (vergleichsthema(kopie), bool(profil.get("gak")),
                                  bool(profil.get("stateAid")))
                    if schluessel not in kandidaten:
                        kandidaten[schluessel] = vorbild.aehnliche_richtlinien(
                            schluessel[0], {"gak": schluessel[1], "stateAid": schluessel[2]})
                    k = kandidaten[schluessel]
                if k:
                    # Zirkel: Kandidat 1 ist die Datei, aus der eine gelobte Stelle stammt. In
                    # beiden Messläufen bestimmt, sonst vergleichen sie verschiedene Fallmengen.
                    zirkel = any(Path(st["stelle"].get("datei") or "").name == k[0]["datei"]
                                 for st in stellen)
                if vorbild_erster and k:
                    # Wie eine Bearbeiterin: den ersten Vorschlag nehmen.
                    kopie["vergleichsrichtlinie"] = {"datei": k[0]["datei"],
                                                     "kurzname": k[0]["kurzname"]}
                faelle.append({"arm": arm, "lauf": lauf, "nr": nr, "soll": soll, "stellen": stellen,
                               "befunde": befunde, "quelle": e.get("id"), "entwurf": kopie,
                               "zirkel_vorbild": zirkel, "kandidaten": k[:2]})
    return faelle


def vorbild_zahlen(entwurf, geliefert):
    """BF-14: Nennt der Chat ein Vorbild, wie viele seiner Stellen kamen und an wie vielen Feldern vorn.

    Gelesen wird derselbe Text wie in der Node-API: der Chatverlauf der Bearbeiterin. Der eigene
    Abschnitt ist im Fall geleert, seine Einträge fehlen also ohnehin.
    """
    genannt = set(vorbild.genannte_vorbilder("\n\n".join((entwurf or {}).get("chatVerlauf") or [])))
    gewaehlt = {((entwurf or {}).get("vergleichsrichtlinie") or {}).get("datei")} - {None}
    dateien = genannt | gewaehlt
    ist = lambda g: Path(g.get("datei") or "").name in dateien  # noqa: E731
    je_feld = {}
    for g in geliefert:
        je_feld.setdefault(g.get("feld"), []).append(g)
    return {"genannt": int(bool(genannt)), "gewaehlt": int(bool(gewaehlt)),
            "stellen": sum(map(ist, geliefert)) if dateien else 0,
            "felder_vorn": sum(any(map(ist, gg[:3])) for gg in je_feld.values()) if dateien else 0}


def _fall_auswerten(f, antwort):
    vorschlaege = {p["fieldId"]: p for p in antwort.get("proposals") or []}
    felder = []
    for fid, w in f["soll"].items():
        p = vorschlaege.get(fid)
        # Was die Route gar nicht anfragt (unsichtbar im geleerten Zustand), zählt nicht als
        # „nicht vorgeschlagen“.
        if p is None and f.get("angefragt") is not None and fid not in f["angefragt"]:
            felder.append({"feld": fid, "nicht_angefragt": True})
            continue
        felder.append({
            "feld": fid, "quelle_testerin": w.get("source"), "vorgeschlagen": p is not None,
            "gleich": p is not None and wert_gleich(p.get("value"), w.get("value"),
                                                    _feld(fid).get("kind"), fid),
            "ueberdeckung": wortueberdeckung(p.get("value"), w.get("value")) if p else 0.0,
            "gedeckt": bool(p and p.get("deckung")),
        })
    geliefert = antwort.get("fundstellen") or []
    bs = [{"bs": s["bs"], "arm": f["arm"], "lauf": f["lauf"], "feld": s["feld"],
           "soll_datei": Path(s["stelle"].get("datei") or "").name,
           "dateien_geliefert": len({Path(g.get("datei") or "").name for g in geliefert}),
           "abgleich": fundstellen_abgleich(s["stelle"], geliefert, s["feld"])}
          for s in f["stellen"]]
    for s in f.get("befunde") or []:
        falsch = fundstellen_abgleich(s["stelle"], geliefert, s["nicht_bei"])["feld_position"]
        richtig = (fundstellen_abgleich(s["stelle"], geliefert, s["bei"])["feld_position"]
                   if s.get("bei") else None)
        bs.append({"bf": s["bf"], "r": s["r"], "arm": f["arm"], "lauf": f["lauf"],
                   "falsch": falsch, "richtig": richtig, "bei": s.get("bei"),
                   "erfuellt": befund_erfuellt(falsch, richtig, s.get("bei"))})
    zeile = {"entwurf": f["quelle"], "nr": int(f["nr"]), "arm": f["arm"], "lauf": f["lauf"],
             "felder": felder, "vorbild": vorbild_zahlen(f.get("entwurf"), geliefert),
             "zirkel_vorbild": bool(f.get("zirkel_vorbild")),
             "naehe": vorbildnaehe(f, vorschlaege),
             "ohne_baustein": {k["datei"]: baustein_text(k["datei"], int(f["nr"]))[1]
                               for k in f.get("kandidaten") or []}, "eingegrenzt_auf": f.get("eingegrenzt_auf"),
             "eu_felder": {feld: eu_anteil(geliefert, feld) for feld in sorted(EU_FELDER)
                           if any(g.get("feld") == feld for g in geliefert)},
             "hinweis": antwort.get("hinweis"),
             "fundstellen": [{"datei": Path(g.get("datei") or "").name, "feld": g.get("feld"),
                              "text": (g.get("text") or "")[:160]} for g in geliefert]}
    return zeile, bs


def antwort_fehler(antwort):
    """Was an der Form der Antwort nicht stimmt, sonst None.

    Vorab geprüft statt breit gefangen: ein eigener Fehler in der Auswertung soll den Lauf
    abbrechen und nicht als Fehler des Dienstes in der Fallzahl verschwinden.
    """
    if not isinstance(antwort, dict):
        return "leere Antwort" if antwort is None else f"Antwort ist {type(antwort).__name__}"
    for schluessel in ("proposals", "fundstellen"):
        liste = antwort.get(schluessel)
        if liste is None:
            continue
        if not isinstance(liste, list) or not all(isinstance(x, dict) for x in liste):
            return f"{schluessel} ist keine Liste von Objekten"
    if any(not isinstance(p.get("fieldId"), str) for p in antwort.get("proposals") or []):
        return "Vorschlag ohne fieldId"
    if any(not isinstance(g.get("datei", ""), (str, type(None))) for g in antwort.get("fundstellen") or []):
        return "Fundstelle mit ungültiger Datei"
    return None


def fall_ausfuehren(f, url):
    """Ein Fall; Netz-, JSON- und Formfehler werden in seiner Zeile vermerkt, der Lauf geht weiter."""
    try:
        antwort = _http("POST", f"{url}/api/drafts/{f['entwurf']['id']}/abschnitt/{f['nr']}/vorschlag")
        fehler = antwort_fehler(antwort)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        fehler = f"{type(e).__name__}: {e}"[:200]
    if fehler:
        return {"entwurf": f["quelle"], "nr": int(f["nr"]), "arm": f["arm"], "lauf": f["lauf"],
                "fehler": fehler, "felder": []}, []
    return _fall_auswerten(f, antwort)


def _geladen(url, kennung):
    try:
        _http("GET", f"{url}/api/drafts/{kennung}", zeit=10)
        return True
    except OSError:
        return False


def vorschlag_auswerten(entwuerfe, rueckmeldungen, bestaetigungen, ordner, laeufe=1,
                        arme=("hart", "aus"), nur_bestaetigungen=False, befunde=(),
                        abschnitte=None, vorbild_erster=False, vorbild_naehe=False):
    """Je Arm eigener Python-Dienst und eigene Node-API; Ergebnisse je Fall sofort geschrieben."""
    # `eingrenzung` rechnet hier im Elternprozess; ist der Filter hier aus, zählte sie für
    # jeden filternden Arm 0, obwohl dessen Dienst eingrenzt.
    filternd = [a for a in arme if ARME[a][1]["PROFILFILTER"] != "aus"]
    if filternd and not profilfilter.AKTIV:
        sys.exit("PROFILFILTER ist in dieser Umgebung aus, aber ein Arm filtert — "
                 "Eingrenzung wäre falsch gezählt. Variable entfernen.")
    # Ohne Steckbriefe filtern auch die Dienste der Arme nicht: Der Filter-Arm mäße still dasselbe
    # wie „aus“.
    if filternd and not profilfilter.laden():
        sys.exit(f"Keine Steckbriefe geladen (korpusprofile_lokal.yaml), Arme {filternd} liefen "
                 "ohne Profilabgleich.")
    soll_stellen = bestaetigte_stellen(rueckmeldungen, bestaetigungen)
    bf_stellen = befund_stellen(rueckmeldungen, befunde)
    zeilen, bs = [], []
    laufend = sicherer_pfad(ordner / "faelle.jsonl")
    for nummer, arm in enumerate(arme):
        faelle = _faelle(entwuerfe, soll_stellen, arm, laeufe, nur_bestaetigungen, bf_stellen,
                         abschnitte, vorbild_erster, vorbild_naehe)
        if not faelle:
            continue
        _, schalter = ARME[arm]
        for f, angefragt in zip(faelle, angefragte_felder(faelle)):
            f["angefragt"] = angefragt
            f["eingegrenzt_auf"] = eingrenzung(f["entwurf"]) if schalter["PROFILFILTER"] != "aus" else 0
        armordner = sicherer_pfad(ordner / arm)
        armordner.mkdir(parents=True, exist_ok=True)
        datei = sicherer_pfad(armordner / "entwuerfe.json")
        datei.write_text(json.dumps([f["entwurf"] for f in faelle], ensure_ascii=False),
                         encoding="utf-8")
        dienst_port, api_port = 8101 + 2 * nummer, 4318 + 2 * nummer
        dienst = Prozess(
            ["uv", "run", "uvicorn", "api:app", "--port", str(dienst_port), "--app-dir", "src"],
            BASE, {**os.environ, **schalter,
                   "PROTOKOLL": str(sicherer_pfad(armordner / "protokoll.jsonl")),
                   "LITELLM_LOCAL_MODEL_COST_MAP": "True"},
            dienst_port, "/gesundheit")
        api = Prozess(
            ["npx", "tsx", "apps/api/src/server.ts"], WURZEL / "01_frontend",
            {**os.environ, "DRAFTS_FILE": str(datei), "PORT": str(api_port),
             "VORSCHLAG_URL": f"http://127.0.0.1:{dienst_port}",
             "FEEDBACK_FILE": str(sicherer_pfad(armordner / "feedback.jsonl"))},
            api_port, "/api/health")
        with dienst, api:
            url = f"http://127.0.0.1:{api_port}"
            fehlend = [f for f in faelle if not _geladen(url, f["entwurf"]["id"])]
            if fehlend:
                raise RuntimeError(f"{len(fehlend)} Entwürfe von der Node-API nicht geladen")
            for f in faelle:
                zeile, b = fall_ausfuehren(f, url)
                zeilen.append(zeile)
                bs += b
                with open(laufend, "a", encoding="utf-8") as aus:
                    aus.write(json.dumps({"zeile": zeile, "bestaetigungen": b},
                                         ensure_ascii=False) + "\n")
    return zeilen, bs


# --- Bericht ----------------------------------------------------------------------------------

def _summe(zeilen, schluessel):
    gesamt = {}
    for z in zeilen:
        for art, n in z[schluessel].items():
            gesamt[art] = gesamt.get(art, 0) + n
    return gesamt


def bericht_fest(zeilen, uebersprungen=None):
    damals, heute = _summe(zeilen, "damals"), _summe(zeilen, "heute")
    arten = sorted(set(damals) | set(heute))
    teile = [f"## Feste Prüfungen auf {len(zeilen)} Abschnittstexten\n"]
    if uebersprungen:
        teile.append("Übersprungen: " + ", ".join(f"{g} {n}" for g, n in uebersprungen.items())
                     + "\n")
    teile += ["| Art | damals | heute |", "|---|---|---|"]
    teile += [f"| {a} | {damals.get(a, 0)} | {heute.get(a, 0)} |" for a in arten]
    return "\n".join(teile) + "\n"


def empfaengersaetze(hinweis):
    """Wie viele Sätze der Hinweis als Wiederholung aus Baustein 3 nennt."""
    treffer = re.findall(r"weil schon in Baustein 3 geregelt: ((?:„[^“]*“ ?)+)", hinweis or "")
    return sum(t.count("„") for t in treffer)


def _feldwerte(zeilen, feld):
    werte = [f for z in zeilen for f in z["felder"] if f.get("feld") == feld and not f.get("nicht_angefragt")]
    return {"g": sum(bool(f.get("gleich")) for f in werte), "n": len(werte),
            "u": round(sum(f.get("ueberdeckung") or 0 for f in werte) / len(werte), 2) if werte else "–"}


def _naehe_mittel(zeilen):
    werte = [w for z in zeilen for w in (z.get("naehe") or {}).values()]
    mittel = lambda k: round(sum(w.get(k, 0) for w in werte) / len(werte), 1) if werte else "–"  # noqa: E731
    return f"Kandidat 1: {mittel('k1')}, Kandidat 2: {mittel('k2')}, Wertlänge {mittel('laenge')}, in {len(werte)} Vorschlägen"


def _naehe_zeile(zeilen):
    """Ohne Zirkelfälle (Vorbild = Datei einer gelobten Stelle); je Lauf, damit die Streuung
    sichtbar ist. Absolute Wortzahlen: Aussagekraft hat nur der Vergleich mit/ohne Vorbild und
    der Abstand zwischen Kandidat 1 und 2."""
    ohne_zirkel = [z for z in zeilen if not z.get("zirkel_vorbild")]
    teile = [f"- Nähe zum Vorbild (nur dort stehende Wörter, Mittel je Vorschlag, ohne "
             f"Zirkelfälle): {_naehe_mittel(ohne_zirkel)}"]
    for lauf in sorted({z.get("lauf", 0) for z in ohne_zirkel}):
        teile.append(f"  - Lauf {lauf + 1}: "
                     f"{_naehe_mittel([z for z in ohne_zirkel if z.get('lauf', 0) == lauf])}")
    zirkel = [z for z in zeilen if z.get("zirkel_vorbild")]
    if zirkel:
        teile.append(f"  - nur Zirkelfälle: {_naehe_mittel(zirkel)}")
    ohne = {}
    for z in zeilen:
        ohne.update(z.get("ohne_baustein") or {})
    teile.append(f"  - Stücke ohne Baustein in den Kandidaten (je Datei einmal): {sum(ohne.values())}")
    return "\n".join(teile)


def _am_feld(b):
    return (b["abgleich"].get("feld_position") or 99) <= 3


def _je_lauf(eigene, bestaet):
    """Hauptkennzahlen je Lauf: Nur die Spanne zeigt, ob ein Unterschied zwischen Armen
    größer ist als der zwischen zwei Läufen desselben Arms. Fehler je Lauf daneben, damit
    Ausfall nicht als Streuung gelesen wird."""
    teile = []
    for lauf in sorted({z.get("lauf", 0) for z in eigene}):
        zl = [z for z in eigene if z.get("lauf", 0) == lauf]
        fl = [f for z in zl for f in z["felder"] if not f.get("nicht_angefragt")]
        bl = [b for b in bestaet if b.get("lauf", 0) == lauf]
        teile.append(f"Lauf {lauf + 1}: vorgeschlagen {sum(bool(f.get('vorgeschlagen')) for f in fl)} "
                     f"von {len(fl)}, Bestätigungen am Feld (Platz 1–3) {sum(map(_am_feld, bl))} "
                     f"von {len(bl)}, Fehler {sum(1 for z in zl if z.get('fehler'))}")
    return "- je Lauf: " + "; ".join(teile)


def bericht_vorschlag(zeilen, bs):
    """Nur Zahlen und Kennungen der Bestätigungen; keine Texte, Dateinamen, Entwurfskennungen."""
    teile = []
    arme = {z.get("arm", "") for z in zeilen}
    # Je Arm gezählt: Hat ein Arm zwei Läufe und ein anderer nur einen, gilt der Vergleich nicht.
    if len(arme) > 1 and min(len({z.get("lauf", 0) for z in zeilen if z.get("arm", "") == a})
                             for a in arme) < 2:
        teile += ["> Achtung: Arm-Vergleich mit einem Lauf je Arm. Ein Unterschied kann "
                  "Streuung sein; für Vergleiche mindestens 2 Läufe (`--laeufe 2`).\n"]
    for arm in sorted(arme):
        eigene = [z for z in zeilen if z.get("arm", "") == arm]
        felder = [f for z in eigene for f in z["felder"] if not f.get("nicht_angefragt")]
        teile += [f"## Vorschlag holen, {arm}: {len(eigene)} Abschnitte, {len(felder)} Felder\n",
                  f"- Fehler: {sum(1 for z in eigene if z.get('fehler'))}",
                  _je_lauf(eigene, [b for b in bs if "bs" in b and b["arm"] == arm]),
                  f"- vorgeschlagen: {sum(f['vorgeschlagen'] for f in felder)} von {len(felder)}",
                  f"- gleich dem Wert der Testerin: {sum(f['gleich'] for f in felder)} von "
                  f"{len(felder)} (kein Fehlermaß: ihr Endstand enthält spätere Eingaben)",
                  f"- nicht angefragt (unsichtbar): "
                  f"{sum(1 for z in eigene for f in z['felder'] if f.get('nicht_angefragt'))}",
                  f"- Suche eingegrenzt: {sum(1 for z in eigene if z.get('eingegrenzt_auf'))} von "
                  f"{len(eigene)} Abschnitten",
                  # BF-12: wie oft die Route einen Empfängersatz gestrichen hat. Nur die Zahl;
                  # die Sätze stehen im Hinweis und bleiben in ergebnis.json.
                  f"- Empfängersätze gestrichen: {sum(empfaengersaetze(z.get('hinweis')) for z in eigene)}",
                  # BF-14: nur Zahlen, keine Namen der Vorbilder.
                  "- Vorbild genannt: {genannt}, gewählt: {gewaehlt} Abschnitte, Stellen aus dem Vorbild (alle Felder): "
                  "{stellen}, Felder mit Vorbild auf Platz 1–3: {felder_vorn}, Vorbild = Datei "
                  "einer gelobten Stelle: {zirkel}".format(
                      zirkel=sum(1 for z in eigene if z.get("zirkel_vorbild")), **{
                          k: sum((z.get("vorbild") or {}).get(k, 0) for z in eigene)
                          for k in ("genannt", "gewaehlt", "stellen", "felder_vorn")}),
                  # Erwartung von BF-14 ist der WERT von requirements, nicht nur die Fundstelle.
                  "- requirements: gleich {g} von {n}, mittlere Wortüberdeckung {u}".format(
                      **_feldwerte(eigene, "requirements")),
                  _naehe_zeile(eigene) + "\n"]
    # Je Feld, nur Zahlen: Ohne die Aufteilung war ein Rückgang nicht einem Baustein zuzuordnen.
    teile += ["## Vorgeschlagen je Feld\n", "| Arm | Feld | vorgeschlagen |", "|---|---|---|"]
    for arm in sorted({z.get("arm", "") for z in zeilen}):
        je = {}
        for z in zeilen:
            if z.get("arm", "") != arm:
                continue
            for f in z["felder"]:
                if not f.get("nicht_angefragt"):
                    ja, alle = je.get(f["feld"], (0, 0))
                    je[f["feld"]] = (ja + bool(f.get("vorgeschlagen")), alle + 1)
        teile += [f"| {arm} | {feld} | {ja} von {alle} |" for feld, (ja, alle) in sorted(je.items())]
    teile.append("")
    bestaet = [b for b in bs if "bs" in b]
    befunde = [b for b in bs if "bf" in b]
    teile += ["## Übersicht je Arm\n", "| Arm | Bestätigungen am Feld (Platz 1–3) | "
              "davon ohne Zirkel | Befund-Kriterien erfüllt | EU-Felder: ELER-Stellen unter "
              "den ersten drei |", "|---|---|---|---|---|"]
    am_feld = _am_feld
    for arm in sorted({b["arm"] for b in bs} | {z.get("arm", "") for z in zeilen}):
        eb = [b for b in bestaet if b["arm"] == arm]
        ez = [b for b in eb if b["bs"] not in ZIRKEL]
        ef = [b for b in befunde if b["arm"] == arm]
        eu = [e for z in zeilen if z.get("arm") == arm for e in (z.get("eu_felder") or {}).values()]
        teile.append(
            f"| {arm} | {sum(map(am_feld, eb))} von {len(eb)} | {sum(map(am_feld, ez))} von "
            f"{len(ez)} | {sum(b['erfuellt'] for b in ef)} von {len(ef)} | "
            f"{sum(e[0] for e in eu)} von {sum(e[1] for e in eu)} |")
    teile += ["", "| Bestätigung | Arm | Feld | Datei | Datei+Text | Datei+Text+Feld | "
              "Platz am Feld | Dateien geliefert |", "|---|---|---|---|---|---|---|---|"]
    teile += [f"| {b['bs']} | {b['arm']} | {b['feld']} | {b['abgleich']['datei']} | "
              f"{b['abgleich']['datei_text']} | {b['abgleich']['datei_text_feld']} | "
              f"{b['abgleich'].get('feld_position')} | {b.get('dateien_geliefert', '')} |"
              for b in bestaet]
    teile += ["", "| Befund | Rückmeldung | Arm | Platz am falschen Feld | Platz am richtigen "
              "Feld | erfüllt |", "|---|---|---|---|---|---|"]
    teile += [f"| {b['bf']} | {b['r']} | {b['arm']} | {b['falsch']} | "
              f"{b['richtig'] if b.get('bei') else '–'} | {'ja' if b['erfuellt'] else 'nein'} |"
              for b in befunde]
    return "\n".join(teile) + "\n"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("etappe", choices=["fest", "vorschlag"])
    p.add_argument("--entwuerfe", default=str(WURZEL / "drafts_cluster.json"))
    p.add_argument("--rueckmeldungen", default=str(WURZEL / "rueckmeldungen.ndjson"))
    p.add_argument("--entwuerfe-ids", nargs="*", help="Vorgabe: Entwürfe mit Rückmeldungen")
    p.add_argument("--laeufe", type=int, default=1,
                   help="Läufe je Arm; für Vergleiche zwischen Armen mindestens 2")
    p.add_argument("--abschnitte", nargs="*", type=int, help="nur diese Bausteine nachspielen")
    p.add_argument("--vorbild-erster", action="store_true",
                   help="je Fall die ähnlichste Richtlinie als Vorbild wählen (BF-14)")
    p.add_argument("--vorbild-naehe", action="store_true",
                   help="Nähe der Vorschlagswerte zu den zwei ähnlichsten Richtlinien messen (#32)")
    p.add_argument("--nur-bestaetigungen", action="store_true",
                   help="nur Abschnitte mit bestätigter Fundstelle oder Befund-Kriterium")
    p.add_argument("--arme", nargs="*", default=["hart", "aus", "weich", "ebenen"],
                   choices=list(ARME))
    p.add_argument("--mit-vorlage", action="store_true",
                   help="fest: mit lokalen Musterbausteinen statt wie auf dem Cluster ohne")
    p.add_argument("--ohne-auswahllisten", action="store_true",
                   help="weiterlaufen, auch wenn die Felder nur aus eval/felder.json kommen")
    args = p.parse_args()

    entwuerfe = json.load(open(args.entwuerfe, encoding="utf-8"))
    meta = messpunkte()
    if meta["felder"] != "shared" and not args.ohne_auswahllisten:
        sys.exit("Felder ohne Auswahllisten (packages/shared nicht gebaut?) — Messung wäre "
                 "verfälscht. `npm run build -w @richtlinie/shared` oder --ohne-auswahllisten.")
    ziel = sicherer_pfad(ERGEBNISSE / datetime.now().strftime("%Y-%m-%d_%H%M%S"))
    ziel.mkdir(parents=True, exist_ok=True)

    if args.etappe == "fest":
        uebersprungen = {}
        zeilen = fest_auswerten(entwuerfe, args.mit_vorlage, uebersprungen)
        bericht = bericht_fest(zeilen, uebersprungen)
        ergebnis = {"meta": {**meta, "vorlage": args.mit_vorlage}, "zeilen": zeilen,
                    "uebersprungen": uebersprungen}
    else:
        # Nur hier gebraucht: „fest“ vergleicht Regeln, nicht Rückmeldungen.
        rueckmeldungen = rueckmeldungen_lesen(args.rueckmeldungen)
        ids = set(args.entwuerfe_ids or {r.get("entwurf") for r in rueckmeldungen if r})
        auswahl = [e for e in entwuerfe if e.get("id") in ids]
        bestaetigungen = yaml.safe_load(open(
            Path(BASE) / "eval" / "rueckmeldungen" / "bestaetigungen.yaml", encoding="utf-8"))
        befunde = yaml.safe_load(open(
            Path(BASE) / "eval" / "rueckmeldungen" / "befunde.yaml", encoding="utf-8"))
        zeilen, bs = vorschlag_auswerten(auswahl, rueckmeldungen, bestaetigungen, ziel,
                                         args.laeufe, args.arme, args.nur_bestaetigungen, befunde,
                                         args.abschnitte, args.vorbild_erster, args.vorbild_naehe)
        bericht = bericht_vorschlag(zeilen, bs)
        ergebnis = {"meta": meta, "zeilen": zeilen, "bestaetigungen": bs}

    (ziel / "ergebnis.json").write_text(json.dumps(ergebnis, ensure_ascii=False, indent=1),
                                        encoding="utf-8")
    (ziel / "bericht.md").write_text(f"# Nachspielen ({args.etappe})\n\n"
                                     f"Messpunkte: {json.dumps(meta, ensure_ascii=False)}\n\n"
                                     + bericht, encoding="utf-8")
    zahlen = WURZEL / ".pruefung" / f"nachspielen-{args.etappe}.md"
    zahlen.parent.mkdir(exist_ok=True)
    zahlen.write_text(bericht, encoding="utf-8")
    print(bericht)
    print(f"Geschrieben: {ziel} und {zahlen}")


if __name__ == "__main__":
    main()
