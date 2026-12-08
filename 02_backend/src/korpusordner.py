"""In welchem Ordner des MLEUV-Bestands eine Korpusdatei liegt.

Die Ordnernummer ist die Einordnung des MLEUV selbst (11 = ELER-kofinanzierte Richtlinien).
Sie ist verlässlicher als ein Suchbegriff: „ELER“ steht auch in Landesrichtlinien, die nur
die Kumulierung ausschließen.
"""
import functools
import os
from pathlib import Path

from config import CORPUS_DIR

ELER_ORDNER = "11"


@functools.lru_cache(maxsize=1)
def _ordnerkarte():
    karte, doppelt = {}, set()
    for wurzel, _, dateien in os.walk(CORPUS_DIR):
        ordner = os.path.relpath(wurzel, CORPUS_DIR).split(os.sep)[0][:2]
        for d in dateien:
            if d in karte and karte[d] != ordner:
                doppelt.add(d)
            karte[d] = ordner
    # Gleicher Name in zwei Ordnern: lieber keine Angabe als eine falsche.
    return {d: o for d, o in karte.items() if d not in doppelt}


def ordner_von(datei):
    return _ordnerkarte().get(Path(datei or "").name)
