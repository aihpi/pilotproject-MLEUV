"""HTTP-Naht zum Frontend: ein Dienst, der Feldvorschläge liefert.

Arbeitsteilung, abgeleitet aus dem Prozessmodell: die Node-API bleibt die Schnittstelle
nach außen — sie kennt den Entwurf, die Chat-Stufe und die Felddefinitionen. Dieser Dienst
kennt den Korpus, die Musterbausteine und das Modell. Er bekommt gesagt, welche Felder zu
füllen sind, und liefert Vorschläge mit Beleg zurück.

Deshalb gibt er auch NICHT das `ChatReply`-Format des Frontends zurück: Folgefrage, Fortschritt
und Entwurfszustand kennt die Node-Seite, nicht wir. Sie setzt daraus die Antwort zusammen.

    uvicorn api:app --port 8000 --app-dir src

Eine Warnung zur Laufzeit: ein Vorschlag dauert hier eine bis zwei Minuten — Hybrid-Suche,
Satzfilter und Vorschlag sind drei Modellrunden hintereinander. Für einen Chat ist das zu
langsam; für den Durchstich reicht es. Wer das später beschleunigen will, fängt beim
Satzfilter an, der über mehrere Stapel geht.
"""
import os
import sys
import tempfile
import re
import threading
import traceback
from typing import Literal
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

import qdrant_client

import musterbausteine
import pruefmodus
import richtlinie
import begruendung
import korrektur
import protokoll
import vorschlag
from adressierung import register
from config import TOP_K, CORPUS_DIR, HOLDOUT_DATEIEN, COLLECTION, QDRANT_URL

app = FastAPI(title="MLEUV Feldvorschläge", version="0.1.0")

# Obergrenze für einen hochgeladenen Entwurf. Die Richtlinien im Korpus liegen
# zwischen 140 KB und 4 MB; 20 MB lassen Luft für Scans und begrenzen trotzdem,
# was ein Fehlgriff an Arbeitsspeicher kostet.
PRUEFUNG_MAX_BYTES = 20 * 1024 * 1024


