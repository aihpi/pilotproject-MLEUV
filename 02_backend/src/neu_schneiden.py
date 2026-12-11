"""Index nach Gliederungsnummern neu schneiden (#5), aus einer bestehenden Sammlung.

Der docling-Schnitt richtet sich nach Token und Überschrift, nicht nach der Gliederung: Am
10.12.2026 enthielten 804 von 5 510 Stücken (14 %) zwei oder mehr Gliederungspunkte, etwa
„5.1“ bis „5.7“ unter dem Etikett „5.1“. Gezeigt und gefiltert wird zudem der Elternblock
(`parent_text`, alle Stücke gleicher Überschrift), sodass auch ein feinerer Schnitt das
Etikett allein ändern würde. Dieses Skript schneidet jedes Stück einer Richtlinie an seinen
Gliederungspunkten und bildet die Elternblöcke je Nummer.

Gelesen wird der Text der Quellsammlung, nicht die PDFs: docling für 101 Dateien dauert
Stunden, der Text ist schon extrahiert und gesäubert. Neu entstehen nur Schnitt, Eltern und
Vektoren. Die Quellsammlung wird nicht verändert.

    python src/neu_schneiden.py --probe                      # nur zählen
    python src/neu_schneiden.py --ziel mleuv_gliederung_<Datum>   # bauen, immer unter neuem Namen
    COLLECTION=mleuv_gliederung_<Datum> python src/bausteine_schreiben.py
"""
import argparse
import re
import uuid
from collections import Counter, defaultdict

import adressierung
from config import ROH_COLLECTION as QUELLE_VORGABE

# Gliederungsnummer als eigene Zeile, wie docling Aufzählungen ausgibt: „- 5.2 Finanzierungsart“.
# Höchstens zwei Ziffern je Stufe und keine Ziffer danach: „31.12.2025“, „2.500“ und „2023“
# passen damit nicht. Verweise im Satz („nach den Nummern 2.1, 2.3“) stehen nicht am
# Zeilenanfang und schneiden ebenfalls nicht.
_KANDIDAT = re.compile(r"(?m)^[ \t]*(?:[-–•][ \t]*)?(\d{1,2}(?:\.\d{1,2}){0,3})\.?(?!\d)[ \t]+(?=\S)")

# Zellen einer von docling aufgelösten Tabelle: „D.1.4, 1 = Von der Förderung.“
_ZELLE = re.compile(r"(?:[A-Z]\.)?\d+(?:\.\d+)*,\s*\d+\s*=[^.]*\.?")

# Ein Teil, der nach Entfernen der Zellen weniger Text behält, ist ein Tabellenrest.
TABELLENREST_ZEICHEN = 40

# Eine Gliederungsnummer, wie sie als Stücknummer taugt: dieselbe Form wie ein Kandidat.
_NUMMER = re.compile(r"\d{1,2}(?:\.\d{1,2}){0,3}")

ARTEN = {"richtlinie", "muster"}


def _stufen(n):
    return [int(t) for t in n.split(".")]


def setzt_fort(alt, neu):
    """Darf `neu` auf `alt` folgen? Nur echte Fortsetzungen der Gliederung schneiden.

    Erlaubt: dieselbe Ebene +1 (5.2 → 5.3, eine Lücke 5.2 → 5.4 kommt nach Streichungen vor),
    eine Ebene tiefer mit 1 (5.2 → 5.2.1), eine höhere Ebene +1 und darunter 1 (5.2.3 → 5.3,
    5.9 → 6.1). Kein Neuanfang bei 1 innerhalb einer Richtlinie: Das wäre eine innere Liste.
    """
    n = _stufen(neu)
    if alt is None:
        return n[0] <= 3 and all(x == 1 for x in n[1:])
    a = _stufen(alt)
    if n == a:
        return False
    k = 0
    while k < min(len(a), len(n)) and a[k] == n[k]:
        k += 1
    if k == len(a):                                   # tiefer: 5.2 → 5.2.1
        return len(n) == len(a) + 1 and n[k] == 1
    if k == len(n):                                   # gröber, dieselbe Stelle: 5.2 → 5
        return False
    schritt = n[k] - a[k]
    gleiche_ebene = k == len(n) - 1 == len(a) - 1
    if not (schritt == 1 or (schritt == 2 and gleiche_ebene)):
        return False
    return all(x == 1 for x in n[k + 1:])


