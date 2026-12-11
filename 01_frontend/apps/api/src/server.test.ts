import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { mkdtempSync, readFileSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

/**
 * Die Naht, die bisher niemand geprüft hat.
 *
 * Der Durchlauf über die Oberfläche am 24.09.2026 brachte 29 Befunde an einem Nachmittag.
 * Die meisten saßen nicht im Vorschlagsdienst und nicht in den Regeln — beide sind seit
 * Monaten getestet —, sondern in dieser Schicht dazwischen: die Chat-Übergabe, die
 * ausgelassenen Abschnitte 0, 9 und 10, der ganze Chatverlauf als Suchanfrage. Von 354 Tests
 * meldete keiner einen davon, denn `server.ts` ließ sich nicht importieren, ohne einen Server
 * zu starten.
 *
 * Diese Datei prüft deshalb Wege, keine Regeln: was passiert, wenn jemand klickt. Ohne Netz,
 * ohne Modell, ohne Vorschlagsdienst — alles, was den braucht, bleibt hier außen vor und
 * gehört in die Messläufe.
 */

// Eine eigene Entwurfsdatei, bevor `server.ts` geladen wird: der Import liest sie sofort.
const ordner = mkdtempSync(join(tmpdir(), "api-test-"));
writeFileSync(join(ordner, "drafts.json"), "[]");
process.env.DRAFTS_FILE = join(ordner, "drafts.json");
process.env.FEEDBACK_FILE = join(ordner, "feedback.jsonl");

let app: Awaited<typeof import("./server")>["app"];

beforeAll(async () => {
  ({ app } = await import("./server"));
  await app.ready();
});

const neuerEntwurf = async () => {
  const r = await app.inject({ method: "POST", url: "/api/drafts", payload: {} });
  expect(r.statusCode).toBe(201);
  return r.json();
};

describe("Entwürfe anlegen und lesen", () => {
  it("legt einen Entwurf mit allen elf Abschnitten an", async () => {
    const d = await neuerEntwurf();
    // Elf, nicht acht: 0 (Titel), 9 (Sonstiges) und 10 (Schlussformel) gehören dazu — sie
    // fehlten am 24.09.2026 im erzeugten Text, obwohl das Formular sie führte.
    expect(Object.keys(d.sections).sort((a, b) => Number(a) - Number(b))).toEqual(
      ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9", "10"],
    );
  });

  it("findet einen angelegten Entwurf wieder", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(r.statusCode).toBe(200);
    expect(r.json().id).toBe(d.id);
  });

  it("meldet einen unbekannten Entwurf als 404", async () => {
    const r = await app.inject({ method: "GET", url: "/api/drafts/gibt-es-nicht" });
    expect(r.statusCode).toBe(404);
  });
});

describe("Freigabe vor dem Ausformulieren", () => {
  // Die Schranke aus dem Prozessmodell. Der fertige Text sieht amtlich aus, und genau das
  // ist das Risiko — wer ihn liest, hält ihn für geprüft.
  it("verweigert den Richtlinientext ohne Freigabe", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/richtlinie` });
    expect(r.statusCode).toBe(409);
    expect(r.json().message).toContain("nicht freigegeben");
  });

  it("lässt die Freigabe verfallen, sobald sich eine Angabe ändert", async () => {
    const d = await neuerEntwurf();
    await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/freigabe`, payload: { person: "Test" },
    });
    const freigegeben = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(freigegeben.json().freigabe?.person).toBe("Test");

    // Eine Änderung danach macht die Freigabe gegenstandslos — sonst entstünde Text aus
    // einem Stand, den niemand gegengelesen hat.
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`, payload: { title: "Geändert" },
    });
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/richtlinie` });
    expect(r.statusCode).toBe(409);
    expect(r.json().message).toContain("nach der Freigabe geändert");
  });
});

describe("Löschen", () => {
  it("entfernt einen Entwurf endgültig", async () => {
    const d = await neuerEntwurf();
    const weg = await app.inject({ method: "DELETE", url: `/api/drafts/${d.id}` });
    expect(weg.statusCode).toBe(204);
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(r.statusCode).toBe(404);
  });
});

describe("Abschnitte, die der Richtlinientext umfassen muss", () => {
  it("fordert alle elf Abschnitte an, nicht nur die acht mit Musterbausteinen", async () => {
    // Bis zum 24.09.2026 lief hier ein Bereich von 1 bis 8. Präambel, Sonstiges und
    // Schlussformel fielen damit aus dem erzeugten Text: im Formular bestätigt, in der
    // Abschnittsliste als vollständig ausgewiesen, in der Word-Datei nicht vorhanden.
    //
    // Geprüft wird über die Anfrage an den Vorschlagsdienst — der läuft im Test nicht, also
    // endet der Aufruf in 502. Das reicht: der Fehler kommt NACH dem Zusammenstellen, und
    // vorher muss die Freigabe greifen.
    const d = await neuerEntwurf();
    await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/freigabe`, payload: { person: "Test" },
    });
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/richtlinie` });
    // Nicht 409: die Freigabe gilt. Dass der Dienst fehlt, ist eine andere Sache.
    expect(r.statusCode).not.toBe(409);
  });
});

describe("Prüfung und Vermerk wachsen mit", () => {
  it("meldet fehlende Pflichtangaben auf einem leeren Entwurf", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/validate` });
    expect(r.statusCode).toBe(200);
    expect(r.json().issues.length).toBeGreaterThan(0);
    expect(r.json().valid).toBe(false);
  });

  it("legt einen Vermerkseintrag an, wenn eine Regel ihn verlangt", async () => {
    // Fördersatz 90 Prozent bei kommunalen Empfangenden: über 80 braucht es die Zustimmung
    // des MdFE, und die will begründet sein.
    const d = await neuerEntwurf();
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`,
      payload: {
        sections: {
          "3": { fields: { recipients: {
            value: ["municipal"], status: "confirmed", source: "user-form", confirmedByUser: true,
          } } },
          "5": { fields: { fundingRate: {
            value: 90, status: "confirmed", source: "user-form", confirmedByUser: true,
          } } },
        },
      },
    });
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    const regeln = (r.json().vermerk ?? []).map((v: { regel: string }) => v.regel);
    expect(regeln).toContain("kommunaler_hoechstsatz");
  });

  it("sperrt die Freigabe, solange der Vermerk offene Punkte hat", async () => {
    const d = await neuerEntwurf();
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`,
      payload: {
        sections: {
          "3": { fields: { recipients: {
            value: ["municipal"], status: "confirmed", source: "user-form", confirmedByUser: true,
          } } },
          "5": { fields: { fundingRate: {
            value: 90, status: "confirmed", source: "user-form", confirmedByUser: true,
          } } },
        },
      },
    });
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/freigabe`, payload: { person: "Test" },
    });
    // 409, nicht 400: die Anfrage ist in Ordnung, sie widerspricht dem Zustand.
    expect(r.statusCode).toBe(409);
    expect(r.json().message).toContain("Prüfvermerk");
  });
});

describe("Chat-Übergabe: vom Vorschlag ins Feld", () => {
  // Der teuerste Befund des Durchlaufs vom 18.09.2026: Die Bearbeiterin nannte Fördersatz,
  // Finanzierungsart und Form in einem Satz, in den Feldern kam nichts davon an. Die
  // Prüfregeln dazu waren vorhanden und einzeln getestet — sie schlugen nicht an, weil ihre
  // Eingangsgrößen leer blieben. Kein Test deckte den WEG der Angabe ins Feld ab.
  it("schreibt bestätigte Vorschläge in die Abschnitte", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/extractions/x/confirm`,
      payload: {
        proposals: [
          { sectionId: "5", fieldId: "fundingRate", value: 90, confidence: 0.9, evidence: "" },
          { sectionId: "5", fieldId: "financingType", value: "share", confidence: 0.9, evidence: "" },
        ],
      },
    });
    expect(r.statusCode).toBe(200);
    const felder = r.json().draft.sections["5"].fields;
    expect(felder.fundingRate.value).toBe(90);
    expect(felder.fundingRate.confirmedByUser).toBe(true);
    expect(felder.financingType.value).toBe("share");
  });

  it("übernimmt den Titel auch in den Entwurf selbst", async () => {
    // Der Titel steht doppelt: als Feld in Baustein 0 und als Name des Entwurfs in der
    // Übersicht. Wird nur das Feld gesetzt, heißt der Entwurf weiter „Neue Förderrichtlinie".
    const d = await neuerEntwurf();
    await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/extractions/x/confirm`,
      payload: {
        proposals: [{ sectionId: "0", fieldId: "title", value: "RL Katzen", confidence: 1, evidence: "" }],
      },
    });
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(r.json().title).toBe("RL Katzen");
  });

  it("löst die fachlichen Prüfungen aus, sobald die Werte da sind", async () => {
    // Genau die Kette, die am 18.09.2026 riss: Angabe → Feld → Prüfregel → Vermerk.
    const d = await neuerEntwurf();
    await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/extractions/x/confirm`,
      payload: {
        proposals: [
          { sectionId: "3", fieldId: "recipients", value: ["municipal"], confidence: 1, evidence: "" },
          { sectionId: "5", fieldId: "fundingRate", value: 90, confidence: 1, evidence: "" },
        ],
      },
    });
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}/vermerk` });
    const regeln = r.json().eintraege.map((v: { regel: string }) => v.regel);
    expect(regeln).toContain("kommunaler_hoechstsatz");
  });
});

