import { describe, expect, it } from "vitest";
import {
  emptySections,
  empfaengerWiederholungKuerzen,
  type FieldProposal,
  type FieldValue,
  type RichtlinieDraft,
} from "./index";

/**
 * BF-12: In den Voraussetzungen und Auswahlkriterien stand der Empfängerkreis noch einmal,
 * obwohl er in Baustein 3 schon bestätigt war. Ein Hilfetext am Feld half nicht (F-33,
 * 0 von 3). Hier wird satzweise gekürzt, ohne Modell.
 */

const entwurf = (
  details?: string,
  empfaenger?: string[],
  bestaetigt = true,
): RichtlinieDraft => {
  const d: RichtlinieDraft = {
    id: "1", ownerId: "u", title: "",
    profile: { jurisdiction: "land", gak: false, stateAid: false, fundingType: "project" },
    sections: emptySections(),
    validation: { valid: false, issues: [] },
    status: "draft", version: 1, createdAt: "", updatedAt: "",
  };
  const feld = (value: string | string[]): FieldValue => ({
    value, status: bestaetigt ? "confirmed" : "suggested", source: "user-chat",
    confirmedByUser: bestaetigt,
  });
  d.sections["3"] = {
    fields: {
      ...(details ? { recipientDetails: feld(details) } : {}),
      ...(empfaenger ? { recipients: feld(empfaenger) } : {}),
    },
  };
  return d;
};

const vorschlag = (value: string, fieldId = "requirements", extra = {}): FieldProposal => ({
  sectionId: "4",
  fieldId,
  label: fieldId === "selectionCriteria" ? "Auswahl- und Wertungskriterien" : "Zuwendungsvoraussetzungen",
  value, confidence: 0.8, evidence: "", ...extra,
});

const IMKER = "Imkervereine mit Sitz im Land";
const WIEDER = "Der Antragsteller muss ein Imkerverein mit Sitz im Land sein.";
const ECHT = "Der Verein muss seit mindestens zwei Jahren bestehen.";