def schneiden(text, laufend):
    """[(nummer oder None, teiltext)]. None: Text vor dem ersten Schnitt, erbt die laufende Nummer.

    Die Teile ergeben, mit Zeilenumbruch verbunden, wieder genau den Text.
    """
    schnitte, aktuell, innere_liste = [], laufend, False
    for m in _KANDIDAT.finditer(text or ""):
        nr = m.group(1)
        # Das Stück beginnt mit seiner eigenen Nummer: ein Schnitt am Anfang, damit der Teil
        # als geschnitten zählt und nicht als geerbt.
        if m.start() == 0 and nr == aktuell:
            schnitte.append((0, nr))
            continue
        einstufig = "." not in nr
        # Nach einer inneren Liste „1. … 2. …“ unter 4.2 wäre „5.“ ein Listeneintrag, kein
        # Abschnitt 5. Einstufige Sprünge erst wieder nach dem nächsten mehrstufigen Schnitt.
        if einstufig and innere_liste and aktuell and "." in aktuell:
            continue
        if setzt_fort(aktuell, nr):
            schnitte.append((m.start(), nr))
            aktuell, innere_liste = nr, False
        elif einstufig and nr == "1":
            innere_liste = True
    if not schnitte:
        return [(None, text)]
    teile = []
    if schnitte[0][0] > 0:
        # Ohne den Zeilenumbruch vor dem Schnitt, sonst nichts weg: Leerzeilen bleiben.
        teile.append((None, text[:schnitte[0][0] - 1]))
    for i, (pos, nr) in enumerate(schnitte):
        ende = schnitte[i + 1][0] - 1 if i + 1 < len(schnitte) else len(text)
        teile.append((nr, text[pos:ende]))
    return teile


def eltern(teile, max_zeichen):
    """Elternschlüssel je Teil: aufeinanderfolgende Teile gleicher Nummer, neu an der Grenze.

    An der Grenze beginnt ein neuer Block, statt abzuschneiden: Sonst stünde ein Teil hinter
    der Grenze nicht in dem Block, der für ihn gezeigt wird.
    """
    schluessel, gruppe, laenge, vorher = [], 0, 0, object()
    for nr, t in teile:
        if schluessel and (nr != vorher or laenge + len(t) + 1 > max_zeichen):
            gruppe += 1
            laenge = 0
        schluessel.append(gruppe)
        laenge += len(t) + 1
        vorher = nr
    return schluessel


def elterntexte(teile, max_zeichen):
    keys = eltern(teile, max_zeichen)
    texte = defaultdict(list)
    for k, (_, t) in zip(keys, teile):
        texte[k].append(t)
    return ["\n".join(texte[k]) for k in keys]


def ueberschrift_fuer(ueberschrift, nummer, quellnummer=None):
    """Die Überschrift nur, wenn sie zur Nummer des Teils passt.

    `bausteine_schreiben` wertet die Überschrift vor der Nummer aus, und zwar den ganzen Pfad.
    Ein Teil 6.1 aus einem Stück unter „5. Art, Umfang > Zuwendungsfähige Ausgaben“ bekäme
    sonst Baustein 5. Geleert wird deshalb, wenn ein Glied des Pfads eine andere erste Stufe
    nennt, oder wenn der Teil in einen anderen Hauptabschnitt geschnitten wurde als das
    Quellstück, dessen Überschrift ohne Nummer nicht verrät, wohin sie gehört.
    """
    if not ueberschrift or not nummer or not _NUMMER.fullmatch(nummer):
        return ueberschrift or ""
    erste = _stufen(nummer)[0]
    for glied in ueberschrift.split(" > "):
        m = adressierung._NUMMER_UEBERSCHRIFT.match(glied)
        if m and _NUMMER.fullmatch(m.group(1)) and _stufen(m.group(1))[0] != erste:
            return ""
    if quellnummer and _NUMMER.fullmatch(quellnummer) and _stufen(quellnummer)[0] != erste:
        return ""
    return ueberschrift