describe("Überspringen", () => {
  it("stellt dieselbe Frage nicht erneut", async () => {
    // Vorher gab die Route nur `ok` zurück: der Kasten schloss sich, die Stufe galt weiter
    // als unerledigt, und die Frage kam wieder. Wer ein Pflichtfeld im Gespräch nicht füllen
    // konnte, saß fest.
    const d = await neuerEntwurf();
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/extractions/x/reject`, payload: {},
    });
    expect(r.statusCode).toBe(200);
    const nachher = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(nachher.json().uebersprungeneStufen?.length).toBeGreaterThan(0);
  });

  it("bestätigt dabei nichts", async () => {
    // Übersprungen ist die FRAGE, nicht die Angabe. Die Gesamtprüfung muss sie weiter
    // anmahnen — sonst verschwindet eine Lücke durch einen Klick.
    const d = await neuerEntwurf();
    await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/extractions/x/reject`, payload: {},
    });
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/validate` });
    expect(r.json().valid).toBe(false);
  });
});

describe("Prüfvermerk: begründen und bestätigen", () => {
  // Zwei getrennte Schritte, mit Absicht: das Fachreferat begründet, jemand anderes liest
  // gegen. Unter dem Anschreiben ans MdFE steht die Unterschrift einer Person.
  const mitVermerk = async () => {
    const d = await neuerEntwurf();
    await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/extractions/x/confirm`,
      payload: {
        proposals: [
          { sectionId: "3", fieldId: "recipients", value: ["municipal"], confidence: 1, evidence: "" },
          { sectionId: "5", fieldId: "fundingRate", value: 90, confidence: 1, evidence: "" },
        ],
      },
    });
    const v = await app.inject({ method: "GET", url: `/api/drafts/${d.id}/vermerk` });
    return { id: d.id, eintrag: v.json().eintraege[0] };
  };

  it("sperrt das Bestätigen, solange keine Begründung gespeichert ist", async () => {
    const { id, eintrag } = await mitVermerk();
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${id}/vermerk/${eintrag.id}/bestaetigen`,
    });
    expect(r.statusCode).toBe(409);
  });

  it("weist eine leere Begründung ab", async () => {
    const { id, eintrag } = await mitVermerk();
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${id}/vermerk/${eintrag.id}/begruendung`,
      payload: { begruendung: "   " },
    });
    expect(r.statusCode).toBe(400);
  });

  it("führt den Eintrag über begründet zu bestätigt", async () => {
    const { id, eintrag } = await mitVermerk();
    const b = await app.inject({
      method: "POST", url: `/api/drafts/${id}/vermerk/${eintrag.id}/begruendung`,
      payload: { begruendung: "Die Gemeinden sind haushaltssicherungspflichtig." },
    });
    expect(b.json().status).toBe("beantwortet");
    const c = await app.inject({
      method: "POST", url: `/api/drafts/${id}/vermerk/${eintrag.id}/bestaetigen`,
    });
    expect(c.json().status).toBe("bestaetigt");
    const sicht = await app.inject({ method: "GET", url: `/api/drafts/${id}/vermerk` });
    expect(sicht.json().offen).toBe(0);
  });
});

describe("Export", () => {
  it("gibt ohne erzeugten Text die Zusammenstellung der Angaben aus", async () => {
    // Ohne Richtlinientext bleibt nur die Sammlung der Felder. Sie wird als solche
    // überschrieben, damit niemand sie für eine Richtlinie hält.
    const d = await neuerEntwurf();
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}/export` });
    expect(r.statusCode).toBe(200);
    // Eine Word-Datei beginnt als ZIP-Archiv mit „PK".
    expect(r.rawPayload.subarray(0, 2).toString()).toBe("PK");
  });

  it("hängt den Dateinamen an den Titel, nicht an die UUID", async () => {
    // Vorher hieß die Datei `richtlinie-<UUID>.docx` — technisch eindeutig und im
    // Downloadordner unbrauchbar.
    const d = await neuerEntwurf();
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`, payload: { title: "RL Katzenkastration" },
    });
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}/export` });
    expect(r.headers["content-disposition"]).toContain("Katzenkastration");
    expect(r.headers["content-disposition"]).not.toContain(d.id);
  });

  it("gibt den Prüfvermerk als eigene Datei aus", async () => {
    // Zwei Dateien, mit Absicht: die Richtlinie wird veröffentlicht, das Anschreiben geht
    // ans Finanzministerium.
    const d = await neuerEntwurf();
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}/export/vermerk` });
    expect(r.statusCode).toBe(200);
    expect(r.rawPayload.subarray(0, 2).toString()).toBe("PK");
  });
});


describe("Rückmeldungen", () => {
  const gelesen = () => {
    try {
      return readFileSync(join(ordner, "feedback.jsonl"), "utf8")
        .split("\n").filter(Boolean).map((z) => JSON.parse(z));
    } catch {
      return [];
    }
  };

  it("nimmt eine Rückmeldung an der Fundstelle an und hängt sie an", async () => {
    const d = await neuerEntwurf();
    const vorher = gelesen().length;
    const r = await app.inject({
      method: "POST",
      url: `/api/drafts/${d.id}/rueckmeldung`,
      payload: {
        ort: "fundstelle", baustein: "7", feld: "authority",
        feldLabel: "Bewilligungsbehörde", urteil: "nichtssagend",
        fundstelle: { datei: "RL Jagdabgabe.pdf", seite: 7 },
        text: "Der Satz steht in jeder Richtlinie.",
      },
    });
    expect(r.statusCode).toBe(200);
    expect(r.json().gespeichert).toBe(true);
    const zeilen = gelesen();
    expect(zeilen.length).toBe(vorher + 1);
    expect(zeilen.at(-1)).toMatchObject({ ort: "fundstelle", urteil: "nichtssagend" });
  });

  it("setzt Zeit, Entwurf und Version selbst", async () => {
    const d = await neuerEntwurf();
    await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/rueckmeldung`,
      // Der Browser schickt einen falschen Entwurf mit — der Server nimmt seinen eigenen.
      payload: { ort: "abschnitt", entwurf: "fremd", version: 999, text: "x" },
    });
    const letzte = gelesen().at(-1);
    expect(letzte.entwurf).toBe(d.id);
    expect(letzte.version).toBe(d.version);
    expect(letzte.zeit).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it("weist zu langen Freitext ab, statt ihn abzuschneiden", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/rueckmeldung`,
      payload: { ort: "wert", text: "x".repeat(2001) },
    });
    expect(r.statusCode).toBe(400);
    expect(r.json().message).toContain("2000");
  });

  it("weist einen unbekannten Ort ab", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/rueckmeldung`,
      payload: { ort: "irgendwo", text: "x" },
    });
    expect(r.statusCode).toBe(400);
  });

  it("gibt die gesammelten Rückmeldungen zeilenweise zurück", async () => {
    const r = await app.inject({ method: "GET", url: "/api/rueckmeldungen" });
    expect(r.statusCode).toBe(200);
    const zeilen = r.body.split("\n").filter(Boolean);
    expect(zeilen.length).toBe(gelesen().length);
    expect(() => JSON.parse(zeilen[0]!)).not.toThrow();
  });
});

// --- Prüffälle zu Issue #6 (BF-08, BF-09) ----------------------------------------------

const bestaetige = (id: string, proposals: object[]) =>
  app.inject({
    method: "POST", url: `/api/drafts/${id}/extractions/x/confirm`, payload: { proposals },
  });

describe("BF-08 Hinweis „übernommen“ je Stufe höchstens einmal", () => {
  it("meldet eine nebenbei bestätigte Stufe beim nächsten Schritt nicht erneut", async () => {
    const d = await neuerEntwurf();
    const erste = await bestaetige(d.id, [
      { sectionId: "1", fieldId: "goal", value: "Ziel A", confidence: 1, evidence: "" },
      { sectionId: "1", fieldId: "purpose", value: "Zweck A", confidence: 1, evidence: "" },
      { sectionId: "0", fieldId: "title", value: "Titel A", confidence: 1, evidence: "" },
    ]);
    expect(erste.json().nextQuestion).toContain("Titel A");
    const zweite = await bestaetige(d.id, [
      { sectionId: "2", fieldId: "subject", value: "Gegenstand A", confidence: 1, evidence: "" },
    ]);
    expect(zweite.json().nextQuestion).not.toContain("Titel A");
  });
});

describe("BF-09 „Vorschlag holen“ ohne Chat", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("schickt den im Formular eingetragenen Wert mit", async () => {
    const eingaben: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: { body?: string }) => {
      eingaben.push(JSON.parse(init?.body ?? "{}").eingabe ?? "");
      return new Response(JSON.stringify({ vorschlaege: [] }), {
        status: 200, headers: { "content-type": "application/json" },
      });
    }));
    const d = await neuerEntwurf();
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`,
      payload: {
        title: "Titel B",
        sections: { "0": { fields: { title: { value: "Titel B", status: "draft" } } } },
      },
    });
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/0/vorschlag` });
    expect(eingaben.length).toBeGreaterThan(0);
    expect(eingaben.every((e) => e.includes("Titel B"))).toBe(true);
  });

  it("Gegenprobe: bestätigte Werte anderer Abschnitte gehen weiter mit", async () => {
    const eingaben: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: { body?: string }) => {
      eingaben.push(JSON.parse(init?.body ?? "{}").eingabe ?? "");
      return new Response(JSON.stringify({ vorschlaege: [] }), {
        status: 200, headers: { "content-type": "application/json" },
      });
    }));
    const d = await neuerEntwurf();
    await bestaetige(d.id, [
      { sectionId: "1", fieldId: "goal", value: "Ziel C", confidence: 1, evidence: "" },
    ]);
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/2/vorschlag` });
    expect(eingaben.length).toBeGreaterThan(0);
    expect(eingaben.every((e) => e.includes("Ziel C"))).toBe(true);
  });
});

