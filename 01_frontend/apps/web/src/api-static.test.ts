import { describe, expect, it } from "vitest";
import { staticApi } from "./api-static";

/** #17: Der Offline-Modus übernimmt Werte wie der Server. */
describe("staticApi.confirm", () => {
  const vorschlag = (value: unknown) => [{ sectionId: "7", fieldId: "payment", label: "Auszahlung",
    value, confidence: 1, evidence: "" }] as never;

  it("bildet die Beschriftung auf die Kennung ab", async () => {
    const d = await staticApi.create({} as never);
    const r = await staticApi.confirm(d.id, "x", vorschlag("Erstattungsprinzip"));
    expect(r.draft.sections["7"]!.fields.payment!.value).toBe("refund");
  });

  it("weist Unbekanntes ab und lässt die Vorschläge unverändert", async () => {
    const d = await staticApi.create({} as never);
    const v = [
      { sectionId: "7", fieldId: "payment", label: "A", value: "Erstattungsprinzip", confidence: 1, evidence: "" },
      { sectionId: "7", fieldId: "selection", label: "B", value: "irgendwas", confidence: 1, evidence: "" },
    ] as never as { value: unknown }[];
    await expect(staticApi.confirm(d.id, "x", v as never)).rejects.toThrow(/passt nicht/);
    expect(v[0]!.value).toBe("Erstattungsprinzip");
    const nachher = await staticApi.draft(d.id);
    expect(nachher.sections["7"]?.fields.payment).toBeUndefined();
    expect(nachher.version).toBe(d.version);
  });

  // #38: sonst gewänne der letzte Wert still.
  it("weist zwei verschiedene Werte für ein Feld ab", async () => {
    const d = await staticApi.create({} as never);
    await expect(staticApi.confirm(d.id, "x", [...vorschlag("Erstattungsprinzip"),
                                               ...vorschlag("Vorschussprinzip")] as never))
      .rejects.toThrow(/Anforderungs- und Auszahlungsverfahren/);
    expect((await staticApi.draft(d.id)).sections["7"]?.fields.payment).toBeUndefined();
  });

  it("Gegenprobe: derselbe Wert als Beschriftung und als Kennung geht durch", async () => {
    const d = await staticApi.create({} as never);
    const r = await staticApi.confirm(d.id, "x", [...vorschlag("Erstattungsprinzip"),
                                                  ...vorschlag("refund")] as never);
    expect(r.draft.sections["7"]!.fields.payment!.value).toBe("refund");
  });
});
