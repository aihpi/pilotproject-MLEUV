import { describe, expect, it } from "vitest";
import { feldwertAusVorschlag, kanonischerWert, sections, type FieldDefinition } from "./index";

/** #17 Fund 2: zentrale Wache — jeder übernommene Wert in der Form, die das Feld erwartet. */
const feld = (sec: string, id: string) =>
  sections.find((s) => s.id === sec)!.fields.find((f) => f.id === id) as FieldDefinition;

describe("kanonischerWert", () => {
  it("bildet die Beschriftung eines Auswahlfelds auf die Kennung ab", () => {
    expect(kanonischerWert(feld("7", "payment"), "Erstattungsprinzip"))
      .toEqual({ gueltig: true, wert: "refund" });
  });

  it("Gegenprobe: eine Kennung bleibt, wie sie ist", () => {
    expect(kanonischerWert(feld("7", "payment"), "refund")).toEqual({ gueltig: true, wert: "refund" });
  });

  it("weist einen unbekannten Auswahlwert ab", () => {
    expect(kanonischerWert(feld("7", "payment"), "irgendwas").gueltig).toBe(false);
  });

  it("bildet Mehrfachauswahlen einzeln ab", () => {
    const f = feld("3", "recipients");
    const label = f.options![0]!.label;
    expect(kanonischerWert(f, [label]).wert).toEqual([f.options![0]!.value]);
  });

  it("macht aus einem deutschen Datum ISO", () => {
    const f = feld("7", "applicationDeadline");
    expect(kanonischerWert(f, "31. Dezember 2027")).toEqual({ gueltig: true, wert: "2027-12-31" });
    expect(kanonischerWert(f, "31.12.2027")).toEqual({ gueltig: true, wert: "2027-12-31" });
    expect(kanonischerWert(f, "2027-12-31")).toEqual({ gueltig: true, wert: "2027-12-31" });
    expect(kanonischerWert(f, "nächstes Jahr").gueltig).toBe(false);
  });

  it("macht aus einer Zahl mit Einheit eine Zahl, weist Text ohne Zahl ab", () => {
    const f = feld("5", "fundingRate");
    expect(kanonischerWert(f, "80 Prozent")).toEqual({ gueltig: true, wert: 80 });
    expect(kanonischerWert(f, "viel").gueltig).toBe(false);
  });

  it("Gegenprobe: Freitext und leere Werte bleiben unberührt", () => {
    expect(kanonischerWert(feld("2", "subject"), "Kastration")).toEqual({ gueltig: true, wert: "Kastration" });
    expect(kanonischerWert(feld("7", "payment"), null)).toEqual({ gueltig: true, wert: null });
  });
});

describe("kanonischerWert nach der Plan-Prüfung", () => {
  it("weist unmögliche Daten ab, auch in ISO", () => {
    const f = feld("7", "applicationDeadline");
    expect(kanonischerWert(f, "31.02.2027").gueltig).toBe(false);
    expect(kanonischerWert(f, "2027-02-31").gueltig).toBe(false);
    expect(kanonischerWert(f, "2027-13-45").gueltig).toBe(false);
  });

  it("nimmt bei einem Auswahlfeld eine Liste nur mit genau einem Element", () => {
    const f = feld("7", "payment");
    expect(kanonischerWert(f, ["Erstattungsprinzip"])).toEqual({ gueltig: true, wert: "refund" });
    expect(kanonischerWert(f, ["refund", "advance"]).gueltig).toBe(false);
  });

  it("trennt eine Mehrfachauswahl als Text an Kommas", () => {
    expect(kanonischerWert(feld("3", "recipients"), "Natürliche Personen, Kommunen und kommunale Einrichtungen"))
      .toEqual({ gueltig: true, wert: ["natural", "municipal"] });
  });

  it("Gegenprobe: eine Beschriftung mit „und“ bleibt ein Wert", () => {
    expect(kanonischerWert(feld("3", "recipients"), "Kommunen und kommunale Einrichtungen"))
      .toEqual({ gueltig: true, wert: ["municipal"] });
  });

  it("macht aus Millionenangaben keine falsche Zahl", () => {
    expect(feldwertAusVorschlag("1,5 Mio. Euro", "number")).toBe("1,5 Mio. Euro");
    expect(kanonischerWert(feld("5", "fundingRate"), "1,5 Mio. Euro").gueltig).toBe(false);
  });
});

describe("#19 Mehrfachauswahl mit „und“", () => {
  it("trennt an „und“ nur, wenn jedes Teil eine Beschriftung ist", () => {
    expect(kanonischerWert(feld("3", "recipients"), "Natürliche Personen und Kommunen und kommunale Einrichtungen").gueltig)
      .toBe(false);
    expect(kanonischerWert(feld("3", "recipients"), "Natürliche Personen und Juristische Personen des privaten Rechts"))
      .toEqual({ gueltig: true, wert: ["natural", "private"] });
  });
});