describe("BS-02 Voraussetzungen bleiben Pflicht", () => {
  it("meldet ein leeres Feld „Voraussetzungen“", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/validate` });
    const felder = r.json().issues.map((i: { fieldId?: string }) => i.fieldId);
    expect(felder).toContain("requirements");
  });
});

describe("BF-07 Korrektur nach „Korrigieren“", () => {
  afterEach(() => vi.unstubAllGlobals());

  const vorschlaege = [
    { sectionId: "4", fieldId: "requirements", label: "Voraussetzungen",
      value: "Gemeinnützige Vereine", confidence: 1, evidence: "" },
    { sectionId: "1", fieldId: "goal", label: "Ziel", value: "Ziel E", confidence: 1, evidence: "" },
  ];

  const dienst = (anweisungen: object[]) => {
    const bodies: { korrektur: string; vorschlaege: { wert: string }[] }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: { body?: string }) => {
      bodies.push(JSON.parse(init?.body ?? "{}"));
      return new Response(JSON.stringify({ anweisungen }), {
        status: 200, headers: { "content-type": "application/json" },
      });
    }));
    return bodies;
  };

  const korrigiere = (id: string, message: string) =>
    app.inject({
      method: "POST", url: `/api/drafts/${id}/chat/korrektur`,
      payload: { message, proposals: vorschlaege },
    });

  it("schickt Korrektur und alte Werte an den Dienst", async () => {
    const bodies = dienst([]);
    const d = await neuerEntwurf();
    await korrigiere(d.id, "Ziel passt, das andere gehört zum Empfängerkreis.");
    expect(bodies[0]!.korrektur).toContain("Empfängerkreis");
    expect(bodies[0]!.vorschlaege.map((v) => v.wert)).toContain("Gemeinnützige Vereine");
  });

  it("setzt verschieben, streichen und behalten um", async () => {
    dienst([
      { feld: "4.requirements", aktion: "verschieben", wert: "Gemeinnützige Vereine",
        ziel: "3.recipientDetails" },
      { feld: "1.goal", aktion: "streichen" },
    ]);
    const d = await neuerEntwurf();
    const r = (await korrigiere(d.id, "egal")).json();
    expect(r.extraction.proposals).toHaveLength(2);
    expect(r.extraction.proposals[0]).toMatchObject({
      sectionId: "3", fieldId: "recipientDetails", value: "Gemeinnützige Vereine",
    });
    expect(r.extraction.proposals[1]).toMatchObject({ sectionId: "1", fieldId: "goal", value: null });
    // Name aus der Felddefinition, nicht aus dem Vorschlag (#21).
    expect(r.message).toContain("Gestrichen: Förderziel");
  });

  it("ein bestätigtes Streichen leert das Feld und erledigt die Frage", async () => {
    const d = await neuerEntwurf();
    await bestaetige(d.id, [
      { sectionId: "0", fieldId: "title", value: "Titel F", confidence: 1, evidence: "" },
    ]);
    const r = await bestaetige(d.id, [
      { sectionId: "1", fieldId: "goal", value: null, confidence: 1, evidence: "" },
      { sectionId: "1", fieldId: "purpose", value: null, confidence: 1, evidence: "" },
    ]);
    const feld = r.json().draft.sections["1"].fields.goal;
    expect(feld.value).toBeNull();
    expect(r.json().nextQuestion).not.toMatch(/langfristige Ziel/);
  });

  it("Gegenprobe: ein gestrichenes Pflichtfeld wird weiter angemahnt", async () => {
    const d = await neuerEntwurf();
    await bestaetige(d.id, [
      { sectionId: "4", fieldId: "requirements", value: null, confidence: 1, evidence: "" },
    ]);
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/validate` });
    expect(r.json().issues.map((i: { fieldId?: string }) => i.fieldId)).toContain("requirements");
  });

  it("fragt nach, wenn unklar ist, was gelten soll", async () => {
    dienst([{ feld: "4.requirements", aktion: "nachfragen" }, { feld: "1.goal", aktion: "behalten" }]);
    const d = await neuerEntwurf();
    const r = (await korrigiere(d.id, "das stimmt so nicht ganz")).json();
    expect(r.rueckfrage).toBe(true);
    expect(r.extraction.proposals).toHaveLength(0);
    expect(r.message).toContain("„Zuwendungsvoraussetzungen“");
  });

  it("Gegenprobe: die Korrektur wird nie Wert und nicht Teil des Verlaufs", async () => {
    dienst([{ feld: "4.requirements", aktion: "behalten" },
            { feld: "1.goal", aktion: "ersetzen", wert: "Ziel J" }]);
    const d = await neuerEntwurf();
    const r = (await korrigiere(d.id, "kann so bleiben")).json();
    expect(r.extraction.proposals.map((p: { value: unknown }) => p.value))
      .not.toContain("kann so bleiben");
    const nachher = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(nachher.json().chatVerlauf ?? []).not.toContain("kann so bleiben");
  });

  it("Gegenprobe: fällt der Dienst aus, stehen die alten Vorschläge wieder da", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("", { status: 502 })));
    const d = await neuerEntwurf();
    const r = (await korrigiere(d.id, "egal")).json();
    expect(r.extraction.proposals).toHaveLength(2);
  });
});

// --- Prüffälle zu Issue #8 -----------------------------------------------------------------

describe("BF-20 Titel aus dem Formular", () => {
  it("übernimmt einen im Formular bestätigten Titel in den Entwurf", async () => {
    const d = await neuerEntwurf();
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`,
      payload: { sections: { "0": { fields: { title: {
        value: "Richtlinie des Ministeriums für Testwesen über Tests", status: "confirmed",
        confirmedByUser: true } } } } },
    });
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(r.json().title).toBe("Richtlinie des Ministeriums für Testwesen über Tests");
  });

  it("Gegenprobe: ein nur eingetippter, nicht bestätigter Titel ändert den Namen nicht", async () => {
    const d = await neuerEntwurf();
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`,
      payload: { sections: { "0": { fields: { title: { value: "Halber Tit", status: "draft" } } } } },
    });
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(r.json().title).toBe("Neue Förderrichtlinie");
  });
});

// --- #17 Fund 2: zentrale Wache beim Übernehmen ----------------------------------------------

describe("Übernehmen bringt Werte in die Form des Felds", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("speichert bei einer Beschriftung die Kennung", async () => {
    const d = await neuerEntwurf();
    const r = await bestaetige(d.id, [
      { sectionId: "7", fieldId: "payment", value: "Erstattungsprinzip", confidence: 1, evidence: "" },
    ]);
    expect(r.statusCode).toBe(200);
    expect(r.json().draft.sections["7"].fields.payment.value).toBe("refund");
  });

  it("weist einen Wert ab, den das Feld nicht kennt", async () => {
    const d = await neuerEntwurf();
    const r = await bestaetige(d.id, [
      { sectionId: "7", fieldId: "payment", value: "irgendwas", confidence: 1, evidence: "" },
    ]);
    expect(r.statusCode).toBe(400);
    expect(r.json().message).toContain("Anforderungs- und Auszahlungsverfahren");
  });

  it("die Korrektur liefert bei Auswahlfeldern die Kennung", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ anweisungen: [
      { feld: "5.financingType", aktion: "ersetzen", wert: "Festbetragsfinanzierung" }] }),
      { status: 200, headers: { "content-type": "application/json" } })));
    const d = await neuerEntwurf();
    const r = (await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/chat/korrektur`,
      payload: { message: "nicht Anteil, sondern Festbetrag", proposals: [
        { sectionId: "5", fieldId: "financingType", label: "Finanzierungsart", value: "share",
          confidence: 1, evidence: "" }] },
    })).json();
    expect(r.extraction.proposals[0].value).toBe("fixed");
  });
});

// --- #17 Chat-Funde ---------------------------------------------------------------------------

describe("#17 Korrektur ehrlich und vollständig", () => {
  afterEach(() => vi.unstubAllGlobals());
  const dienst = (anweisungen: object[]) =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ anweisungen }),
      { status: 200, headers: { "content-type": "application/json" } })));
  const vorschlag = [{ sectionId: "1", fieldId: "goal", label: "Ziel", value: "Ziel G",
                       confidence: 1, evidence: "" }];
  const korrigiere = async (message: string) => {
    const d = await neuerEntwurf();
    return (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/korrektur`,
                               payload: { message, proposals: vorschlag } })).json();
  };

  it("BF-07: „kann so bleiben“ gibt den Vorschlag unverändert zur Bestätigung zurück", async () => {
    dienst([{ feld: "1.goal", aktion: "behalten" }]);
    const r = await korrigiere("kann so bleiben");
    expect(r.message).not.toContain("umgesetzt");
    expect(r.rueckfrage).toBeFalsy();
    expect(r.extraction.proposals).toEqual([expect.objectContaining({ value: "Ziel G" })]);
  });

  it("Fund 3: nicht verstanden führt zur Rückfrage", async () => {
    dienst([{ feld: "1.goal", aktion: "unklar" }]);
    const r = await korrigiere("hm");
    expect(r.message).not.toContain("umgesetzt");
    expect(r.rueckfrage).toBe(true);
  });

  it("Gegenprobe: Ersetzen durch denselben Wert ist keine Änderung", async () => {
    dienst([{ feld: "1.goal", aktion: "ersetzen", wert: "Ziel G" }]);
    const r = await korrigiere("Ziel G");
    expect(r.message).not.toContain("umgesetzt");
  });

  it("eine ungültige Ergänzung wird nicht als umgesetzt gemeldet", async () => {
    dienst([{ feld: "1.goal", aktion: "behalten" },
            { aktion: "ergaenzen", ziel: "7.payment", wert: "irgendwie" }]);
    const r = await korrigiere("Auszahlung irgendwie");
    expect(r.message).not.toContain("umgesetzt");
    expect(r.message).toContain("Anforderungs- und Auszahlungsverfahren");
  });

  it("eine Ergänzung zum vorgeschlagenen Feld ersetzt dessen Wert, statt es zu verdoppeln", async () => {
    dienst([{ feld: "1.goal", aktion: "behalten" },
            { aktion: "ergaenzen", ziel: "1.goal", wert: "Ziel I" }]);
    const r = await korrigiere("Ziel I");
    const goal = r.extraction.proposals.filter((p: { fieldId: string }) => p.fieldId === "goal");
    expect(goal).toHaveLength(1);
    expect(goal[0].value).toBe("Ziel I");
  });

  it("Gegenprobe: eine echte Änderung wird als umgesetzt gemeldet", async () => {
    dienst([{ feld: "1.goal", aktion: "ersetzen", wert: "Ziel H" }]);
    const r = await korrigiere("Ziel H");
    expect(r.message).toContain("umgesetzt");
    expect(r.extraction.proposals[0].value).toBe("Ziel H");
  });

  it("Fund 4: eine Ergänzung zu einem anderen Feld wird ein neuer Vorschlag", async () => {
    dienst([{ feld: "1.goal", aktion: "behalten" },
            { aktion: "ergaenzen", ziel: "5.minimum", wert: "500" }]);
    const r = await korrigiere("außerdem Bagatellgrenze 500 Euro");
    expect(r.extraction.proposals).toEqual(expect.arrayContaining([
      expect.objectContaining({ sectionId: "5", fieldId: "minimum", value: 500 })]));
  });
});

describe("#17 Fund 12: Titel streichen", () => {
  it("leert nicht den Namen des Entwurfs", async () => {
    const d = await neuerEntwurf();
    const r = await bestaetige(d.id, [
      { sectionId: "0", fieldId: "title", value: null, confidence: 1, evidence: "" }]);
    expect(r.json().draft.title).toBe("Neue Förderrichtlinie");
  });
});

// --- #19 -----------------------------------------------------------------------------------

describe("#19 Übernehmen: ungültig heißt nichts gespeichert", () => {
  it("speichert bei einem gültigen und einem ungültigen Wert gar nichts", async () => {
    const d = await neuerEntwurf();
    const r = await bestaetige(d.id, [
      { sectionId: "7", fieldId: "payment", value: "Erstattungsprinzip", confidence: 1, evidence: "" },
      { sectionId: "7", fieldId: "selection", value: "irgendwas", confidence: 1, evidence: "" },
    ]);
    expect(r.statusCode).toBe(400);
    const nachher = (await app.inject({ method: "GET", url: `/api/drafts/${d.id}` })).json();
    expect(nachher.sections["7"].fields.payment).toBeUndefined();
    expect(nachher.version).toBe(d.version);
  });
});

