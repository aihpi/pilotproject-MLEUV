import { describe, expect, it } from "vitest";
import { gliedern } from "./index";

// BF-25: Aufzählungen als Stichpunkte. Vorschau und Word-Export zerlegen gleich.
describe("Abschnittstext gliedern", () => {
  it("Leerzeile trennt Absätze, Einzelumbruch nicht", () => {
    expect(gliedern("Erster\nTeil.\n\nZweiter.")).toEqual([
      { text: "Erster Teil.", punkte: [] },
      { text: "Zweiter.", punkte: [] },
    ]);
  });

  it("Zeilen mit Aufzählungszeichen werden Stichpunkte des Absatzes", () => {
    expect(gliedern("Gefördert werden:\n- Kater\n• Katzen\n– Jungtiere")).toEqual([
      { text: "Gefördert werden:", punkte: ["Kater", "Katzen", "Jungtiere"] },
    ]);
  });

  it("eine umbrochene Zeile gehört zum letzten Stichpunkt", () => {
    expect(gliedern("Gefördert werden:\n- Kastration von\n  Katern")).toEqual([
      { text: "Gefördert werden:", punkte: ["Kastration von Katern"] },
    ]);
  });

  it("eine Liste nach einer Leerzeile gehört zum vorigen Absatz", () => {
    expect(gliedern("Gefördert werden:\n\n- Kater\n- Katzen")).toEqual([
      { text: "Gefördert werden:", punkte: ["Kater", "Katzen"] },
    ]);
  });

  it("eine Liste ganz am Anfang steht ohne Einleitung", () => {
    expect(gliedern("- Kater")).toEqual([{ text: "", punkte: ["Kater"] }]);
  });

  it("Gegenprobe: ein Gedankenstrich im Satz ist kein Stichpunkt", () => {
    expect(gliedern("Die Kosten – soweit belegt – werden erstattet.")).toEqual([
      { text: "Die Kosten – soweit belegt – werden erstattet.", punkte: [] },
    ]);
  });
});

describe("Abschnittstext gliedern, nach der Liste", () => {
  it("ein Satz direkt nach der Liste ist ein neuer Absatz, kein Teil des Stichpunkts", () => {
    expect(gliedern("Gefördert werden:\n- Kater\n- Katzen\nDie Zuwendung wird als Zuschuss gewährt.")).toEqual([
      { text: "Gefördert werden:", punkte: ["Kater", "Katzen"] },
      { text: "Die Zuwendung wird als Zuschuss gewährt.", punkte: [] },
    ]);
  });
});
