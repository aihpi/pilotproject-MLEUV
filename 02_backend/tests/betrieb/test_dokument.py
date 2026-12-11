"""Quelldokument ausliefern (#48). Die Schranken liegen allein hier, der Node-Dienst leitet nur weiter.

Darum muss jede Schranke einen eigenen Fall haben: Fällt eine weg, liefert der Cluster
Dateien aus, die niemand anfragen darf.
"""
import os
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

import api

PDF = b"%PDF-1.4 probe"


@pytest.fixture
def korpus(tmp_path, monkeypatch):
    wurzel = tmp_path / "korpus"
    (wurzel / "03 Ordner").mkdir(parents=True)
    (wurzel / "03 Ordner" / "RL Probe ä.pdf").write_bytes(PDF)
    draussen = tmp_path / "draussen.pdf"
    draussen.write_bytes(b"geheim")
    os.symlink(draussen, wurzel / "03 Ordner" / "verweis.pdf")
    (tmp_path / "frei.pdf").write_bytes(b"nicht im Korpus")
    (wurzel / "03 Ordner" / "entwurf.pdf").write_bytes(b"Entwurf")
    (wurzel / "03 Ordner" / "..verweis.pdf").write_bytes(b"Punkte")
    monkeypatch.setattr(api, "CORPUS_DIR", str(wurzel))
    monkeypatch.setattr(api, "register", lambda: {
        "RL Probe ä.pdf": {}, "verweis.pdf": {}, "fehlt.pdf": {}})
    return TestClient(api.app)


def test_registrierte_datei_kommt_als_pdf(korpus):
    r = korpus.get("/dokument/RL%20Probe%20%C3%A4.pdf")
    assert r.status_code == 200
    assert r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    kopf = r.headers["content-disposition"]
    assert kopf.startswith("inline;")
    assert "filename*=UTF-8''RL%20Probe%20%C3%A4.pdf" in kopf
    assert kopf.isascii()


def test_zeichen_ausserhalb_latin1_im_namen_bricht_nicht(korpus, tmp_path, monkeypatch):
    name = "RL Probe – €.pdf"
    (tmp_path / "korpus" / "03 Ordner" / name).write_bytes(PDF)
    monkeypatch.setattr(api, "register", lambda: {name: {}})
    r = korpus.get("/dokument/" + quote(name))
    assert r.status_code == 200
    assert r.headers["content-disposition"].isascii()


def test_nicht_registriert_ergibt_404(korpus):
    r = korpus.get("/dokument/frei.pdf")
    assert r.status_code == 404
    assert "register" in r.json()["detail"]


def test_pfad_nach_oben_scheitert_schon_am_router(korpus):
    # Starlette dekodiert %2F vor dem Routing; {datei} passt auf keinen Schrägstrich. Die
    # Registerschranke erreicht dieser Fall nie, sie prüft der nächste Test.
    r = korpus.get("/dokument/..%2F..%2F.env")
    assert r.status_code == 404
    assert r.json()["detail"] == "Not Found"


def test_nicht_registrierte_datei_im_korpus_ergibt_404(korpus):
    # Auf dem Volume liegen Formulare und Entwürfe neben den registrierten Dateien.
    for name in ("entwurf.pdf", "..verweis.pdf"):
        r = korpus.get("/dokument/" + quote(name))
        assert r.status_code == 404
        assert r.json()["detail"] == "Nicht im Dokumentregister."


def test_registriert_aber_nicht_auf_der_platte_ergibt_404(korpus):
    r = korpus.get("/dokument/fehlt.pdf")
    assert r.status_code == 404
    assert "nicht gefunden" in r.json()["detail"]


def test_verweis_aus_dem_korpus_hinaus_ergibt_403(korpus):
    r = korpus.get("/dokument/verweis.pdf")
    assert r.status_code == 403
    assert r.content != b"geheim"


def _word(pfad, text, link=None):
    import docx
    doc = docx.Document()
    absatz = doc.add_paragraph(text)
    if link:
        from docx.opc.constants import RELATIONSHIP_TYPE as RT
        from docx.oxml.shared import OxmlElement, qn
        rid = doc.part.relate_to(link, RT.HYPERLINK, is_external=True)
        h = OxmlElement("w:hyperlink")
        h.set(qn("r:id"), rid)
        lauf, t = OxmlElement("w:r"), OxmlElement("w:t")
        t.text = "Verweis"
        lauf.append(t)
        h.append(lauf)
        absatz._p.append(h)
    doc.save(pfad)