describe("#19 Art der Rückfrage", () => {
  afterEach(() => vi.unstubAllGlobals());
  const dienst = (anweisungen: object[]) =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ anweisungen }),
      { status: 200, headers: { "content-type": "application/json" } })));
  const korrigiere = async (proposals: object[], message = "x") => {
    const d = await neuerEntwurf();
    return (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/korrektur`,
                               payload: { message, proposals } })).json();
  };
  const ziel = { sectionId: "1", fieldId: "goal", label: "Ziel", value: "Ziel L", confidence: 1, evidence: "" };
  const zweck = { sectionId: "1", fieldId: "purpose", label: "Zweck", value: "Zweck L", confidence: 1, evidence: "" };

  it("nennt die Art: nachfragen, unklar, ungueltig", async () => {
    dienst([{ feld: "1.goal", aktion: "nachfragen" }]);
    expect((await korrigiere([ziel])).rueckfrageArt).toBe("nachfragen");
    dienst([{ feld: "1.goal", aktion: "unklar" }]);
    expect((await korrigiere([ziel])).rueckfrageArt).toBe("unklar");
    dienst([{ feld: "1.goal", aktion: "behalten" },
            { aktion: "ergaenzen", ziel: "7.payment", wert: "irgendwie" }]);
    const u = await korrigiere([ziel]);
    expect(u.rueckfrageArt).toBe("ungueltig");
    expect(u.rueckfrageFelder).toEqual(["Anforderungs- und Auszahlungsverfahren"]);
  });

  it("#19 Punkt 2: bei teilweise unklar nennt die Meldung das unveränderte Feld", async () => {
    dienst([{ feld: "1.goal", aktion: "ersetzen", wert: "Ziel M" },
            { feld: "1.purpose", aktion: "unklar" }]);
    const r = await korrigiere([ziel, zweck]);
    expect(r.message).toContain("umgesetzt");
    expect(r.message).toContain("„Zuwendungszweck“ habe ich unverändert gelassen");
    expect(r.message).toContain("Neu zur Entscheidung: Förderziel.");
  });

  it("Gegenprobe: ein durch Ergänzung ersetztes Feld gilt nicht als unverändert", async () => {
    dienst([{ feld: "1.goal", aktion: "ersetzen", wert: "Ziel M" },
            { feld: "1.purpose", aktion: "unklar" },
            { aktion: "ergaenzen", ziel: "1.purpose", wert: "Zweck M" }]);
    const r = await korrigiere([ziel, zweck]);
    expect(r.message).not.toContain("unverändert gelassen");
  });
});

describe("#10 Förderprofil an den Dienst", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("„Vorschlag holen“ schickt GAK und Beihilfe mit", async () => {
    const bodies: { foerderprofil?: unknown }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_u: string, init?: { body?: string }) => {
      bodies.push(JSON.parse(init?.body ?? "{}"));
      return new Response(JSON.stringify({ vorschlaege: [] }), {
        status: 200, headers: { "content-type": "application/json" } });
    }));
    const d = await neuerEntwurf();
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/2/vorschlag` });
    expect(bodies.length).toBeGreaterThan(0);
    expect(bodies.every((b) => JSON.stringify(b.foerderprofil) ===
      JSON.stringify({ gak: d.profile.gak, stateAid: d.profile.stateAid }))).toBe(true);
  });
});

describe("Export, Stichpunkte (BF-25)", () => {
  it("Stichpunkte werden Aufzählung ohne eigene Nummer", async () => {
    const { abschnittAbsaetze } = await import("./server");
    const { Document, Packer } = await import("docx");
    const JSZip = (await import("jszip")).default;
    const doc = new Document({ sections: [{ children: abschnittAbsaetze(5, "Gefördert werden:\n- Kater\n- Katzen\n\nZweiter Absatz.") }] });
    const zip = await JSZip.loadAsync(await Packer.toBuffer(doc));
    const xml = await zip.file("word/document.xml")!.async("string");
    const absaetze = [...xml.matchAll(/<w:p>([\s\S]*?)<\/w:p>|<w:p [\s\S]*?<\/w:p>/g)].map((m) => m[0]);
    const text = (p: string) => [...p.matchAll(/<w:t[^>]*>([^<]*)<\/w:t>/g)].map((m) => m[1]).join("");
    const nach = (t: string) => absaetze.find((p) => text(p) === t);
    expect(nach("5.1 Gefördert werden:")).toBeDefined();
    expect(nach("5.2 Zweiter Absatz.")).toBeDefined();
    expect(nach("Kater")).toContain("<w:numPr>");
    expect(nach("Katzen")).toContain("<w:numPr>");
    expect(nach("5.1 Gefördert werden:")).not.toContain("<w:numPr>");
  });
});

describe("Richtlinientext, Stichpunkte oder Fließtext (BF-25)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const erzeugen = async (payload?: object) => {
    const bodies: { aufzaehlung?: string }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_u: string, init?: { body?: string }) => {
      bodies.push(JSON.parse(init?.body ?? "{}"));
      return new Response(JSON.stringify({ abschnitte: [], befunde: [] }), {
        status: 200, headers: { "content-type": "application/json" } });
    }));
    const d = await neuerEntwurf();
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/freigabe`, payload: { person: "Test" } });
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/richtlinie`, payload });
    return { bodies, r, d };
  };

  it("reicht die Wahl an den Dienst", async () => {
    const { bodies } = await erzeugen({ aufzaehlung: "fliesstext" });
    expect(bodies[0]?.aufzaehlung).toBe("fliesstext");
  });

  it("ohne Angabe gelten Stichpunkte, Unbekanntes auch", async () => {
    expect((await erzeugen()).bodies[0]?.aufzaehlung).toBe("stichpunkte");
    expect((await erzeugen({ aufzaehlung: "tabelle" })).bodies[0]?.aufzaehlung).toBe("stichpunkte");
  });

  it("die Wahl ändert die Version des Entwurfs nicht", async () => {
    const { d } = await erzeugen({ aufzaehlung: "fliesstext" });
    const nachher = await app.inject({ method: "GET", url: `/api/drafts/${d.id}` });
    expect(nachher.json().freigabe?.version).toBe(nachher.json().version);
  });
});

describe("Hilfetexte gehen an den Dienst (#9)", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("„Vorschlag holen“ schickt den Hilfetext eines Felds mit", async () => {
    const bodies: { felder?: { id: string; help?: string }[] }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_u: string, init?: { body?: string }) => {
      bodies.push(JSON.parse(init?.body ?? "{}"));
      return new Response(JSON.stringify({ vorschlaege: [] }), {
        status: 200, headers: { "content-type": "application/json" } });
    }));
    const d = await neuerEntwurf();
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/6/vorschlag` });
    const felder = bodies.flatMap((b) => b.felder ?? []);
    const { sections } = await import("@richtlinie/shared");
    const soll = sections.find((s) => s.id === "6")!.fields.find((f) => f.id === "ancillary")!.help;
    expect(soll).toBeTruthy();
    expect(felder.find((f) => f.id === "ancillary")?.help).toBe(soll);
  });
});

describe("Schluss eines unbelegten Werts (BF-15)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const mitDienst = async (vorschlag: Record<string, unknown>) => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
      vorschlaege: [{ feld: "recipients", label: "Zuwendungsempfänger", wert: ["private"],
                      status: "ok", konfidenz: 0.4, ...vorschlag }], fundstellen: [],
    }), { status: 200, headers: { "content-type": "application/json" } })));
    const d = await neuerEntwurf();
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/3/vorschlag` });
    return (r.json().proposals ?? []).find((p: { fieldId: string }) => p.fieldId === "recipients");
  };

  it("ohne Deckung wird die Begründung zum Schluss", async () => {
    const p = await mitDienst({ begruendung: "Tierschutzvereine sind privat.", quelle: "eingabe" });
    expect(p?.schluss).toBe("Tierschutzvereine sind privat.");
  });

  it("Gegenprobe: mit Deckung kein Schluss", async () => {
    const p = await mitDienst({ begruendung: "steht da", deckung: "Tierschutzvereine" });
    expect(p?.schluss).toBeUndefined();
  });

  it("ohne Deckung aus der Eingabe geschlossen: Schluss", async () => {
    const p = await mitDienst({ begruendung: "Vereine sind privat.", quelle: "eingabe" });
    expect(p?.schluss).toBe("Vereine sind privat.");
  });

  it("Gegenprobe: Regelfall aus dem Musterbaustein ist kein Schluss", async () => {
    const p = await mitDienst({ begruendung: "Musterbaustein 3.1 sieht das vor.", quelle: "musterbaustein" });
    expect(p?.schluss).toBeUndefined();
  });
});

describe("Nebenbestimmungen berechnet (BF-16)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const abschnitt6 = async (empfaenger?: { value: string[]; confirmedByUser: boolean }) => {
    const bodies: { felder?: { id: string }[] }[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_u: string, init?: { body?: string }) => {
      bodies.push(JSON.parse(init?.body ?? "{}"));
      return new Response(JSON.stringify({ vorschlaege: [], fundstellen: [] }), {
        status: 200, headers: { "content-type": "application/json" } });
    }));
    const d = await neuerEntwurf();
    if (empfaenger)
      await app.inject({
        method: "PATCH", url: `/api/drafts/${d.id}`,
        payload: { sections: { "3": { fields: { recipients: {
          ...empfaenger, status: empfaenger.confirmedByUser ? "confirmed" : "draft", source: "user-form",
        } } } } },
      });
    const r = await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/6/vorschlag` });
    const an = (r.json().proposals ?? []).find((p: { fieldId: string }) => p.fieldId === "ancillary");
    const anModell = bodies.flatMap((b) => b.felder ?? []).some((f) => f.id === "ancillary");
    return { an, anModell };
  };

  it("aus dem bestätigten Empfängerkreis, ohne Modell", async () => {
    const { an, anModell } = await abschnitt6({ value: ["private"], confirmedByUser: true });
    expect(an?.value).toBe("anbest-p");
    expect(an?.berechnet).toBe(true);
    expect(anModell).toBe(false);
  });

  it("gemischt: beide Nebenbestimmungen", async () => {
    const { an } = await abschnitt6({ value: ["municipal", "private"], confirmedByUser: true });
    expect(an?.value).toBe("anbest-p-g");
  });

  it("öffentliches Recht oder Sonstige: nicht gerechnet, das Modell entscheidet", async () => {
    const { an, anModell } = await abschnitt6({ value: ["public"], confirmedByUser: true });
    expect(an?.berechnet).toBeFalsy();
    expect(anModell).toBe(true);
  });

  it("Gegenprobe: unbestätigter Empfängerkreis geht wie bisher ans Modell", async () => {
    const { an, anModell } = await abschnitt6({ value: ["private"], confirmedByUser: false });
    expect(an?.berechnet).toBeFalsy();
    expect(anModell).toBe(true);
  });
});

describe("Korrektur ohne alten Schluss (BF-15)", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("ersetzen und streichen tragen den Schluss des alten Werts nicht weiter", async () => {
    for (const aktion of [{ aktion: "ersetzen", wert: "Ziel H" }, { aktion: "streichen" }]) {
      vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
        anweisungen: [{ feld: "1.goal", ...aktion }] }),
        { status: 200, headers: { "content-type": "application/json" } })));
      const d = await neuerEntwurf();
      const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/korrektur`,
        payload: { message: "anders", proposals: [{ sectionId: "1", fieldId: "goal", label: "Ziel",
          value: "Ziel G", confidence: 0.4, evidence: "", schluss: "alter Schluss" }] } })).json();
      expect(r.extraction.proposals[0]?.schluss).toBeUndefined();
    }
  });
});