describe("Empfängerkreis nicht in Voraussetzungen wiederholen (BF-12)", () => {
  it("streicht den wiederholenden Satz, die echte Voraussetzung bleibt", () => {
    const r = empfaengerWiederholungKuerzen(vorschlag(`${WIEDER} ${ECHT}`), entwurf(IMKER));
    expect(r.proposal?.value).toBe(ECHT);
    expect(r.entfernt).toEqual([WIEDER]);
  });

  it("gilt auch für die Auswahlkriterien", () => {
    const r = empfaengerWiederholungKuerzen(
      vorschlag(`${WIEDER} ${ECHT}`, "selectionCriteria"), entwurf(IMKER));
    expect(r.entfernt).toEqual([WIEDER]);
  });

  it("Stichpunkte bleiben Stichpunkte", () => {
    const r = empfaengerWiederholungKuerzen(
      vorschlag(`- ${WIEDER}\n- ${ECHT}`), entwurf(IMKER));
    expect(r.proposal?.value).toBe(`- ${ECHT}`);
  });

  it("nummerierte und a)-Listen: die Marke geht mit dem Satz, Nummern ohne Lücke", () => {
    expect(empfaengerWiederholungKuerzen(
      vorschlag(`1. ${WIEDER}\n2. ${ECHT}`), entwurf(IMKER)).proposal?.value).toBe(`1. ${ECHT}`);
    expect(empfaengerWiederholungKuerzen(
      vorschlag(`a) ${WIEDER}\nb) ${ECHT}`), entwurf(IMKER)).proposal?.value).toBe(`a) ${ECHT}`);
  });

  it("Gegenprobe: eine zweite Liste und eine Unterliste behalten ihre Nummern", () => {
    const zwei = empfaengerWiederholungKuerzen(
      vorschlag(`1. ${WIEDER}\n2. ${ECHT}\n\nAuswahl:\n1. Größe\n2. Lage`), entwurf(IMKER));
    expect(zwei.proposal?.value).toBe(`1. ${ECHT}\n\nAuswahl:\n1. Größe\n2. Lage`);
    const leer = empfaengerWiederholungKuerzen(
      vorschlag(`1. ${WIEDER}\n2. ${ECHT}\n\n1. Größe\n2. Lage`), entwurf(IMKER));
    expect(leer.proposal?.value).toBe(`1. ${ECHT}\n\n1. Größe\n2. Lage`);
    const unter = empfaengerWiederholungKuerzen(
      vorschlag(`1. Satzung\n   1. ${WIEDER}\n   2. ${ECHT}\n2. Lage\n   1. Größe`), entwurf(IMKER));
    expect(unter.proposal?.value).toBe(`1. Satzung\n   1. ${ECHT}\n2. Lage\n   1. Größe`);
  });

  it("ein mit Semikolon abgetrennter Rest endet mit Punkt", () => {
    const r = empfaengerWiederholungKuerzen(
      vorschlag("Der Verein muss seit zwei Jahren bestehen; Antragsteller sind Imkervereine mit Sitz im Land."),
      entwurf(IMKER));
    expect(r.proposal?.value).toBe("Der Verein muss seit zwei Jahren bestehen.");
  });

  it("besteht der ganze Wert aus Wiederholung, fällt der Vorschlag weg", () => {
    const r = empfaengerWiederholungKuerzen(vorschlag(WIEDER), entwurf(IMKER));
    expect(r.proposal).toBeNull();
    expect(r.entfernt).toEqual([WIEDER]);
  });

  it("vergleicht auch mit den Beschriftungen der bestätigten Auswahl", () => {
    const satz = "Antragsteller sind Kommunen und kommunale Einrichtungen.";
    const r = empfaengerWiederholungKuerzen(
      vorschlag(`${satz} ${ECHT}`), entwurf(undefined, ["municipal"]));
    expect(r.entfernt).toEqual([satz]);
  });

  it("eine Deckung, die nur den gestrichenen Satz belegt, fällt mit weg", () => {
    const r = empfaengerWiederholungKuerzen(
      vorschlag(`${WIEDER} ${ECHT}`, "requirements",
        { deckung: "Antragsberechtigt sind Imkervereine mit Sitz im Land" }),
      entwurf(IMKER));
    expect(r.proposal?.deckung).toBeUndefined();
  });

  describe("Gegenproben", () => {
    it("ein nur vorgeschlagener Empfängerkreis zählt nicht", () => {
      const r = empfaengerWiederholungKuerzen(
        vorschlag(`${WIEDER} ${ECHT}`), entwurf(IMKER, undefined, false));
      expect(r.entfernt).toEqual([]);
      expect(r.proposal?.value).toBe(`${WIEDER} ${ECHT}`);
    });

    it("ein Satz mit eigenem Inhalt bleibt, auch mit Sitz und Land", () => {
      for (const satz of [
        "Der Imkerverein muss seinen Sitz seit drei Jahren im Land haben.",
        "Antragsteller müssen ihren Sitz im Land haben.",
      ]) {
        const r = empfaengerWiederholungKuerzen(vorschlag(satz), entwurf(IMKER));
        expect(r.entfernt).toEqual([]);
      }
    });

    it("eine Verneinung bleibt, auch wenn sie das einzige neue Wort ist", () => {
      const satz = "Imkervereine mit Sitz im Land werden nicht gefördert.";
      expect(empfaengerWiederholungKuerzen(vorschlag(satz), entwurf(IMKER)).entfernt).toEqual([]);
    });

    it("Abkürzungen zerlegen keinen Satz, auch wenn der erste Teil gedeckt wäre", () => {
      for (const satz of [
        `Gefördert werden Imkervereine mit Sitz im Land, z. B. Kreisverbände. ${ECHT}`,
        "Gefördert werden Imkervereine im Land als e. V., sofern sie seit zwei Jahren bestehen.",
        "Imkervereine mit Sitz im Land i. S. d. Satzung, die Bienen halten.",
        "Vorzulegen sind z. B. Satzung und Registerauszug nach Art. 3 Abs. 2.",
      ]) {
        const r = empfaengerWiederholungKuerzen(vorschlag(satz), entwurf(IMKER));
        expect(r.proposal?.value).toBe(satz);
      }
    });

    it("ein Satz mit Normzitat, Zahl oder Kürzel bleibt", () => {
      for (const satz of [
        "Antragsberechtigt sind Imkervereine mit Sitz im Land (§ 3 LHO).",
        "Antragsberechtigt sind Imkervereine mit Sitz im Land ab 2020.",
      ]) {
        expect(empfaengerWiederholungKuerzen(vorschlag(satz), entwurf(IMKER)).entfernt).toEqual([]);
      }
      const kmu = "Kleine und mittlere Unternehmen (KMU) sind antragsberechtigt.";
      expect(empfaengerWiederholungKuerzen(vorschlag(kmu), entwurf(undefined, ["sme"])).entfernt)
        .toEqual([]);
    });

    it("eine Deckung, die auch den verbleibenden Satz trägt, bleibt", () => {
      const r = empfaengerWiederholungKuerzen(
        vorschlag(`${WIEDER} Der Imkerverein muss im Land tätig sein.`, "requirements",
          { deckung: "im Land" }),
        entwurf(IMKER));
      expect(r.entfernt).toEqual([WIEDER]);
      expect(r.proposal?.deckung).toBe("im Land");
    });

    it("andere Felder bleiben unberührt", () => {
      const r = empfaengerWiederholungKuerzen(
        vorschlag("Imkervereine mit Sitz im Land", "area"), entwurf(IMKER));
      expect(r.proposal?.value).toBe("Imkervereine mit Sitz im Land");
    });

    it("unter zwei Inhaltswörtern wird nichts gestrichen (bewusste Grenze)", () => {
      const satz = "Antragsteller müssen Imkervereine sein.";
      expect(empfaengerWiederholungKuerzen(vorschlag(satz), entwurf(IMKER)).entfernt).toEqual([]);
    });

    it("Empfänger und Voraussetzung in einem Satz bleiben stehen (offene Grenze von BF-12)", () => {
      const satz = "Antragsberechtigt sind Imkervereine mit Sitz im Land, die seit zwei Jahren bestehen.";
      expect(empfaengerWiederholungKuerzen(vorschlag(satz), entwurf(IMKER)).entfernt).toEqual([]);
    });

    it("ohne Änderung bleibt der Vorschlag derselbe", () => {
      const p = vorschlag(ECHT);
      expect(empfaengerWiederholungKuerzen(p, entwurf(IMKER)).proposal).toBe(p);
    });
  });
});