def _stromaufwaerts(e, wo):
    """Eine 502 mit Grund — im Log, nicht nur in der Antwort.

    Eine `HTTPException` ist für FastAPI eine geregelte Antwort, kein Absturz: ohne diese
    Zeile steht im Log nur „POST /vorschlag … 502". Den Grund trägt allein die Antwort, und
    die Node-Seite wirft ihn weg (`Vorschlagsdienst: HTTP ${res.status}`). Am 27.10.2026 hat
    genau das eine Stunde gekostet — auf dem Cluster war die Ursache am Ende im Log des
    Qdrant-Pods zu finden, nicht in dem des Dienstes.
    """
    print(f"[502 {wo}] {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    traceback.print_exception(type(e), e, e.__traceback__, file=sys.stderr)
    return HTTPException(status_code=502, detail=f"{type(e).__name__}: {e}")


class Option(BaseModel):
    value: str
    label: str | None = None


class FeldDefinition(BaseModel):
    """Wie in packages/shared. Kommt vom Aufrufer — siehe Modulkopf, bewusst keine Kopie hier."""
    id: str
    label: str | None = None
    kind: str | None = None
    options: list[Option] | None = None
    help: str | None = None


class Anfrage(BaseModel):
    abschnitt_nr: int = Field(ge=0, le=10, description="Baustein 1-8; 0, 9, 10 sind formal")
    eingabe: str = Field(
        default="",
        description="Die Angabe des Fachreferats. DARF LEER SEIN: der Knopf „Vorschlag "
                    "holen\" im Formular wird auch auf einem Entwurf gedrückt, zu dem noch "
                    "nichts gesagt wurde. Dort trägt allein der Regelfall, und eine "
                    "abgewiesene Anfrage (HTTP 422) wäre die falsche Antwort auf eine "
                    "zulässige Frage.")
    suchtext: str | None = Field(
        default=None,
        description="Womit im Korpus gesucht wird, falls das etwas anderes sein soll als "
                    "`eingabe`. Der Knopf „Vorschlag holen\" im Formular schickt hier die "
                    "bestätigten Werte des Abschnitts, während `eingabe` den ganzen "
                    "Chatverlauf trägt — als Quelle der Deckung richtig, als Suchanfrage "
                    "unbrauchbar. Ohne Angabe wird mit `eingabe` gesucht.")
    felder: list[FeldDefinition] = Field(min_length=1)
    konsens: bool = Field(
        default=False,
        description="Mehrfach holen und abstimmen. Dreifache Kosten. Nützlich weniger zur "
                    "Stabilisierung als zur ehrlichen Konfidenz: Uneinigkeit der Läufe ist "
                    "aussagekräftiger als die Selbstauskunft des Modells.")
    abfrageart: Literal["vorschlagen"] | None = Field(
        default=None,
        description="Sorte der Abfrage nach dem Prozessmodell. „vorschlagen“ schränkt den "
                    "Korpus auf frühere Richtlinien und Rahmenpläne ein — das Modell "
                    "schreibt das für die KI-Vorschläge zu Voraussetzungen, fachlichen "
                    "Ausschlüssen und Zuwendungsbestimmungen dreimal wörtlich vor. Ohne "
                    "Angabe wird der ganze Korpus gesehen.")
    top_k: int = Field(default=TOP_K, ge=1, le=20)
    regelfall: bool = Field(
        default=False,
        description="Darf ein Feld, das die Eingabe nicht deckt, aus dem REGELFALL der "
                    "Musterbausteine abgeleitet werden? Im Gespräch nein — dort ist "
                    "Schweigen eine Auskunft. Beim Knopf „Vorschlag holen\" im Formular ja: "
                    "dort ist der Regelfall das Gewünschte, ausgewiesen als nicht gedeckt.")
    entschieden: list[dict] | None = Field(
        default=None,
        description="Schon bestätigte Werte desselben Abschnitts als [{label, wert}]. "
                    "Vorgabe, nicht Vorschlag: an ihnen richtet sich das Modell aus, statt "
                    "jedes Feld für sich zu raten.")
    suchkontext: str | None = Field(
        default=None,
        description="Der Zusammenhang OHNE die gesuchten Feldnamen — Randbedingungen und "
                    "schon Bestätigtes. Liegt er vor, sucht der Dienst JE ZIELFELD einzeln "
                    "und setzt den Feldnamen selbst davor. Ohne ihn bleibt es bei einer "
                    "gemeinsamen Anfrage für alle Felder des Abschnitts.")
    vorbildtext: str | None = Field(
        default=None,
        description="Was die Bearbeiterin selbst geschrieben hat (Chat, Einträge des eigenen "
                    "Abschnitts). Nennt es eine Richtlinie aus dem Bestand als Vorbild, wird "
                    "beim Vorschlagen zuerst darin gesucht (BF-14).")
    vergleichsrichtlinie: str | None = Field(
        default=None,
        description="Dateiname der Richtlinie, die die Bearbeiterin als Vorbild gewählt hat "
                    "(R-039). Nur Richtlinien aus dem Register wirken.")
    foerderprofil: dict | None = Field(
        default=None, description="gak und stateAid aus dem Entwurf, für den Ebenenfilter")
    profil: dict[str, str | list[str] | None] | None = Field(
        default=None,
        description="Die BESTÄTIGTEN Werte des Entwurfs als {Formularfeld: Wert}, für den "
                    "Abgleich mit den Steckbriefen der Korpusrichtlinien. Gesucht wird dann "
                    "nur in Richtlinien, deren festgelegte Werte zusammenpassen, plus der "
                    "Mustervorlage. Ohne Angabe oder bei weniger als zwei vergleichbaren "
                    "Feldern findet kein Abgleich statt.")
    nachbarfelder: list[FeldDefinition] | None = Field(
        default=None,
        description="Die übrigen Felder desselben Abschnitts, die in einer ANDEREN Anfrage "
                    "gefüllt werden. Nur die Beschriftung geht in den Prompt — damit ein "
                    "Freitextfeld nicht wiederholt, was ein Nachbarfeld schon aufnimmt.")


class Vorschlag(BaseModel):
    feld: str
    label: str
    # Die Typen des Formularfelds, nicht nur Text. Ein Fördersatz kommt als Zahl zurück, eine
    # Mehrfachauswahl als Liste — stand hier `str | None`, verwarf die Antwortprüfung den
    # ganzen Vorschlag mit HTTP 500, und zwar erst NACH den Modellaufrufen. Aufgefallen ist
    # das lange nicht, weil bis dahin nur Textfelder erfragt wurden.
    wert: str | int | float | bool | list[str] | None
    status: Literal["suggested", "unklar", "invalid"] | None
    quelle: str | None
    musterbaustein: str | None = None
    fundstelle: str | None = None
    belegdatei: str | None = None
    belegseite: int | None = None
    belegzitat: str | None = None
    belegquelle: str | None = None
    beleg_geprueft: bool | None = None
    deckung: str | None = None
    begruendung: str | None = None
    konfidenz: float | None = None


class Fundstelle(BaseModel):
    """Eine Stelle, die die Suche geliefert hat — mit Datei und Seite zum Aufschlagen.

    Bis zum 08.10.2026 nur ein Zitiertext. Die Oberfläche konnte daraus keinen Verweis bauen,
    und nachprüfen konnte eine Fundstelle damit nur, wer den Datenordner auswendig kennt.
    """
    text: str
    datei: str | None = None
    seite: int | None = None
    # Zu welchem Zielfeld diese Stelle gesucht wurde. Ohne die Angabe steht in der Oberfläche
    # eine Liste, der nicht anzusehen ist, welches Feld sie belegen soll.
    feld: str | None = None
    feld_label: str | None = None
    # Die tragenden Sätze. Ohne sie muss jede Fundstelle aufgeschlagen werden, um sie zu
    # verwerfen — und verworfen wird der größere Teil.
    zitat: str | None = None


class Nachweis(BaseModel):
    """Was der Prüfvermerk und die Fehlersuche brauchen — nicht die Oberfläche.

    Alles, was hier nicht steht, filtert FastAPI aus der Antwort — stillschweigend. Wer ein
    Feld im Nachweis ergänzt, muss es auch hier eintragen, sonst kommt es nie an.
    """
    modelle: list[str] = []
    dauer_s: dict[str, float] = {}
    abfrageart: str | None = None
    # Was bei dieser Antwort nicht durchsucht wurde. Ohne diese Angabe wäre eine
    # Messung gegen einen Holdout von einer gegen den vollen Korpus nicht zu
    # unterscheiden.
    ausgeblendete_dateien: list[str] = []
    fundstellen: list[Fundstelle] = []
    # Welche Richtlinien der Profilabgleich übrig ließ. Ohne diese Angabe ist ein mageres
    # Ergebnis nicht von einem leeren Korpus zu unterscheiden.
    profilquellen: list[str] = []
    # Genannte Vorbilder, aus denen Stellen kamen (BF-14).
    vorbild: list[str] = []
    musterbausteine: list[str] = []
    prompts: list[str] = []
    befunde: list[str] = []


class Antwort(BaseModel):
    vorschlaege: list[Vorschlag]
    nachweis: Nachweis


@app.get("/gesundheit")
def gesundheit():
    """Erreichbarkeit plus die Frage, ob die Musterbausteine vorliegen.

    Ohne sie läuft der Dienst, liefert aber Vorschläge ohne Satzrahmen — schlechter, ohne
    dass es auffällt. Die Datei ist von git ausgenommen, fehlt also in jedem frischen Klon.
    """
    bausteine = {n: len(vorschlag.rahmen(n)) for n in range(1, 9)}
    return {"ok": True,
            "musterbausteine": bausteine,
            "vorlage_eingelesen": any(bausteine.values()),
            # Der Holdout gehört hierher, weil er still wirkt: wer ihn vergisst, misst gegen
            # einen Torso und hält ihn für den Korpus.
            "ausgeblendete_dateien": HOLDOUT_DATEIEN}


@app.get("/status")
def status():
    """Liegt der Suchindex vor, und sind die Musterbausteine eingelesen? (#7, BF-28)

    Getrennt von /gesundheit: Die ist Start-, Bereitschafts- und Lebensprobe, und hinge sie an
    Qdrant, startete Kubernetes den Dienst neu, sobald Qdrant hakt. Diese Route fragt nur die
    Oberfläche, mit eigenem kurzem Zeitlimit.

    Ein fehlender Index fällt sonst nicht auf: Das Werkzeug findet nichts, und das sieht aus wie
    schlechte Vorschläge. Drei Zustände, weil sie Verschiedenes bedeuten: Qdrant nicht
    erreichbar (oft nur beim Start), Sammlung fehlt (nicht eingespielt), Sammlung leer.
    """
    suchindex = {"sammlung": COLLECTION, "stuecke": None, "zustand": "ok", "fehler": None}
    client = None
    try:
        # Ohne Versionsabfrage beim Anlegen: Sie wäre ein weiterer Aufruf mit eigenem Zeitlimit,
        # und zusammen dauerte es länger, als die Node-Seite wartet.
        client = qdrant_client.QdrantClient(url=QDRANT_URL, timeout=2, check_compatibility=False)
        if not client.collection_exists(COLLECTION):
            suchindex["zustand"] = "fehlt"
        else:
            n = client.count(COLLECTION, exact=True).count
            suchindex.update(stuecke=n, zustand="ok" if n else "leer")
    except Exception as e:  # noqa: BLE001 — jeder Grund heißt hier: nicht erreichbar
        suchindex.update(zustand="nicht_erreichbar", fehler=type(e).__name__)
    finally:
        if client is not None:
            client.close()
    vorlagen = {}
    for art, pfad in (("land", musterbausteine.ZIEL), ("gak", musterbausteine.ZIEL_GAK)):
        try:
            vorlagen[art] = bool(musterbausteine.laden(pfad))
        except Exception:  # noqa: BLE001 — eine unlesbare Datei ist für die Anzeige „fehlt“
            vorlagen[art] = False
    return {"suchindex": suchindex, "musterbausteine": vorlagen}


class RichtlinieAnfrage(BaseModel):
    """Der Entwurf, wie ihn die Node-Seite führt.

    Bewusst nicht nachgebaut: `entwurf` bleibt ein offenes Wörterbuch. Das Schema liegt in
    `packages/shared` und gehört dort hin; es hier ein zweites Mal zu beschreiben hieße,
    zwei Quellen zu pflegen, die auseinanderlaufen können, ohne dass es auffällt. Gelesen
    werden ohnehin nur `sections`, `vermerk` und `validation`.
    """
    entwurf: dict
    aufzaehlung: Literal["stichpunkte", "fliesstext"] = Field(
        default="stichpunkte",
        description="Aufzählungen als Stichpunkte (nur in Abschnitt 2, 3, 5, 6) oder im Satz.")
    abschnitte: list[int] | None = Field(
        default=None, description="nur diese Abschnitte; ohne Angabe 0 bis 10")
    titel: dict[int, str] | None = Field(
        default=None, description="Überschrift je Abschnitt, aus den Abschnittsdefinitionen")
    felder: dict[int, list[FeldDefinition]] | None = Field(
        default=None,
        description="Felddefinitionen je Abschnitt. Nur für die Prüfung auf verworfene "
                    "Optionen: ohne sie kann der Dienst nicht erkennen, dass der Text eine "
                    "Auswahl behauptet, die abgewählt wurde.")


@app.post("/richtlinie")
def richtlinie_bauen(anfrage: RichtlinieAnfrage):
    """Die Richtlinie ausformulieren — der letzte Schritt des Prozessmodells.

    Dauert lange: ein Modellaufruf je Abschnitt, bei acht Abschnitten also mehrere Minuten.
    Für den Durchstich reicht die offene Verbindung; sobald das stört, ist das der erste
    Kandidat für das Auftragsmuster mit Statusabfrage.
    """
    try:
        felder = {nr: [f.model_dump(exclude_none=True) for f in liste]
                  for nr, liste in (anfrage.felder or {}).items()}
        ergebnis = richtlinie.bauen(
            anfrage.entwurf,
            abschnitte=anfrage.abschnitte or range(0, 11),
            titel=anfrage.titel,
            felder=felder or None,
            aufzaehlung=anfrage.aufzaehlung,
        )
        protokoll.schreibe(
            "richtlinie",
            abschnitte=[a.get("nr") for a in ergebnis.get("abschnitte", [])],
            # Je Abschnitt nur Umfang und Beanstandungen — der Text selbst steht im Entwurf.
            zeichen={a.get("nr"): len(a.get("text") or "")
                     for a in ergebnis.get("abschnitte", [])},
            # `bauen` legt die Nachweisfelder direkt auf die Abschnittsebene, nicht unter
            # „nachweis" — gesucht wurde dort, gefunden nie, und das Protokoll meldete für
            # jeden Abschnitt null Modellaufrufe. Ein Protokoll, das immer dasselbe sagt,
            # sagt nichts, und man merkt es erst, wenn man ihm eine Frage stellt.
            modellaufrufe={a.get("nr"): len(a.get("modelle") or [])
                           for a in ergebnis.get("abschnitte", [])},
            # Mehr als ein Aufruf heisst: der erste Versuch wurde beanstandet und neu
            # geschrieben. Genau das will man nach einem Durchlauf nachlesen können.
            nachgebessert=[a.get("nr") for a in ergebnis.get("abschnitte", [])
                           if len(a.get("modelle") or []) > 1],
            befunde=ergebnis.get("befunde"),
        )
        return ergebnis
    except Exception as e:
        raise _stromaufwaerts(e, "richtlinie") from e


@app.post("/pruefen")
async def pruefen(request: Request, datei: str = "entwurf.pdf"):
    """Einen hochgeladenen Richtlinienentwurf gegen die Musterstruktur halten — Phase 2.

    Die Datei kommt als roher Inhalt im Rumpf, nicht als Formular-Upload: das spart die
    Abhängigkeit `python-multipart`, und die Node-Seite reicht die Bytes ohnehin nur durch.
    Der Dateiname steht im Abfrageteil und entscheidet nur über PDF oder DOCX.

    Zwei Stufen laufen hier, beide ohne Modell: zerlegen und Vollständigkeit. Die dritte —
    Feldwerte aus dem Text ziehen — kostet einen Modellaufruf je Baustein und wird deshalb
    ausdrücklich angefordert.
    """
    endung = os.path.splitext(datei)[1].lower()
    if endung not in (".pdf", ".docx"):
        raise HTTPException(status_code=415, detail="Nur PDF und DOCX.")

    inhalt = await request.body()
    if not inhalt:
        raise HTTPException(status_code=400, detail="Leerer Rumpf — keine Datei empfangen.")
    if len(inhalt) > PRUEFUNG_MAX_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Datei zu groß ({len(inhalt) // 1024} KB, erlaubt "
                   f"{PRUEFUNG_MAX_BYTES // 1024} KB).")

    # Auf Platte, weil pypdfium2 und python-docx einen Pfad wollen. In ein temporäres
    # Verzeichnis und danach gelöscht: der Entwurf ist fremdes Material, und wir haben
    # keinen Auftrag, ihn zu behalten.
    with tempfile.TemporaryDirectory() as ordner:
        pfad = os.path.join(ordner, os.path.basename(datei))
        with open(pfad, "wb") as f:
            f.write(inhalt)
        try:
            return pruefmodus.pruefen(pfad)
        except Exception as e:
            raise HTTPException(status_code=422,
                                detail=f"Datei nicht lesbar: {type(e).__name__}: {e}") from e


@app.get("/dokument/{datei}")
def dokument(datei: str):
    """Quelldokument ausliefern, damit eine Fundstelle anklickbar wird.

    Die Oberfläche hängt `#page=N` an und der Betrachter springt an die Stelle. Ohne das
    bliebe die Fundstelle eine Behauptung — nachprüfbar nur, wer den Datenordner kennt.

    Zwei Schranken, lokal wie auf dem Cluster:

    1. Nur was im Dokumentregister steht. Das Register ist die Liste der Dokumente, über
       die dieses Werkzeug überhaupt Auskunft gibt; alles andere im Datenordner geht
       niemanden etwas an, der hier anfragt.
    2. Der aufgelöste Pfad muss unter CORPUS_DIR liegen. Ein Dateiname wie `../../.env`
       stünde zwar nicht im Register, aber die zweite Schranke kostet nichts und hält auch
       dann, wenn jemand das Register später aus einer anderen Quelle füllt.

    Die Dateien stammen teils aus den vertraulichen Ordnern. Die Anwendung selbst prüft
    keine Berechtigung; über das Netz darf sie deshalb nur hinter einer Zugangsschranke vor
    der Anwendung laufen. Der Browser erreicht den Endpunkt über `/api/dokument` im
    Node-Dienst, nie direkt.
    """
    reg = register()
    if datei not in reg:
        raise HTTPException(status_code=404, detail="Nicht im Dokumentregister.")

    wurzel = os.path.realpath(CORPUS_DIR)
    treffer = [os.path.join(w, f)
               for w, _, fs in os.walk(wurzel) for f in fs if f == datei]
    if not treffer:
        raise HTTPException(status_code=404, detail="Datei im Datenordner nicht gefunden.")

    pfad = os.path.realpath(treffer[0])
    if not pfad.startswith(wurzel + os.sep):
        raise HTTPException(status_code=403, detail="Pfad außerhalb des Datenordners.")

    art = "application/pdf" if pfad.lower().endswith(".pdf") else "application/octet-stream"
    # inline, nicht als Download: der Zweck ist das Aufschlagen an der richtigen Seite.
    if pfad.lower().endswith(".docx"):
        # Word zeigt kein Browser im iframe an, er lüde die Datei herunter. Als HTML bleibt
        # die Fundstelle im Seitenbereich lesbar; Layout und Seiten gehen dabei verloren.
        try:
            html = word_als_html(pfad)
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=500, detail=(
                f"Word-Datei ließ sich nicht umwandeln: {type(e).__name__}.")) from e
        # Gespeichert wird, was ankommt: HTML. Unter dem Namen .docx öffnete Word es nicht.
        name = re.sub(r"(?i)\.docx$", ".html", datei)
        return HTMLResponse(html, headers={"Content-Disposition": _inline(name), **HTML_SCHUTZ})
    return FileResponse(pfad, media_type=art, headers={"Content-Disposition": _inline(datei)})


def _inline(name):
    """Content-Disposition inline. Header sind Latin-1; ein Umlaut im Namen ergäbe sonst Bytes,
    die kein UTF-8 sind, und ein Zeichen außerhalb von Latin-1 einen Fehler. Darum ASCII-Name
    plus RFC-5987-Form."""
    ascii_name = "".join(c if 32 <= ord(c) < 127 and c not in '"\\' else "-" for c in name)
    return f"inline; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name, safe='')}"


_HTTP = re.compile(r"^https?://", re.IGNORECASE)


def word_als_html(pfad):
    """Word-Datei als HTML, Links als Text.

    Ein Link lud sein Ziel im iframe der Vorschau. Entfernt wird er im Dokument vor dem
    Serialisieren, nicht im fertigen HTML: docling setzt die Adresse ungeschützt ins Attribut,
    und ein Muster auf dem HTML scheiterte an Anführungszeichen, verschachtelten Tags und
    Schreibweisen wie „ JAVASCRIPT:“. Als Text wird alles maskiert. Eine http(s)-Adresse bleibt
    lesbar in Klammern; alles andere fällt weg.

    Die Umwandlung läuft unter einer Sperre, weil offen ist, ob `convert` nebenläufig sicher
    ist. Gemessen am 11.12.2026 an den 34 Word-Dateien des Bestands: Median 0,2 s, höchstens
    9 s. Wer länger als WORD_WARTEN wartet, bekommt eine Meldung statt eines Zeitablaufs im
    Node-Dienst (30 s), und eine hängende Datei blockiert die übrigen nicht auf Dauer.
    """
    if not _umwandeln_sperre.acquire(timeout=WORD_WARTEN):
        raise HTTPException(status_code=503, detail=(
            "Eine andere Word-Datei wird gerade umgewandelt. Bitte gleich noch einmal öffnen."))
    try:
        doc = _word_konverter().convert(pfad).document
    finally:
        _umwandeln_sperre.release()
    for element, _ in doc.iterate_items():
        ziel = getattr(element, "hyperlink", None)
        if ziel is None:
            continue
        adresse = str(ziel).strip()
        if _HTTP.match(adresse):
            element.text = f"{element.text} ({adresse})"
        element.hyperlink = None
    return doc.export_to_html()


# Das HTML läuft im iframe auf demselben Ursprung wie die Anwendung. docling setzt Formeln als
# rohes HTML ein und übernimmt Links aus der Datei; ohne diese Sperren liefe ein Skript darin
# mit den Rechten der Anwendung. `sandbox` gibt dem Dokument zusätzlich einen fremden Ursprung.
# Der Node-Dienst setzt dieselben Kopfzeilen noch einmal (server.ts, /api/dokument).
HTML_SCHUTZ = {
    "Content-Security-Policy": ("default-src 'none'; style-src 'unsafe-inline'; img-src data:; "
                                "base-uri 'none'; form-action 'none'; sandbox"),
    "X-Content-Type-Options": "nosniff",
}

_word = None
_word_sperre = threading.Lock()
_umwandeln_sperre = threading.Lock()
WORD_WARTEN = 20


def _word_konverter():
    """Ein Converter nur für DOCX, einmal angelegt.

    Nur DOCX: Ohne die Beschränkung erkennt docling das Format am Inhalt, und eine falsch
    benannte PDF liefe durch die Layoutstrecke, die Modelle nachlädt. Die Sperre verhindert,
    dass zwei gleichzeitige erste Aufrufe ihn doppelt anlegen.
    """
    global _word
    with _word_sperre:
        if _word is None:
            from docling.datamodel.base_models import InputFormat
            from docling.document_converter import DocumentConverter
            _word = DocumentConverter(allowed_formats=[InputFormat.DOCX])
    return _word


class BegruendungAnfrage(BaseModel):
    """Woraus die Suche nach Vorbildern entsteht: der Vermerkseintrag selbst."""
    regel: str = Field(min_length=1, description="Kennung der Prüfregel, etwa bagatellgrenze")
    rechtsstelle: str | None = None
    wert: str | None = Field(default=None, description="Der Wert, der die Regel ausgelöst hat")
    top_k: int = Field(default=3, ge=1, le=10)


class Vorbild(BaseModel):
    fundstelle: str
    text: str
    datei: str | None = None
    seite: int | None = None
    # Zu welchem Zielfeld diese Stelle gesucht wurde. Ohne die Angabe steht in der Oberfläche
    # eine Liste, der nicht anzusehen ist, welches Feld sie belegen soll.
    feld: str | None = None
    feld_label: str | None = None


class ThemaAnfrage(BaseModel):
    thema: str = Field(description="Bestätigte Werte zu Titel, Ziel, Zweck und Gegenstand")
    foerderprofil: dict | None = None


class Vergleichsrichtlinie(BaseModel):
    datei: str
    kurzname: str
    punkte: float


@app.post("/aehnliche_richtlinien", response_model=list[Vergleichsrichtlinie])
def aehnliche_richtlinien(anfrage: ThemaAnfrage):
    """Die ähnlichsten Richtlinien des Bestands als Vorschlag für ein Vorbild (R-039)."""
    import vorbild
    try:
        return vorbild.aehnliche_richtlinien(anfrage.thema, anfrage.foerderprofil)
    except Exception as e:
        raise _stromaufwaerts(e, "aehnliche_richtlinien") from e


@app.post("/begruendung", response_model=list[Vorbild])
def begruendung_vorbilder(anfrage: BegruendungAnfrage):
    """Wie frühere Richtlinien dieselbe Abweichung begründet haben.

    Kein Modellaufruf: gesucht wird, und was gefunden wird, geht unverändert mit
    Quellenangabe zurück. Eine erzeugte Begründung läse sich fertig und würde
    durchgewunken — die Unterschrift unter einem Anschreiben ans MdFE leistet ein Mensch.
    """
    try:
        return begruendung.vorbilder(
            anfrage.regel, anfrage.rechtsstelle, anfrage.wert, top_k=anfrage.top_k)
    except Exception as e:
        raise _stromaufwaerts(e, "begruendung") from e


class KorrekturEintrag(BaseModel):
    feld: str
    label: str | None = None
    wert: str | None = None


class KorrekturAnfrage(BaseModel):
    vorschlaege: list[KorrekturEintrag]
    felder: list[KorrekturEintrag] = []
    korrektur: str


@app.post("/korrektur")
def korrektur_deuten(anfrage: KorrekturAnfrage):
    """Korrektur zu verworfenen Vorschlägen als Anweisung je Feld (BF-07)."""
    try:
        return {"anweisungen": korrektur.deuten(
            [v.model_dump(exclude_none=True) for v in anfrage.vorschlaege],
            [f.model_dump(exclude_none=True) for f in anfrage.felder],
            anfrage.korrektur.strip())}
    except Exception as e:
        raise _stromaufwaerts(e, "korrektur") from e


@app.post("/vorschlag", response_model=Antwort)
def vorschlag_erzeugen(anfrage: Anfrage):
    felder = [f.model_dump(exclude_none=True) for f in anfrage.felder]
    for f in felder:
        if f.get("options"):
            f["options"] = [{"value": o["value"], "label": o.get("label") or o["value"]}
                            for o in f["options"]]
    try:
        vorschlaege, nachweis = vorschlag.vorschlagen(
            anfrage.abschnitt_nr, anfrage.eingabe.strip(), felder,
            top_k=anfrage.top_k, konsens=anfrage.konsens,
            abfrageart=anfrage.abfrageart,
            nachbarfelder=[f.model_dump(exclude_none=True)
                           for f in anfrage.nachbarfelder or []] or None,
            regelfall=anfrage.regelfall,
            entschieden=anfrage.entschieden,
            profil=anfrage.profil,
            foerderprofil=anfrage.foerderprofil,
            suchkontext=anfrage.suchkontext,
            vorbildtext=anfrage.vorbildtext,
            vergleichsrichtlinie=anfrage.vergleichsrichtlinie,
            suchtext=(anfrage.suchtext or "").strip() or None)
    except Exception as e:
        # Endpunkt weg oder Zeitlimit: 502, nicht 500 — der Fehler liegt stromaufwärts,
        # und die Node-Seite soll ihn als solchen behandeln können.
        raise _stromaufwaerts(e, "vorschlag") from e

    if nachweis.get("fehler"):
        raise HTTPException(status_code=502, detail=nachweis["fehler"])
    return {"vorschlaege": vorschlaege, "nachweis": nachweis}