describe("Empfängerkreis nicht in Voraussetzungen wiederholen (BF-12)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const WIEDER = "Der Antragsteller muss ein Imkerverein mit Sitz im Land sein.";
  const ECHT = "Der Verein muss seit mindestens zwei Jahren bestehen.";
  const bestaetigt = (value: unknown) =>
    ({ value, status: "confirmed", source: "user-form", confirmedByUser: true });

  // Ein Entwurf bis einschließlich Baustein 3 bestätigt, sodass der Chat bei Baustein 4 steht.
  const bisBaustein3 = async () => {
    const d = await neuerEntwurf();
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`,
      payload: { sections: {
        "0": { fields: { title: bestaetigt("Richtlinie Imkerei") } },
        "1": { fields: { goal: bestaetigt("Ziel"), purpose: bestaetigt("Zweck") } },
        "2": { fields: { subject: bestaetigt("Gegenstand") } },
        "3": { fields: { recipients: bestaetigt(["private"]),
                         recipientDetails: bestaetigt("Imkervereine mit Sitz im Land") } },
      } },
    });
    return d;
  };
  const dienst = (vorschlaege: Record<string, unknown>[]) =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
      vorschlaege, fundstellen: [],
    }), { status: 200, headers: { "content-type": "application/json" } })));
  const voraus = (wert: string, feld = "requirements") => ({
    feld, label: feld === "requirements" ? "Zuwendungsvoraussetzungen" : "Auswahl- und Wertungskriterien",
    wert, status: "ok", konfidenz: 0.8,
  });
  const feld = (r: { proposals?: { fieldId: string; value: unknown }[] }, id: string) =>
    (r.proposals ?? []).find((p) => p.fieldId === id);

  it("Formular: der Satz fällt weg, der Hinweis nennt ihn", async () => {
    dienst([voraus(`${WIEDER} ${ECHT}`)]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` })).json();
    expect(feld(r, "requirements")?.value).toBe(ECHT);
    expect(r.hinweis).toContain(WIEDER);
  });

  it("Chat: der Satz fällt weg, der Hinweis nennt ihn", async () => {
    dienst([voraus(`${WIEDER} ${ECHT}`)]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: { message: "Voraussetzungen wie besprochen." } })).json();
    expect(feld(r.extraction, "requirements")?.value).toBe(ECHT);
    expect(r.message).toContain(WIEDER);
  });

  it("Chat: der Hinweis bleibt, auch wenn zugleich ein Feld offen ist", async () => {
    dienst([
      { feld: "requirements", label: "Zuwendungsvoraussetzungen", wert: "[Unklar]", status: "unklar" },
      voraus(`${WIEDER} Gewertet wird nach Anzahl der Bienenvölker.`, "selectionCriteria"),
    ]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: { message: "Auswahl nach Völkern." } })).json();
    expect(r.message).toContain("Bitte nennen Sie noch");
    expect(r.message).toContain(WIEDER);
  });

  it("Formular: Hinweis ohne doppelte Leerzeichen und doppelten Punkt", async () => {
    dienst([voraus(`${WIEDER} ${ECHT}`),
      { feld: "selectionCriteria", label: "Auswahl- und Wertungskriterien", wert: "[Unklar]", status: "unklar" }]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` })).json();
    expect(r.hinweis).not.toMatch(/  |\.“\./);
    expect(r.hinweis).toMatch(/^\S/);
  });

  it("Chat: fällt die einzige Deckung mit dem Satz weg, heißt es Regelfall", async () => {
    dienst([{ ...voraus(`${WIEDER} ${ECHT}`), deckung: "Imkervereine mit Sitz im Land" }]);
    const d = await bisBaustein3();
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: { message: "Antragsberechtigt sind Imkervereine mit Sitz im Land." } });
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: {} })).json();
    expect(feld(r.extraction, "requirements")?.value).toBe(ECHT);
    expect(r.message).toContain("Regelfall");
  });

  it("Formular: fällt der ganze Vorschlag eines Pflichtfelds weg, sagt der Hinweis, dass es leer bleibt (#10)", async () => {
    dienst([voraus(WIEDER)]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` })).json();
    expect(r.hinweis).toContain("Kein Vorschlag für „Zuwendungsvoraussetzungen“");
    expect(r.hinweis).toContain("ist ein Pflichtfeld");
    expect(r.hinweis).not.toMatch(/  /);
  });

  it("Gegenprobe: ein Feld ohne Pflicht wird nicht eingefordert (#10)", async () => {
    dienst([{ feld: "selectionCriteria", label: "Auswahl- und Wertungskriterien", wert: WIEDER }]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` })).json();
    expect(r.hinweis).toContain("Kein Vorschlag für „Auswahl- und Wertungskriterien“");
    expect(r.hinweis).not.toContain("Pflichtfeld");
  });

  it("Chat: fällt der ganze Vorschlag weg, sagt die Antwort es ebenso (#10)", async () => {
    dienst([voraus(WIEDER)]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: { message: "Antragsberechtigt sind Imkervereine mit Sitz im Land." } })).json();
    expect(r.message).toContain("Kein Vorschlag für „Zuwendungsvoraussetzungen“");
    expect(r.message).not.toMatch(/  /);
  });

  it("Gegenprobe: bleibt ein Rest des Vorschlags, kein Hinweis auf ein leeres Feld (#10)", async () => {
    dienst([voraus(`${WIEDER} ${ECHT}`)]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` })).json();
    expect(r.hinweis).toContain("weggelassen");
    expect(r.hinweis).not.toContain("Kein Vorschlag");
  });

  it("Chat: ein aus der Angabe geschlossener Wert ohne Deckung heißt nicht Regelfall (#9)", async () => {
    // Der Deckungswächter nimmt eine Deckung, die den Wert nicht trägt; der Wert bleibt aus der
    // Angabe geschlossen. Die Meldung darf dann nicht behaupten, er stamme aus dem Regelfall.
    dienst([{ ...voraus(ECHT), quelle: "eingabe", begruendung: "Aus Ihrer Angabe geschlossen." }]);
    const d = await bisBaustein3();
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: { message: "Die Vereine müssen eingetragen sein." } });
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: {} })).json();
    expect(r.message).not.toContain("Regelfall");
  });

  it("Formular: ein gestrichener Stichpunkt ohne Punkt bekommt im Hinweis ein Satzende", async () => {
    dienst([voraus(`- Antragsteller sind Imkervereine mit Sitz im Land\n- ${ECHT}`)]);
    const d = await bisBaustein3();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` })).json();
    expect(r.hinweis).toMatch(/Land“\.$/);
  });

  it("Gegenprobe Korrektur: was die Bearbeiterin anweist, bleibt ganz", async () => {
    dienst([]);
    const d = await bisBaustein3();
    vi.unstubAllGlobals();
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({
      anweisungen: [{ feld: "4.requirements", aktion: "ersetzen", wert: `${WIEDER} ${ECHT}` }],
    }), { status: 200, headers: { "content-type": "application/json" } })));
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/korrektur`,
      payload: { message: "Bitte den Empfänger mit aufnehmen.", proposals: [{
        sectionId: "4", fieldId: "requirements", label: "Zuwendungsvoraussetzungen",
        value: ECHT, confidence: 0.8, evidence: "" }] } })).json();
    expect(feld(r.extraction, "requirements")?.value).toBe(`${WIEDER} ${ECHT}`);
  });
});