@pytest.fixture
def mit_word(korpus, tmp_path, monkeypatch):
    ordner = tmp_path / "korpus" / "03 Ordner"
    _word(ordner / "Merkblatt.docx", "Absatz mit <script>alert(1)</script> als Text",
          link="javascript:alert(2)")
    _word(ordner / "Hinweis ä.docx", "Mehr unter", link="https://example.org/pfad?a=1&b=2")
    _word(ordner / "gross.docx", "Gross", link="  JAVASCRIPT:alert(3)")
    _word(ordner / "post.docx", "Post", link="mailto:stelle@example.org")
    (ordner / "falsch.docx").write_bytes(PDF)
    monkeypatch.setattr(api, "register", lambda: {
        "Merkblatt.docx": {}, "falsch.docx": {}, "RL Probe ä.pdf": {}, "Hinweis ä.docx": {},
        "gross.docx": {}, "post.docx": {}})
    return korpus


def test_word_kommt_als_html_mit_csp_sandbox(mit_word):
    # Word-Dateien zeigt kein Browser im iframe an; ohne Umwandlung lädt er sie herunter.
    r = mit_word.get("/dokument/Merkblatt.docx")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "Absatz mit" in r.text
    csp = r.headers["content-security-policy"]
    for teil in ("default-src 'none'", "sandbox", "base-uri 'none'", "form-action 'none'"):
        assert teil in csp
    assert r.headers["x-content-type-options"] == "nosniff"


def test_skript_im_word_text_bleibt_text(mit_word):
    r = mit_word.get("/dokument/Merkblatt.docx")
    assert "<script" not in r.text
    assert "&lt;script" in r.text


def test_kaputte_word_datei_ergibt_lesbaren_fehler(mit_word):
    r = mit_word.get("/dokument/falsch.docx")
    assert r.status_code == 500
    assert r.json()["detail"].startswith("Word-Datei ließ sich nicht umwandeln")


def test_umwandlung_nimmt_nur_word_an():
    # Sonst liefe eine falsch benannte PDF durch die Layoutstrecke, die Modelle nachlädt.
    from docling.datamodel.base_models import InputFormat
    assert api._word_konverter().allowed_formats == [InputFormat.DOCX]


def test_gegenprobe_pdf_bleibt_pdf_ohne_sandbox(mit_word):
    r = mit_word.get("/dokument/RL%20Probe%20%C3%A4.pdf")
    assert r.headers["content-type"] == "application/pdf"
    assert "sandbox" not in r.headers.get("content-security-policy", "")


# --- #11 Nachträge -----------------------------------------------------------------------

@pytest.mark.parametrize("datei", ["Merkblatt.docx", "gross.docx", "post.docx"])
def test_links_werden_text_ohne_fremdes_ziel(mit_word, datei):
    # Ein Klick lud die Zielseite im iframe der Vorschau; auch ein javascript:-Link bleibt Text.
    r = mit_word.get(f"/dokument/{datei}")
    assert r.status_code == 200 and "<a " not in r.text.lower()
    assert "Verweis" in r.text  # der Linktext bleibt
    assert "javascript" not in r.text.lower() and "mailto" not in r.text.lower()


def test_http_link_bleibt_als_lesbare_adresse(mit_word):
    r = mit_word.get("/dokument/Hinweis ä.docx")
    assert "<a " not in r.text.lower()
    assert "Verweis (https://example.org/pfad?a=1&amp;b=2)" in r.text


def test_word_wird_als_html_gespeichert(mit_word):
    kopf = mit_word.get("/dokument/Hinweis ä.docx").headers["content-disposition"]
    assert 'filename="Hinweis -.html"' in kopf and "filename*=UTF-8''Hinweis%20%C3%A4.html" in kopf


def test_gegenprobe_pdf_behaelt_seinen_namen(mit_word):
    assert "RL%20Probe%20%C3%A4.pdf" in mit_word.get("/dokument/RL Probe ä.pdf").headers["content-disposition"]


def test_gleichzeitige_umwandlungen_bekommen_ihren_eigenen_inhalt(tmp_path, monkeypatch):
    import threading
    monkeypatch.setattr(api, "_word", None)
    a, b = tmp_path / "a.docx", tmp_path / "b.docx"
    _word(a, "Inhalt A")
    _word(b, "Inhalt B")
    start, ergebnis = threading.Barrier(4), {}

    def lauf(i, pfad):
        start.wait()
        ergebnis[i] = api.word_als_html(str(pfad))
    laeufe = [threading.Thread(target=lauf, args=(i, a if i % 2 else b)) for i in range(4)]
    for t in laeufe:
        t.start()
    for t in laeufe:
        t.join(60)
    assert len(ergebnis) == 4
    for i, html in ergebnis.items():
        assert ("Inhalt A" in html) == bool(i % 2) and ("Inhalt B" in html) == (not i % 2)


def test_belegte_umwandlung_meldet_sich_statt_zu_haengen(mit_word, monkeypatch):
    monkeypatch.setattr(api, "WORD_WARTEN", 0.1)
    api._umwandeln_sperre.acquire()
    try:
        r = mit_word.get("/dokument/Merkblatt.docx")
    finally:
        api._umwandeln_sperre.release()
    assert r.status_code == 503 and "gerade umgewandelt" in r.json()["detail"]
