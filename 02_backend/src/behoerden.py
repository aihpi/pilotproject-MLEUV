"""Behördenkürzel und ihre amtlichen Namen (BF-22).

Die Namen stehen so in den Landesrichtlinien des Korpus. Das Modell schreibt Kürzel sonst
frei aus und hat dabei schon einen Namen erfunden. Neue Einträge nur mit Beleg.
"""
import re

BEHOERDEN = {
    "ILB": "Investitionsbank des Landes Brandenburg",
    "LfU": "Landesamt für Umwelt",
    "LELF": "Landesamt für Ländliche Entwicklung, Landwirtschaft und Flurneuordnung",
}

_KLAMMER = re.compile(
    r"([A-ZÄÖÜ][^()\n.;]{3,140}?)\s*\((" + "|".join(BEHOERDEN) + r")\)")


def ausschreiben(text):
    """Ein alleinstehendes Kürzel durch „Name (Kürzel)“ ersetzen, wenn der Name fehlt."""
    for kuerzel, name in BEHOERDEN.items():
        if name in text:
            continue
        text = re.sub(rf"(?<![(\w-]){kuerzel}(?![)\w-])", f"{name} ({kuerzel})", text, count=1)
    return text


def ohne_genitiv(text):
    """„des Landesamtes für Umwelt“ → „des Landesamt für Umwelt“, damit der Name vergleichbar wird."""
    return re.sub(r"\b(Landesamt|Bundesamt)e?s\b", r"\1", text)


def pruefe(text):
    """Befunde für Kürzel, deren ausgeschriebener Name nicht der amtliche ist."""
    befunde = []
    for m in _KLAMMER.finditer(text or ""):
        davor, kuerzel = re.sub(r"\s+", " ", m.group(1)).strip(), m.group(2)
        name = BEHOERDEN[kuerzel]
        # Erlaubt: der amtliche Name, auch im Genitiv und mit Ortszusatz („… Umwelt Brandenburg
        # (LfU)“), oder das Kürzel selbst vor der Klammer. Jeder andere Zusatz ist ein Fehler.
        genitiv = ohne_genitiv(davor)
        ohne_ort = re.sub(r"\s+(?:des Landes\s+)?Brandenburg$", "", genitiv)
        if not (genitiv.endswith(name) or ohne_ort.endswith(name) or davor.endswith(kuerzel)):
            befunde.append(f"„{kuerzel}“ ist falsch ausgeschrieben: „{davor}“. "
                           f"Richtig ist „{name}“.")
    return befunde