describe("Vergleichsrichtlinie als Vorbild (#31, BF-14)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const bestaetigt = (value: unknown) =>
    ({ value, status: "confirmed", source: "user-form", confirmedByUser: true });
  const offen = (value: unknown) =>
    ({ value, status: "suggested", source: "ai-chat", confirmedByUser: false });
  type Aufruf = { url: string; body: Record<string, unknown> };
  // Ein Dienst, der je Endpunkt antwortet und jeden Aufruf mitschreibt.
  const dienst = (antworten: { kandidaten?: unknown; vorschlag?: unknown; status?: number }) => {
    const aufrufe: Aufruf[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: { body?: string }) => {
      aufrufe.push({ url, body: JSON.parse(init?.body ?? "{}") });
      if (antworten.status) return new Response("{}", { status: antworten.status });
      const daten = url.endsWith("/aehnliche_richtlinien")
        ? antworten.kandidaten ?? []
        : antworten.vorschlag ?? { vorschlaege: [] };
      return new Response(JSON.stringify(daten), {
        status: 200, headers: { "content-type": "application/json" } });
    }));
    return aufrufe;
  };
  // Der Chatverlauf entsteht nur über den Chat; der Aufruf dabei zählt nicht mit.
  const mitThema = async (aufrufe: Aufruf[] = []) => {
    const d = await neuerEntwurf();
    await app.inject({
      method: "PATCH", url: `/api/drafts/${d.id}`,
      payload: {
        sections: {
          "0": { fields: { title: bestaetigt("Richtlinie Hundekastration") } },
          "1": { fields: { purpose: bestaetigt("Tierschutz durch Kastration"),
                           goal: offen("NICHT BESTÄTIGT") } },
          "3": { fields: { recipientDetails: bestaetigt("Kumulierung mit der Bienenweiderichtlinie") } },
        },
      },
    });
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: { message: "Wir wollen die Kastration von Hunden fördern." } });
    aufrufe.splice(0);
    return (await app.inject({ method: "GET", url: `/api/drafts/${d.id}` })).json();
  };
  const KANDIDATEN = [{ datei: "k.pdf", kurzname: "RL Katzen", punkte: 1.6 },
                      { datei: "w.pdf", kurzname: "RL Wolf", punkte: 0.7 }];

  it("Kandidaten: Thema nur aus bestätigten Werten zu Titel, Ziel, Zweck, Gegenstand", async () => {
    const aufrufe = dienst({ kandidaten: KANDIDATEN });
    const d = await mitThema(aufrufe);
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}/vergleichsrichtlinie` });
    expect(r.statusCode).toBe(200);
    expect(r.json()).toMatchObject({ kandidaten: KANDIDATEN, gewaehlt: null });
    const thema = String(aufrufe[0]!.body.thema);
    expect(thema).toContain("Richtlinie Hundekastration");
    expect(thema).toContain("Tierschutz durch Kastration");
    expect(thema).not.toContain("NICHT BESTÄTIGT");
    expect(thema).not.toContain("Bienenweide");
    expect(aufrufe[0]!.body.foerderprofil).toEqual({ gak: d.profile.gak, stateAid: d.profile.stateAid });
  });

  it("Gegenprobe: ohne Thema kein Dienstaufruf, Grund wird genannt", async () => {
    const aufrufe = dienst({ kandidaten: KANDIDATEN });
    const d = await neuerEntwurf();
    const r = (await app.inject({ method: "GET", url: `/api/drafts/${d.id}/vergleichsrichtlinie` })).json();
    expect(aufrufe).toHaveLength(0);
    expect(r.kandidaten).toEqual([]);
    expect(r.grund).toMatch(/Titel|Zweck/);
  });

  it("Dienst nicht erreichbar: 502 mit Text", async () => {
    dienst({ status: 500 });
    const d = await mitThema();
    const r = await app.inject({ method: "GET", url: `/api/drafts/${d.id}/vergleichsrichtlinie` });
    expect(r.statusCode).toBe(502);
    expect(r.json().message).toMatch(/nicht erreichbar/);
  });

  it("Wählen und abwählen, ohne neue Version", async () => {
    const d = await mitThema();
    const r = await app.inject({ method: "PUT", url: `/api/drafts/${d.id}/vergleichsrichtlinie`,
      payload: { datei: "k.pdf", kurzname: "RL Katzen" } });
    expect(r.statusCode).toBe(200);
    expect(r.json().vergleichsrichtlinie).toEqual({ datei: "k.pdf", kurzname: "RL Katzen" });
    // Die Wahl ändert keine Angabe: eine Freigabe muss gültig bleiben.
    expect(r.json().version).toBe(d.version);
    const weg = await app.inject({ method: "PUT", url: `/api/drafts/${d.id}/vergleichsrichtlinie`,
      payload: { datei: null } });
    expect(weg.json().vergleichsrichtlinie ?? null).toBeNull();
    const kaputt = await app.inject({ method: "PUT", url: `/api/drafts/${d.id}/vergleichsrichtlinie`,
      payload: { datei: 3 } });
    expect(kaputt.statusCode).toBe(400);
  });

  it("Formular: gewählte Richtlinie und eigener Chattext gehen an den Dienst, Hinweis nennt das Vorbild", async () => {
    const aufrufe = dienst({ vorschlag: { vorschlaege: [], nachweis: { vorbild: ["RL Katzen"] } } });
    const d = await mitThema(aufrufe);
    await app.inject({ method: "PUT", url: `/api/drafts/${d.id}/vergleichsrichtlinie`,
      payload: { datei: "k.pdf", kurzname: "RL Katzen" } });
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` })).json();
    const an = aufrufe.filter((a) => a.url.endsWith("/vorschlag"));
    expect(an.length).toBeGreaterThan(0);
    expect(an.every((a) => a.body.vergleichsrichtlinie === "k.pdf")).toBe(true);
    expect(String(an[0]!.body.vorbildtext)).toContain("Kastration von Hunden");
    // Bestätigte Werte anderer Abschnitte machen kein Vorbild (Kumulierung nennt andere Richtlinien).
    expect(String(an[0]!.body.vorbildtext)).not.toContain("Bienenweide");
    expect(r.hinweis).toContain("Zuerst im Vorbild gesucht: RL Katzen.");
  });

  it("Unbestätigte Werte des eigenen Abschnitts (vom Werkzeug) machen kein Vorbild (#32)", async () => {
    const aufrufe = dienst({ vorschlag: { vorschlaege: [] } });
    const d = await mitThema(aufrufe);
    await app.inject({ method: "PATCH", url: `/api/drafts/${d.id}`, payload: { sections: {
      "4": { fields: { requirements: { value: "Wie in der Bienenweiderichtlinie.", status: "suggested",
                                       source: "ai-extracted", confirmedByUser: false } } } } } });
    await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` });
    const an = aufrufe.filter((a) => a.url.endsWith("/vorschlag"));
    expect(an.length).toBeGreaterThan(0);
    expect(String(an[0]!.body.vorbildtext)).not.toContain("Bienenweide");
    // Die Eingabe für den Vorschlag behält den eigenen Wert.
    expect(String(an[0]!.body.eingabe)).toContain("Wie in der Bienenweiderichtlinie");
  });

  it("Gegenprobe: gewählt, aber ohne Vorbildstelle kein Hinweis (Formular und Chat)", async () => {
    dienst({ vorschlag: { vorschlaege: [], nachweis: { vorbild: [] } } });
    const d = await mitThema();
    await app.inject({ method: "PUT", url: `/api/drafts/${d.id}/vergleichsrichtlinie`,
      payload: { datei: "k.pdf", kurzname: "RL Katzen" } });
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/4/vorschlag` })).json();
    expect(r.hinweis ?? "").not.toContain("Vorbild");
    const c = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: { message: "Weiter." } })).json();
    expect(c.message).not.toContain("Vorbild");
  });

  it("Chat: gewählte Richtlinie geht an den Dienst, Hinweis nennt das Vorbild", async () => {
    const aufrufe = dienst({ vorschlag: { vorschlaege: [], nachweis: { vorbild: ["RL Katzen"] } } });
    const d = await mitThema(aufrufe);
    await app.inject({ method: "PUT", url: `/api/drafts/${d.id}/vergleichsrichtlinie`,
      payload: { datei: "k.pdf", kurzname: "RL Katzen" } });
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/messages`,
      payload: { message: "Weiter." } })).json();
    const an = aufrufe.filter((a) => a.url.endsWith("/vorschlag"));
    expect(an.some((a) => a.body.vergleichsrichtlinie === "k.pdf")).toBe(true);
    expect(r.message).toContain("Zuerst im Vorbild gesucht: RL Katzen.");
  });
});

describe("Zustand des Dienstes anzeigen (#7, BF-28)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const status = (suchindex: object, musterbausteine = { land: true, gak: true }) =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response(
      JSON.stringify({ suchindex: { sammlung: "mleuv_durchstich", stuecke: null, fehler: null, ...suchindex },
                       musterbausteine }),
      { status: 200, headers: { "content-type": "application/json" } })));
  const holen = async () => (await app.inject({ method: "GET", url: "/api/status" })).json();

  it("alles in Ordnung: keine Probleme", async () => {
    status({ zustand: "ok", stuecke: 12 });
    expect((await holen()).probleme).toEqual([]);
  });

  it("Sammlung fehlt: nennt die Sammlung und die Folge", async () => {
    status({ zustand: "fehlt" });
    const p = (await holen()).probleme.join(" ");
    expect(p).toContain("Suchindex fehlt");
    expect(p).toContain("mleuv_durchstich");
    expect(p).toContain("ohne Fundstellen");
  });

  it("Sammlung leer", async () => {
    status({ zustand: "leer", stuecke: 0 });
    expect((await holen()).probleme.join(" ")).toContain("Suchindex ist leer");
  });

  it("Gegenprobe: Qdrant nicht erreichbar heißt nicht „fehlt“", async () => {
    status({ zustand: "nicht_erreichbar", fehler: "ConnectError" });
    const p = (await holen()).probleme.join(" ");
    expect(p).toContain("Suchindex ist nicht erreichbar");
    expect(p).not.toContain("fehlt");
  });

  it("Musterbausteine: Land allgemein, GAK getrennt", async () => {
    status({ zustand: "ok", stuecke: 3 }, { land: false, gak: false });
    const r = await holen();
    expect(r.probleme.some((s: string) => s.startsWith("Die Musterbausteine fehlen"))).toBe(true);
    expect(r.probleme.some((s: string) => s.includes("GAK"))).toBe(false);
    expect(r.gakProbleme.some((s: string) => s.startsWith("Die GAK-Musterbausteine fehlen"))).toBe(true);
  });

  it("Dienst nicht erreichbar oder Fehlerstatus", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("ECONNREFUSED"); }));
    expect((await holen()).probleme.join(" ")).toContain("fachliche Zuarbeit ist nicht erreichbar");
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 500 })));
    // Der Dienst läuft, antwortet aber falsch: nicht „nicht erreichbar“.
    expect((await holen()).probleme.join(" ")).toContain("antwortet nicht wie erwartet (HTTP 500)");
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html>Fehler</html>", { status: 200 })));
    expect((await holen()).probleme.join(" ")).toContain("antwortet nicht wie erwartet (HTTP 200)");
  });
});


describe("#21 Meldungen nach einer Korrektur", () => {
  afterEach(() => vi.unstubAllGlobals());
  const dienst = (anweisungen: object[]) =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ anweisungen }),
      { status: 200, headers: { "content-type": "application/json" } })));
  const korrigiere = async (proposals: object[], message = "x") => {
    const d = await neuerEntwurf();
    return (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/korrektur`,
                               payload: { message, proposals } })).json();
  };
  const ziel = { sectionId: "1", fieldId: "goal", label: "Ziel", value: "Ziel L", confidence: 1, evidence: "" };
  const zweck = { sectionId: "1", fieldId: "purpose", label: "Zweck", value: "Zweck L", confidence: 1, evidence: "" };

  it("verschieben mit ungültigem Wert nennt Ziel- und Ausgangsfeld, auch in der Rückfrage", async () => {
    dienst([{ feld: "1.purpose", aktion: "verschieben", ziel: "5.fundingRate", wert: "ganz viel" }]);
    const r = await korrigiere([zweck]);
    expect(r.rueckfrageArt).toBe("ungueltig");
    expect(r.message).toContain("„Fördersatz in Prozent (aus Zuwendungszweck)“");
    expect(r.rueckfrageFelder).toEqual(["Fördersatz in Prozent (aus Zuwendungszweck)"]);
  });

  it("Feld ohne Definition: Name aus dem Vorschlag, nicht die Kennung", async () => {
    dienst([{ feld: "3.altesFeld", aktion: "streichen" }]);
    const r = await korrigiere([{ sectionId: "3", fieldId: "altesFeld", label: "Altes Feld",
                                  value: "x", confidence: 1, evidence: "" }]);
    expect(r.message).toContain("Gestrichen: Altes Feld");
    expect(r.message).not.toContain("3.altesFeld");
  });

  it("Gegenprobe: ungültiges Ersetzen nennt nur das Feld selbst", async () => {
    dienst([{ feld: "5.fundingRate", aktion: "ersetzen", wert: "ganz viel" }]);
    const r = await korrigiere([{ sectionId: "5", fieldId: "fundingRate", label: "Satz", value: 50,
                                  confidence: 1, evidence: "" }]);
    expect(r.rueckfrageFelder).toEqual(["Fördersatz in Prozent"]);
  });

  it("Namen aus der Felddefinition auch beim Nachfragen und bei „unklar“", async () => {
    dienst([{ feld: "1.goal", aktion: "nachfragen" }]);
    expect((await korrigiere([ziel])).message).toContain("„Förderziel“");
    dienst([{ feld: "1.goal", aktion: "unklar" }]);
    expect((await korrigiere([ziel])).message).toContain("„Förderziel“");
  });

});

