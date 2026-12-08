"""Zustand von Suchindex und Musterbausteinen (#7, BF-28). Ohne Qdrant: der Client ist gestubbt."""
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import api


class _Client:
    def __init__(self, *, da=True, n=5, fehler=None, **_):
        self.da, self.n, self.fehler = da, n, fehler

    def collection_exists(self, name):
        if self.fehler:
            raise self.fehler
        return self.da

    def count(self, name, exact=None):
        self.exact = exact
        return SimpleNamespace(count=self.n)

    def close(self):
        pass


def _mit(monkeypatch, **zustand):
    erstellt = []

    def neu(*a, **k):
        c = _Client(**zustand)
        erstellt.append((k, c))
        return c
    monkeypatch.setattr(api.qdrant_client, "QdrantClient", neu)
    monkeypatch.setattr(api.musterbausteine, "laden", lambda pfad=None: {1: [{"text": "x"}]})
    return erstellt


@pytest.mark.parametrize("zustand, erwartet", [
    ({"n": 7}, ("ok", 7)),
    ({"n": 0}, ("leer", 0)),
    ({"da": False}, ("fehlt", None)),
    ({"fehler": ConnectionError("weg")}, ("nicht_erreichbar", None)),
])
def test_status_unterscheidet_die_zustaende(monkeypatch, zustand, erwartet):
    erstellt = _mit(monkeypatch, **zustand)
    r = TestClient(api.app).get("/status")
    assert r.status_code == 200
    s = r.json()["suchindex"]
    assert (s["zustand"], s["stuecke"]) == erwartet
    assert s["sammlung"] == api.COLLECTION
    # Eigener Client mit kurzem Zeitlimit und ohne Versionsabfrage: Ein hängendes Qdrant soll
    # unter dem Zeitlimit der Node-Seite bleiben.
    k, c = erstellt[0]
    assert k.get("timeout") and k["timeout"] <= 3 and k.get("check_compatibility") is False
    if s["zustand"] in ("ok", "leer"):
        assert c.exact is True


def test_status_meldet_fehlende_musterbausteine_getrennt(monkeypatch):
    _mit(monkeypatch)
    monkeypatch.setattr(api.musterbausteine, "laden",
                        lambda pfad=None: {} if pfad == api.musterbausteine.ZIEL_GAK else {1: []})
    v = TestClient(api.app).get("/status").json()["musterbausteine"]
    assert v == {"land": True, "gak": False}


def test_gegenprobe_gesundheit_fragt_qdrant_nicht(monkeypatch):
    # /gesundheit ist Start-, Bereitschafts- und Lebensprobe: hinge sie an Qdrant, startete
    # Kubernetes den Dienst neu, sobald Qdrant hakt. Erfasst nur Aufrufe über
    # `qdrant_client.QdrantClient`; dass die Proben auf /gesundheit zeigen, prüft test_k8s.py.
    def nie(*a, **k):
        raise AssertionError("/gesundheit darf Qdrant nicht fragen")
    monkeypatch.setattr(api.qdrant_client, "QdrantClient", nie)
    assert TestClient(api.app).get("/gesundheit").status_code == 200


def test_unlesbare_musterbausteine_gelten_als_fehlend(monkeypatch):
    _mit(monkeypatch)

    def kaputt(pfad=None):
        raise ValueError("kaputte YAML")
    monkeypatch.setattr(api.musterbausteine, "laden", kaputt)
    r = TestClient(api.app).get("/status")
    assert r.status_code == 200 and r.json()["musterbausteine"] == {"land": False, "gak": False}
