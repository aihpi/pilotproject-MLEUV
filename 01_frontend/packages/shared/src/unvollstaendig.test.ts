import { describe, expect, it } from "vitest";
import { emptySections, sections, validateDraft, type RichtlinieDraft } from "./index";

/** #17 Fund 8 / BF-23: Folge unvollständiger oder verspäteter Anträge als eigene Angabe. */
const entwurf = (felder: Record<string, string>): RichtlinieDraft => {
  const d = {
    id: "t", ownerId: "o", title: "T", status: "draft", version: 1,
    createdAt: "", updatedAt: "", validation: { valid: false, issues: [] },
    profile: { jurisdiction: "land", gak: false, stateAid: false, fundingType: "project" },
    sections: emptySections(),
  } as RichtlinieDraft;
  for (const [id, value] of Object.entries(felder))
    d.sections["7"]!.fields[id] = { value, status: "confirmed", source: "user-form", confirmedByUser: true };
  return d;
};
const hinweis = (d: RichtlinieDraft) =>
  validateDraft(d).issues.find((i) => i.fieldId === "incompleteApplications");

describe("Unvollständige oder verspätete Anträge", () => {
  it("ist ein Auswahlfeld in Abschnitt 7 mit Ablehnung als erster Option", () => {
    const f = sections.find((s) => s.id === "7")!.fields.find((x) => x.id === "incompleteApplications")!;
    expect(f.kind).toBe("radio");
    expect(f.options![0]!.value).toBe("reject");
  });

  it("mahnt die Angabe an, sobald ein Antragsverfahren feststeht", () => {
    expect(hinweis(entwurf({ applicationProcedure: "analog" }))?.severity).toBe("warning");
  });

  it("Gegenprobe: ohne Antragsverfahren kein Hinweis, mit Angabe auch nicht", () => {
    expect(hinweis(entwurf({}))).toBeUndefined();
    expect(hinweis(entwurf({ applicationProcedure: "analog", incompleteApplications: "reject" })))
      .toBeUndefined();
  });
});