def tabellenrest(text):
    zellen = _ZELLE.findall(text or "")
    return len(zellen) >= 2 and len(_ZELLE.sub("", text).strip()) < TABELLENREST_ZEICHEN


def wird_geschnitten(pl, eintrag):
    art = (pl or {}).get("art") or (eintrag or {}).get("art")
    return art in ARTEN and not (eintrag or {}).get("struktur_fehlt")


# Felder, die je Teil neu entstehen oder von einem Nachfolgeskript neu geschrieben werden.
_NEU = {"text", "chunk_index", "nummer", "nummer_quelle", "parent_text", "parent_id",
        "abschnitt", "baustein", "verweise"}


def dokument_teilen(name, stuecke, eintrag, max_zeichen):
    """Neue Payloads eines Dokuments. `stuecke`: Payloads der Quelle, nach chunk_index sortiert.

    Ergibt (payloads, zaehler).
    """
    z = Counter()
    textlayer = not any((pl.get("abschnitt") or "").strip() for pl in stuecke)
    schneidbar = (not textlayer and stuecke and wird_geschnitten(stuecke[0], eintrag))
    if not schneidbar:
        # Ungeschnitten: Payload und Eltern wie in der Quelle.
        return [dict(pl) for pl in stuecke], Counter(ungeschnitten=len(stuecke))

    roh, laufend = [], None
    for pl in stuecke:
        # Eine eigene Nummer aus `adressierung` hat Vorrang: Sie kennt Neuanfänge
        # (Richtlinienteile A, B, …), die `setzt_fort` absichtlich nicht zulässt. Eine geerbte
        # Nummer ist dagegen die erste des Vorgängers und älter als die laufende; und was
        # `adressierung` aus „31.12.2025“ oder „2.500“ am Stückanfang macht, ist keine.
        quell = pl.get("nummer")
        eigen = (quell if quell and pl.get("nummer_quelle") != "vererbt"
                 and _NUMMER.fullmatch(quell) else None)
        erbe = eigen or laufend
        teile = schneiden(pl.get("text") or "", erbe)
        for nr, t in teile:
            if tabellenrest(t):
                z["tabellenrest"] += 1
                continue
            eigene = nr is not None
            nummer = nr if eigene else erbe
            roh.append((pl, nummer, t, eigene))
            if eigene:
                laufend = nr
        z["geschnitten" if len(teile) > 1 else "ganz"] += 1

    paare = [(n, t) for _, n, t, _ in roh]
    keys = eltern(paare, max_zeichen)
    ptexte = elterntexte(paare, max_zeichen)
    raus = []
    for idx, ((pl, nummer, t, eigene), k, pt) in enumerate(zip(roh, keys, ptexte)):
        neu = {f: v for f, v in pl.items() if f not in _NEU}
        neu.update({
            "text": t,
            "chunk_index": idx,
            "parent_text": pt,
            "parent_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{name}:teil:{k}")),
            "abschnitt": ueberschrift_fuer(pl.get("abschnitt"), nummer, pl.get("nummer")),
        })
        if nummer:
            neu["nummer"] = nummer
            neu["nummer_quelle"] = "schnitt" if eigene else "vererbt"
        raus.append(neu)
    z["teile"] = len(raus)
    return raus, z


def embed_batch(texte, versuche=4):
    """Einbetten mit Wiederholung. Eigene Fassung, weil `ingest` docling mitlädt."""
    import time
    from llm import embed
    for versuch in range(versuche):
        try:
            return embed(texte)
        except Exception as e:
            if versuch == versuche - 1:
                raise
            print(f"  Embedding-Fehler ({type(e).__name__}); neuer Versuch", flush=True)
            time.sleep(2 ** versuch)


