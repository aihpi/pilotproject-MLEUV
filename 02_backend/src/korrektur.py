"""Eine Korrektur zu verworfenen Vorschlägen als Anweisung je Feld lesen (BF-07).

Das Modell deutet, die Prüfung danach ist fest: nur bekannte Felder, nur die bekannten Aktionen,
ein Ziel nur aus der Feldliste. Was nicht passt, wird zu "unklar"; der Server fragt dann nach.
"""
from pathlib import Path

from bmds_prompt_loader import PromptLoader
from bmds_prompt_security import sanitize_and_wrap

from config import BASE
from judge_antwort import json_aus
from llm import chat

loader = PromptLoader(Path(BASE) / "prompts", lang="de")

AKTIONEN = {"behalten", "streichen", "ersetzen", "verschieben", "nachfragen"}


def _liste(eintraege):
    return "\n".join(f"- {e['feld']} ({e.get('label') or e['feld']}): {e.get('wert', '')}"
                     for e in eintraege)


def anweisungen_pruefen(roh, vorschlaege, felder):
    """Modellantwort auf gültige Anweisungen bringen: je Vorschlag genau eine, dazu Ergänzungen."""
    bekannt = {v["feld"] for v in vorschlaege}
    ziele = {f["feld"] for f in felder}
    gelesen = {}
    ergaenzt = []
    for a in (roh or {}).get("anweisungen") or []:
        feld, aktion = a.get("feld"), a.get("aktion")
        if aktion == "ergaenzen":
            wert = str(a.get("wert") or "").strip()
            if a.get("ziel") in ziele and wert:
                ergaenzt.append({"aktion": "ergaenzen", "ziel": a["ziel"], "wert": wert})
            continue
        if feld not in bekannt or aktion not in AKTIONEN or feld in gelesen:
            continue
        wert = str(a.get("wert") or "").strip()
        if aktion == "ersetzen" and not wert:
            continue
        if aktion == "verschieben" and (a.get("ziel") not in ziele or a.get("ziel") == feld):
            continue
        eintrag = {"feld": feld, "aktion": aktion}
        if aktion in ("ersetzen", "verschieben"):
            eintrag["wert"] = wert or next(v.get("wert", "") for v in vorschlaege
                                           if v["feld"] == feld)
        if aktion == "verschieben":
            eintrag["ziel"] = a["ziel"]
        gelesen[feld] = eintrag
    # Ohne gültige Anweisung „unklar“, nicht „behalten“: „kann so bleiben“ ist eine Antwort,
    # eine unlesbare Modellantwort keine (BF-07).
    return [gelesen.get(v["feld"]) or {"feld": v["feld"], "aktion": "unklar"}
            for v in vorschlaege] + ergaenzt


def deuten(vorschlaege, felder, korrektur):
    """vorschlaege/felder: [{feld, label, wert?}]. Ergibt je Vorschlag eine Anweisung, dazu Ergänzungen."""
    prompt = loader.load(
        "korrektur",
        vorschlaege=_liste(vorschlaege),
        felder=_liste(felder),
        korrektur=sanitize_and_wrap(korrektur, tag_name="korrektur",
                                    max_length=4000).wrapped_content,
    )
    text = chat([{"role": "system", "content": prompt.system},
                 {"role": "user", "content": prompt.user}], temperature=0)
    return anweisungen_pruefen(json_aus(text), vorschlaege, felder)