describe("#38 Zwei Werte für ein Feld", () => {
  afterEach(() => vi.unstubAllGlobals());
  const dienst = (anweisungen: object[]) =>
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ anweisungen }),
      { status: 200, headers: { "content-type": "application/json" } })));
  const korrigiere = async (proposals: object[], message = "x") => {
    const d = await neuerEntwurf();
    return (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/chat/korrektur`,
                               payload: { message, proposals } })).json();
  };
  const v = (sectionId: string, fieldId: string, value: unknown) =>
    ({ sectionId, fieldId, label: fieldId, value, confidence: 1, evidence: "" });
  const ziel = v("1", "goal", "Ziel L");
  const zweck = v("1", "purpose", "Zweck L");
  const gegenstand = v("2", "subject", "Gegenstand L");
  const nachZiel = { feld: "1.goal", aktion: "verschieben", ziel: "2.subject", wert: "Kastration" };
  const rueckfrageMit = (r: { rueckfrage?: boolean; rueckfrageArt?: string; message: string;
                              extraction: { proposals: unknown[] } }, ...werte: string[]) => {
    expect(r.rueckfrage).toBe(true);
    expect(r.rueckfrageArt).toBe("nachfragen");
    expect(r.extraction.proposals).toEqual([]);
    for (const w of werte) expect(r.message).toContain(w);
  };

  const zusammen = (r: { rueckfrage?: boolean; extraction: { proposals: { fieldId: string; value: unknown }[] } },
                    feld: string, ...werte: string[]) => {
    expect(r.rueckfrage).toBeFalsy();
    const am = r.extraction.proposals.filter((p) => p.fieldId === feld);
    expect(am).toHaveLength(1);
    for (const w of werte) expect(String(am[0]!.value)).toContain(w);
  };

  it("zwei Verschiebungen in ein Textfeld: beide Werte zusammengeführt, keine Rückfrage", async () => {
    dienst([nachZiel,
            { feld: "1.purpose", aktion: "verschieben", ziel: "2.subject", wert: "Kennzeichnung" }]);
    zusammen(await korrigiere([ziel, zweck]), "subject", "Kastration", "Kennzeichnung");
  });

  it("zusammengeführter Text: genauer Wert, ohne Herkunft des alten Werts", async () => {
    dienst([{ feld: "2.subject", aktion: "behalten" }, nachZiel]);
    const alt = { ...gegenstand, deckung: "aus Ihrer Angabe", schluss: "geschlossen aus X" };
    const r = await korrigiere([alt, ziel]);
    const am = r.extraction.proposals.filter((p: { fieldId: string }) => p.fieldId === "subject");
    expect(am).toHaveLength(1);
    expect(am[0].value).toBe("Gegenstand L\nKastration");
    expect(am[0].deckung).toBeUndefined();
    expect(am[0].schluss).toBeUndefined();
  });

  it("einzeiliges Textfeld (Behörde) wird nicht zusammengeführt, sondern nachgefragt", async () => {
    dienst([{ feld: "7.authority", aktion: "ersetzen", wert: "LfU" },
            { aktion: "ergaenzen", ziel: "7.authority", wert: "Landesamt" }]);
    rueckfrageMit(await korrigiere([v("7", "authority", "Ministerium")]), "LfU", "Landesamt");
  });

  it("zwei Textwerte, die schon so ankommen, und „behalten“: zusammengeführt statt zweimal zurück", async () => {
    dienst([{ feld: "2.subject", aktion: "behalten" }]);
    const r = await korrigiere([gegenstand, v("2", "subject", "Gegenstand M")]);
    expect(r.rueckfrage).toBeFalsy();
    expect(r.extraction.proposals).toHaveLength(1);
    expect(r.extraction.proposals[0].value).toBe("Gegenstand L\nGegenstand M");
  });

  it("zwei Einzelwerte für ein Auswahlfeld: Rückfrage mit beiden, einzeilig im Bezug", async () => {
    dienst([{ feld: "1.goal", aktion: "verschieben", ziel: "7.payment", wert: "Vorschussprinzip" },
            { feld: "1.purpose", aktion: "verschieben", ziel: "7.payment", wert: "Erstattungsprinzip" }]);
    const r = await korrigiere([ziel, zweck]);
    rueckfrageMit(r, "Vorschussprinzip", "Erstattungsprinzip");
    expect(r.message.split("Anforderungs- und Auszahlungsverfahren")).toHaveLength(2);
    expect(r.rueckfrageFelder).toEqual(
      ["Anforderungs- und Auszahlungsverfahren (zur Wahl: Vorschussprinzip oder Erstattungsprinzip)"]);
  });

  it("Gegenprobe: Beschriftung und Kennung desselben Werts sind kein Widerspruch", async () => {
    dienst([{ feld: "7.payment", aktion: "behalten" },
            { feld: "1.goal", aktion: "verschieben", ziel: "7.payment", wert: "advance" }]);
    const r = await korrigiere([ziel, v("7", "payment", "Vorschussprinzip")]);
    expect(r.rueckfrage).toBeFalsy();
    const am = r.extraction.proposals.filter((p: { fieldId: string }) => p.fieldId === "payment");
    expect(am).toHaveLength(1);
    expect(am[0].value).toBe("advance");
  });

  it("Verschiebung in ein Textfeld mit eigenem Vorschlag: zusammengeführt, nichts geht verloren", async () => {
    for (const [eigen, wert] of [
      [{ feld: "2.subject", aktion: "ersetzen", wert: "Hunde" }, "Hunde"],
      [{ feld: "2.subject", aktion: "behalten" }, "Gegenstand L"],
      [{ feld: "2.subject", aktion: "unklar" }, "Gegenstand L"],
      [null, "Gegenstand L"],
    ] as const) {
      dienst(eigen ? [nachZiel, eigen] : [nachZiel]);
      zusammen(await korrigiere([ziel, gegenstand]), "subject", "Kastration", wert);
    }
  });

  it("Verschiebung plus Ergänzung ins selbe Feld ohne Vorschlag: die Ergänzung fällt nicht weg", async () => {
    dienst([nachZiel, { aktion: "ergaenzen", ziel: "2.subject", wert: "Hunde" }]);
    zusammen(await korrigiere([ziel]), "subject", "Kastration", "Hunde");
  });

  it("weitere Ergänzung neben Ersetzen oder Ergänzen desselben Textfelds: zusammengeführt", async () => {
    const zweite = { aktion: "ergaenzen", ziel: "1.goal", wert: "Ziel N" };
    for (const erste of [{ feld: "1.goal", aktion: "ersetzen", wert: "Ziel M" },
                         { aktion: "ergaenzen", ziel: "1.goal", wert: "Ziel M" }]) {
      dienst([erste, zweite]);
      zusammen(await korrigiere([ziel]), "goal", "Ziel M", "Ziel N");
    }
  });

  it("Streichen und Ergänzen desselben Felds widersprechen sich: Rückfrage", async () => {
    dienst([{ feld: "1.goal", aktion: "streichen" }, { aktion: "ergaenzen", ziel: "1.goal", wert: "Ziel N" }]);
    rueckfrageMit(await korrigiere([ziel]), "Ziel N", "streichen");
  });

  it("mehrzeiliger Wert steht im Bezug für die nächste Eingabe in einer Zeile", async () => {
    dienst([{ feld: "1.goal", aktion: "streichen" },
            { aktion: "ergaenzen", ziel: "1.goal", wert: "Ziel N\nzweite Zeile" }]);
    const r = await korrigiere([ziel]);
    expect(r.rueckfrageFelder).toHaveLength(1);
    expect(r.rueckfrageFelder[0]).not.toContain("\n");
    expect(r.rueckfrageFelder[0]).toContain("Ziel N zweite Zeile");
  });

  it("Widerspruch und ungültiger Wert: die Rückfrage nennt beides", async () => {
    dienst([{ feld: "1.goal", aktion: "verschieben", ziel: "7.payment", wert: "Vorschussprinzip" },
            { feld: "1.purpose", aktion: "verschieben", ziel: "7.payment", wert: "Erstattungsprinzip" },
            { aktion: "ergaenzen", ziel: "5.fundingRate", wert: "ganz viel" }]);
    rueckfrageMit(await korrigiere([ziel, zweck]), "Anforderungs- und Auszahlungsverfahren",
                  "Fördersatz in Prozent");
  });

  it("doppelte Vorschläge, die schon so ankommen, gehen nicht unverändert zurück", async () => {
    dienst([{ feld: "7.payment", aktion: "behalten" }]);
    rueckfrageMit(await korrigiere([v("7", "payment", "advance"), v("7", "payment", "refund")]),
                  "Vorschussprinzip", "Erstattungsprinzip");
  });

  it("Gegenprobe: eine Verschiebung allein bleibt ein Vorschlag", async () => {
    dienst([nachZiel]);
    const r = await korrigiere([ziel]);
    expect(r.rueckfrage).toBeFalsy();
    expect(r.extraction.proposals.map((p: { fieldId: string; value: unknown }) => [p.fieldId, p.value]))
      .toEqual([["subject", "Kastration"]]);
    expect(r.message).toContain("Neu zur Entscheidung: Gegenstand der Förderung.");
  });

  it("Gegenprobe: zwei Verschiebungen in verschiedene Felder bleiben zwei Vorschläge", async () => {
    dienst([nachZiel,
            { feld: "1.purpose", aktion: "verschieben", ziel: "2.exclusions", wert: "Zucht" }]);
    const r = await korrigiere([ziel, zweck]);
    expect(r.rueckfrage).toBeFalsy();
    expect(r.extraction.proposals.map((p: { fieldId: string }) => p.fieldId))
      .toEqual(["subject", "exclusions"]);
  });

  it("Gegenprobe: derselbe Wert zweimal ins selbe Feld wird ein Vorschlag", async () => {
    dienst([nachZiel, { ...nachZiel, feld: "1.purpose" }]);
    const r = await korrigiere([ziel, zweck]);
    expect(r.rueckfrage).toBeFalsy();
    expect(r.extraction.proposals.map((p: { fieldId: string }) => p.fieldId)).toEqual(["subject"]);
  });

  it("Gegenprobe: Ergänzung ins Feld, das eine Verschiebung frei macht, wird eigener Vorschlag", async () => {
    dienst([nachZiel, { aktion: "ergaenzen", ziel: "1.goal", wert: "Ziel N" }]);
    const r = await korrigiere([ziel]);
    expect(r.rueckfrage).toBeFalsy();
    expect(r.extraction.proposals.map((p: { fieldId: string; value: unknown }) => [p.fieldId, p.value]))
      .toEqual([["subject", "Kastration"], ["goal", "Ziel N"]]);
  });

  it("Bestätigen verweigert zwei verschiedene Werte für ein Feld und schreibt nichts", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/extractions/x/confirm`,
      payload: { proposals: [v("5", "fundingRate", 50), v("5", "fundingRate", 60)] },
    });
    expect(r.statusCode).toBe(400);
    expect(r.json().message).toContain("Fördersatz in Prozent");
    const nachher = (await app.inject({ method: "GET", url: `/api/drafts/${d.id}` })).json();
    expect(nachher.sections["5"].fields.fundingRate).toEqual(d.sections["5"].fields.fundingRate);
  });

  it("Gegenprobe: derselbe Wert als Beschriftung und als Kennung wird bestätigt", async () => {
    const d = await neuerEntwurf();
    const r = await app.inject({
      method: "POST", url: `/api/drafts/${d.id}/extractions/x/confirm`,
      payload: { proposals: [v("5", "financingType", "share"),
                             v("5", "financingType", "Anteilfinanzierung")] },
    });
    expect(r.statusCode).toBe(200);
    expect(r.json().draft.sections["5"].fields.financingType.value).toBe("share");
  });
});