def _alle(client, sammlung):
    punkte, versatz = [], None
    while True:
        teil, versatz = client.scroll(sammlung, limit=1000, offset=versatz,
                                      with_payload=True, with_vectors=False)
        punkte += teil
        if versatz is None:
            return punkte


def main():
    from qdrant_client import QdrantClient, models
    from config import QDRANT_URL, EMBED_BATCH, PARENT_MAX_CHARS

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--quelle", default=QUELLE_VORGABE)
    p.add_argument("--ziel",
                   help="neuer Name, z. B. mleuv_gliederung_<Datum>; danach COLLECTION umstellen")
    p.add_argument("--probe", action="store_true", help="nur zählen, nichts schreiben")
    p.add_argument("--weiter", action="store_true", help="Dokumente überspringen, die im Ziel schon liegen")
    a = p.parse_args()
    if not a.probe and not a.ziel:
        p.error("--ziel fehlt (zum Bauen immer ein neuer Name)")
    # Die Quelle nie. Eine vorhandene Sammlung, auch die des Werkzeugs, nur mit --weiter (unten).
    if a.ziel in (a.quelle, "mleuv_durchstich", "mleuv_neu"):
        raise SystemExit(f"Ziel {a.ziel!r} ist geschützt; die Quelle wird nur gelesen.")

    client = QdrantClient(url=QDRANT_URL)
    reg = adressierung.register()
    je_dok = defaultdict(list)
    for pt in _alle(client, a.quelle):
        je_dok[pt.payload.get("quelle")].append(pt.payload)
    print(f"{sum(map(len, je_dok.values()))} Stücke aus {len(je_dok)} Dokumenten in {a.quelle!r}.")

    gesamt, ergebnis = Counter(), {}
    for name, stuecke in sorted(je_dok.items()):
        stuecke.sort(key=lambda pl: pl.get("chunk_index", 0))
        payloads, z = dokument_teilen(name, stuecke, reg.get(name, {}), PARENT_MAX_CHARS)
        gesamt += z
        ergebnis[name] = payloads
    print(f"Ergebnis: {sum(map(len, ergebnis.values()))} Teile. " +
          ", ".join(f"{k} {v}" for k, v in sorted(gesamt.items())))
    if a.probe:
        return

    from sparse import sparse_many
    if client.collection_exists(a.ziel) and not a.weiter:
        raise SystemExit(f"{a.ziel!r} gibt es schon. Löschen oder --weiter.")
    vorhanden = Counter()
    if client.collection_exists(a.ziel):
        vorhanden = Counter(pt.payload.get("quelle") for pt in _alle(client, a.ziel))
    else:
        dim = len(embed_batch(["probe"])[0])
        client.create_collection(
            a.ziel,
            vectors_config={"dense": models.VectorParams(size=dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
    for i, (name, payloads) in enumerate(sorted(ergebnis.items()), 1):
        if not payloads or vorhanden[name] == len(payloads):
            continue
        if vorhanden[name]:
            # Halb geschrieben (Abbruch mitten im Dokument): ganz neu schreiben.
            client.delete(a.ziel, points_selector=models.Filter(must=[models.FieldCondition(
                key="quelle", match=models.MatchValue(value=name))]))
        texte = [pl["text"] for pl in payloads]
        dvecs = []
        for j in range(0, len(texte), EMBED_BATCH):
            dvecs.extend(embed_batch(texte[j:j + EMBED_BATCH]))
        svecs = sparse_many(texte)
        punkte = [models.PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{name}:{pl['chunk_index']}")),
                                     vector={"dense": dv, "bm25": sv}, payload=pl)
                  for pl, dv, sv in zip(payloads, dvecs, svecs)]
        for j in range(0, len(punkte), 128):
            client.upsert(collection_name=a.ziel, points=punkte[j:j + 128])
        print(f"  [{i}/{len(ergebnis)}] {len(punkte)} Teile", flush=True)
    print(f"Fertig: {a.ziel!r}. Danach: COLLECTION={a.ziel} python src/bausteine_schreiben.py")


if __name__ == "__main__":
    main()
