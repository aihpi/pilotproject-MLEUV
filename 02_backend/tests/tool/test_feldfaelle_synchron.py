"""Die Feldfälle sehen die Felder so wie der Betrieb (#9).

Der Betrieb schickt Beschriftung, Optionen und Hilfetext aus packages/shared an das Modell.
Liest `eval_feld` eine eigene Kopie, misst es einen Prompt, den niemand benutzt.
"""
import eval_feld
import nachspielen


def test_eval_feld_nimmt_die_felder_aus_shared(felder_aus_shared):
    felder, _ = eval_feld.laden()
    felder_aus_shared(nachspielen.FELDQUELLE.get("quelle"))
    shared = {f["id"]: f for f in nachspielen.felddefinitionen()}
    abweichend = [fid for fid, f in felder.items() if fid in shared and (
        f.get("label") != shared[fid]["label"]
        or (f.get("help") or "") != (shared[fid].get("help") or ""))]
    assert abweichend == []
    assert felder["purposeBindingYears"].get("help")