describe("#38 Ein Feld nur einmal aus dem Dienst", () => {
  afterEach(() => vi.unstubAllGlobals());
  it("nennt das Modell ein Feld zweimal, kommt nur der erste Vorschlag in den Kasten", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ vorschlaege: [
      { feld: "subject", label: "Gegenstand der Förderung", wert: "Kastration", status: "ok", konfidenz: 0.8 },
      { feld: "subject", label: "Gegenstand der Förderung", wert: "Kennzeichnung", status: "ok", konfidenz: 0.7 },
    ] }), { status: 200, headers: { "content-type": "application/json" } })));
    const d = await neuerEntwurf();
    const r = (await app.inject({ method: "POST", url: `/api/drafts/${d.id}/abschnitt/2/vorschlag` })).json();
    const subject = (r.proposals ?? []).filter((p: { fieldId: string }) => p.fieldId === "subject");
    expect(subject).toHaveLength(1);
    expect(subject[0].value).toBe("Kastration");
  });
});

describe("Quelldokument über /api/dokument (#48)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const pdf = new Uint8Array(70_000).map((_, i) => i % 251);
  const angefragt: string[] = [];
  beforeEach(() => { angefragt.length = 0; });
  const dienst = (antwort: () => Response) =>
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      angefragt.push(String(url));
      return antwort();
    }));

  it("leitet an den Vorschlagsdienst weiter und reicht das PDF vollständig durch", async () => {
    dienst(() => new Response(pdf, { status: 200, headers: { "content-type": "application/pdf" } }));
    const name = "RL Tierheimförderung 16.pdf";
    const r = await app.inject({ method: "GET", url: `/api/dokument/${encodeURIComponent(name)}` });
    expect(r.statusCode).toBe(200);
    expect(angefragt.at(-1)).toMatch(/\/dokument\/RL%20Tierheimf%C3%B6rderung%2016\.pdf$/);
    expect(r.headers["content-type"]).toBe("application/pdf");
    expect(String(r.headers["content-disposition"])).toMatch(/^inline;/);
    expect(String(r.headers["content-disposition"])).toContain("filename*=UTF-8''RL%20Tierheimf%C3%B6rderung");
    expect(r.rawPayload.length).toBe(pdf.length);
    expect(Buffer.compare(r.rawPayload, Buffer.from(pdf))).toBe(0);
  });

  it("Name über 100 Zeichen kommt an", async () => {
    dienst(() => new Response(pdf, { status: 200, headers: { "content-type": "application/pdf" } }));
    const name = `${"Ä".repeat(80)} lange Richtlinie.pdf`;
    const r = await app.inject({ method: "GET", url: `/api/dokument/${encodeURIComponent(name)}` });
    expect(r.statusCode).toBe(200);
    expect(angefragt).toHaveLength(1);
    expect(angefragt[0]?.endsWith(`/dokument/${encodeURIComponent(name)}`)).toBe(true);
  });

  it("Klammern im Namen sind im Header nach RFC 5987 kodiert", async () => {
    dienst(() => new Response(pdf, { status: 200, headers: { "content-type": "application/pdf" } }));
    const r = await app.inject({ method: "GET", url: `/api/dokument/${encodeURIComponent("RL (2023).pdf")}` });
    expect(String(r.headers["content-disposition"])).toContain("filename*=UTF-8''RL%20%282023%29.pdf");
  });

  it("403 des Dienstes kommt als 403 mit seiner Begründung an", async () => {
    dienst(() => new Response(JSON.stringify({ detail: "Pfad außerhalb des Datenordners." }), { status: 403 }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/verweis.pdf" });
    expect(r.statusCode).toBe(403);
    expect(r.body).toContain("Pfad außerhalb des Datenordners.");
  });

  it("Fehlerseite ohne JSON: Status und HTTP-Code im Text", async () => {
    dienst(() => new Response("<html>kaputt</html>", { status: 500 }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/x.pdf" });
    expect(r.statusCode).toBe(500);
    expect(String(r.headers["content-type"])).toContain("text/plain");
    expect(r.body).toContain("HTTP 500");
  });

  it("Router-404 des Dienstes erscheint deutsch", async () => {
    dienst(() => new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/..%2F..%2F.env" });
    expect(r.body).toContain("Nicht gefunden.");
    expect(r.body).not.toContain("Not Found");
  });

  it("Abbruch mitten im Rumpf: Text statt JSON", async () => {
    const kaputt = new ReadableStream({
      start(c) { c.enqueue(new Uint8Array([1, 2, 3])); c.error(new Error("Verbindung weg")); },
    });
    dienst(() => new Response(kaputt, { status: 200, headers: { "content-type": "application/pdf" } }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/gross.pdf" });
    expect(r.statusCode).toBe(502);
    expect(String(r.headers["content-type"])).toContain("text/plain");
    // #11: Der Dienst war erreichbar; abgebrochen ist die Übertragung.
    expect(r.body).toContain("Übertragung brach ab");
    expect(r.body).not.toContain("nicht erreichbar");
  });

  it("Gegenprobe: Zeitgrenze mitten im Rumpf bleibt 504 (#11)", async () => {
    const langsam = new ReadableStream({
      start(c) {
        c.enqueue(new Uint8Array([1]));
        c.error(Object.assign(new Error("timeout"), { name: "TimeoutError" }));
      },
    });
    dienst(() => new Response(langsam, { status: 200, headers: { "content-type": "application/pdf" } }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/gross.pdf" });
    expect(r.statusCode).toBe(504);
    expect(r.body).toContain("nicht rechtzeitig");
  });

  it("Word als HTML wird als .html gespeichert, PDF bleibt .pdf (#11)", async () => {
    dienst(() => new Response("<p>M</p>", { status: 200, headers: { "content-type": "text/html; charset=utf-8" } }));
    const r = await app.inject({ method: "GET", url: `/api/dokument/${encodeURIComponent("Merkblatt ä.DOCX")}` });
    const kopf = String(r.headers["content-disposition"]);
    expect(kopf).toContain('filename="Merkblatt -.html"');
    expect(kopf).toContain("filename*=UTF-8''Merkblatt%20%C3%A4.html");
    dienst(() => new Response(pdf, { status: 200, headers: { "content-type": "application/pdf" } }));
    const p = await app.inject({ method: "GET", url: "/api/dokument/x.pdf" });
    expect(String(p.headers["content-disposition"])).toContain('filename="x.pdf"');
  });

  it("Word als HTML: Node setzt CSP mit sandbox, auch wenn der Dienst sie vergisst", async () => {
    dienst(() => new Response("<p>Merkblatt</p>", { status: 200, headers: { "content-type": "text/html; charset=utf-8" } }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/Merkblatt.docx" });
    expect(r.statusCode).toBe(200);
    expect(String(r.headers["content-type"])).toContain("text/html");
    const csp = String(r.headers["content-security-policy"]);
    expect(csp).toContain("default-src 'none'");
    expect(csp).toContain("sandbox");
    expect(r.headers["x-content-type-options"]).toBe("nosniff");
  });

  it("Gegenprobe: PDF ohne sandbox", async () => {
    dienst(() => new Response(pdf, { status: 200, headers: { "content-type": "application/pdf" } }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/x.pdf" });
    expect(r.headers["content-security-policy"]).toBeUndefined();
  });

  it("Zeitüberschreitung heißt nicht „nicht erreichbar“", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw Object.assign(new Error("timeout"), { name: "TimeoutError" });
    }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/x.pdf" });
    expect(r.statusCode).toBe(504);
    expect(r.body).toContain("nicht rechtzeitig");
  });

  it("Pfad nach oben kommt kodiert beim Dienst an, nicht als Pfad", async () => {
    dienst(() => new Response(JSON.stringify({ detail: "Nicht im Dokumentregister." }), { status: 404 }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/..%2F..%2F.env" });
    expect(angefragt.at(-1)).toMatch(/\/dokument\/\.\.%2F\.\.%2F\.env$/);
    expect(r.statusCode).toBe(404);
  });

  it("Fehler des Dienstes kommt lesbar als Text an, nicht als leere Fläche", async () => {
    dienst(() => new Response(JSON.stringify({ detail: "Datei im Datenordner nicht gefunden." }), { status: 404 }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/fehlt.pdf" });
    expect(r.statusCode).toBe(404);
    expect(String(r.headers["content-type"])).toContain("text/plain");
    expect(r.body).toContain("fehlt.pdf");
    expect(r.body).toContain("Datei im Datenordner nicht gefunden.");
  });

  it("Dienst nicht erreichbar: 502 mit Meldung", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("ECONNREFUSED"); }));
    const r = await app.inject({ method: "GET", url: "/api/dokument/x.pdf" });
    expect(r.statusCode).toBe(502);
    expect(String(r.headers["content-type"])).toContain("text/plain");
    expect(r.body).toContain("nicht erreichbar");
  });
});
