import { describe, expect, it } from "vitest";
import { herkunftText } from "./pages/Form";

// BF-15 im Formular: dieselbe Unterscheidung wie im Chat.
describe("Herkunft am Formularfeld", () => {
  it("ein geschlossener Wert nennt seinen Schluss", () => {
    const t = herkunftText({ schluss: "Tierschutzvereine sind privat" });
    expect(t).toContain("Geschlossen aus: Tierschutzvereine sind privat");
    expect(t).not.toContain("Regelfall");
  });

  it("Gegenprobe: Deckung und Berechnung gehen vor", () => {
    expect(herkunftText({ deckung: "x", schluss: "y" })).toContain("Gedeckt durch Ihre Angabe");
    expect(herkunftText({ berechnet: true, schluss: "y" })).toContain("berechnet");
  });

  it("Gegenprobe: ohne Schluss bleibt es beim Regelfall", () => {
    expect(herkunftText({})).toContain("Aus dem Regelfall abgeleitet");
  });
});
