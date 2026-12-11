"""Wurde ein Dokument richtig eingelesen? Prüfung je Datei, ohne Modell.

Die Zählung im Index zeigt nur, dass ein Dokument dort liegt, nicht ob docling den Text
vollständig gelesen und der Schnitt die Gliederung erkannt hat. Fehlt die Gliederung, findet
die Suche in den betroffenen Abschnitten nichts, obwohl der Text im Index steht.

    python src/dokument_pruefen.py "<Dateiname>"
    python src/dokument_pruefen.py --alle          # alle Dokumente, nur Auffällige

Liest die Sammlung aus COLLECTION. Endet mit Code 1, wenn eine Prüfung nicht besteht.
"""
import argparse
import os
import re
import sys
import unicodedata
from collections import defaultdict

# Grenzwerte aus einer Probe über die 101 Dokumente des Bestands (11.12.2026): Text lag bei
# allen über 74 %; verschiedene Gliederungsnummern je Teil bei gesunden Richtlinien über 35 %,
# bei den falsch gelesenen bei 13 und 15 %. Eine vererbte Nummer zählt nicht als erkannt,
# deshalb verschiedene Nummern statt Teile mit Nummer.
TEXT_MINDESTENS = 70          # Prozent des PDF-Textlayers im Index
NUMMERN_MINDESTENS = 25       # verschiedene Gliederungsnummern je 100 Teile (nur Richtlinien)
BAUSTEINE_FEHLEN_HOECHSTENS = 1

# Eine Änderungsrichtlinie regelt nur, was sich ändert; ihr fehlen Bausteine zu Recht. Eine
# Lesefassung „zur 1. Änderung“ ist dagegen die ganze Richtlinie.
_AENDERUNG = re.compile(r"^änderungsrichtlinie|\bändrl\b", re.IGNORECASE)


def bewerten(teile, roh_zeichen, art, name, gefunden=True):
    """[{pruefung, wert, ok}] für ein Dokument. ok None heißt: nicht anwendbar.

    teile: Payloads des Dokuments im Index. roh_zeichen: Zeichen im PDF-Textlayer, None ohne
    Textlayer (DOCX). gefunden: Liegt die Datei im Datenordner?
    """
    befunde = [{"pruefung": "Im Index", "wert": f"{len(teile)} Teile", "ok": bool(teile)}]
    if not teile:
        return befunde

    if not gefunden:
        befunde.append({"pruefung": "Text", "wert": "Datei nicht im Datenordner", "ok": False})
    elif roh_zeichen:
        anteil = round(100 * sum(len(p.get("text") or "") for p in teile) / roh_zeichen)
        befunde.append({"pruefung": "Text", "wert": f"{anteil} %",
                        "ok": anteil >= TEXT_MINDESTENS})
    else:
        befunde.append({"pruefung": "Text", "wert": "ohne Textlayer", "ok": None})

    richtlinie = art == "richtlinie"
    verschieden = round(100 * len({p.get("nummer") for p in teile if p.get("nummer")}) / len(teile))
    befunde.append({"pruefung": "Gliederungsnummern", "wert": f"{verschieden} je 100 Teile",
                    "ok": verschieden >= NUMMERN_MINDESTENS if richtlinie else None})

    if richtlinie and not _AENDERUNG.search(_nfc(os.path.basename(name))):
        da = {p.get("baustein") for p in teile if p.get("baustein")}
        fehlen = [b for b in range(1, 9) if b not in da]
        befunde.append({"pruefung": "Bausteine",
                        "wert": f"fehlen: {', '.join(map(str, fehlen))}" if fehlen else "1 bis 8",
                        "ok": len(fehlen) <= BAUSTEINE_FEHLEN_HOECHSTENS})
    else:
        befunde.append({"pruefung": "Bausteine", "wert": "nicht geprüft", "ok": None})
    return befunde


def _nfc(text):
    # Aus dem Finder kopierte Namen kommen oft zerlegt (A + Trema); im Index stehen sie als NFC.
    return unicodedata.normalize("NFC", text or "")


def _alle_teile(client, sammlung):
    je, versatz = defaultdict(list), None
    while True:
        teil, versatz = client.scroll(sammlung, limit=1000, offset=versatz,
                                      with_payload=True, with_vectors=False)
        for pt in teil:
            je[_nfc(pt.payload.get("quelle"))].append(pt.payload)
        if versatz is None:
            return je


def _zeichen(pfad):
    """Zeichen im PDF-Textlayer. Ohne `ingest`, das docling mitlädt."""
    if not pfad or not pfad.lower().endswith(".pdf"):
        return None
    import pypdfium2
    doc = pypdfium2.PdfDocument(pfad)
    try:
        return sum(len(doc[i].get_textpage().get_text_range()) for i in range(len(doc))) or None
    except Exception:
        return None
    finally:
        doc.close()


def main():
    from qdrant_client import QdrantClient
    from adressierung import register
    from config import QDRANT_URL, COLLECTION, CORPUS_DIR

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("datei", nargs="?", help="Dateiname wie im Register")
    p.add_argument("--alle", action="store_true", help="alle Dokumente, nur Auffällige zeigen")
    a = p.parse_args()
    if not a.datei and not a.alle:
        p.error("Dateiname oder --alle angeben")

    je = _alle_teile(QdrantClient(url=QDRANT_URL), COLLECTION)
    reg = register()
    pfade = {_nfc(f): os.path.join(w, f) for w, _, fs in os.walk(os.path.realpath(CORPUS_DIR)) for f in fs}
    namen = sorted(je) if a.alle else [_nfc(os.path.basename(a.datei))]
    print(f"Sammlung {COLLECTION!r}. Grenzwerte: Text ≥ {TEXT_MINDESTENS} %, Nummern ≥ "
          f"{NUMMERN_MINDESTENS} je 100 Teile, höchstens {BAUSTEINE_FEHLEN_HOECHSTENS} Baustein fehlt.\n")
    durchgefallen = 0
    for name in namen:
        teile = je.get(name, [])
        art = (teile[0].get("art") if teile else None) or (reg.get(name) or {}).get("art")
        befunde = bewerten(teile, _zeichen(pfade.get(name)), art, name, gefunden=name in pfade)
        schlecht = any(b["ok"] is False for b in befunde)
        durchgefallen += schlecht
        if a.alle and not schlecht:
            continue
        print(f"{'NICHT OK' if schlecht else 'OK'}  {name}")
        for b in befunde:
            zeichen = {True: "ok", False: "NICHT OK", None: "–"}[b["ok"]]
            print(f"    {b['pruefung']:20} {b['wert']:22} {zeichen}")
    if a.alle:
        print(f"\n{durchgefallen} von {len(namen)} Dokumenten auffällig.")
    sys.exit(1 if durchgefallen else 0)


if __name__ == "__main__":
    main()
