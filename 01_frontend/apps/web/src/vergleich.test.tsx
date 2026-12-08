import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

// BF-14: Das Werkzeug schlägt ähnliche Richtlinien vor, die Bearbeiterin wählt.
const gewaehlt = vi.fn();
let antwort: () => Promise<unknown> = async () => ({ kandidaten: [], gewaehlt: null });
vi.mock("./api", () => ({
  api: {
    vergleich: () => antwort(),
    vergleichWaehlen: (id: string, wahl: unknown) => {
      gewaehlt(id, wahl);
      return Promise.resolve({});
    },
  },
}));

const { VergleichKasten } = await import("./Vergleich");

beforeEach(() => gewaehlt.mockClear());
afterEach(cleanup);

describe("Vorbild aus dem Bestand", () => {
  it("sucht erst auf Knopfdruck und lässt einen Kandidaten wählen", async () => {
    antwort = async () => ({
      kandidaten: [{ datei: "k.pdf", kurzname: "RL Katzen", punkte: 1.6 },
                   { datei: "w.pdf", kurzname: "RL Wolf", punkte: 0.7 }],
      gewaehlt: null,
    });
    const geaendert = vi.fn();
    render(<VergleichKasten entwurf="d1" gewaehlt={null} onGeaendert={geaendert} />);
    expect(screen.queryByText("RL Katzen")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Ähnliche Richtlinien suchen/ }));
    await screen.findByText("RL Katzen");
    fireEvent.click(screen.getAllByRole("button", { name: /Als Vorbild verwenden/ })[0]!);
    await waitFor(() => expect(gewaehlt).toHaveBeenCalledWith("d1", { datei: "k.pdf", kurzname: "RL Katzen" }));
    await waitFor(() => expect(geaendert).toHaveBeenCalled());
  });

  it("gewähltes Vorbild lässt sich aufheben", async () => {
    render(<VergleichKasten entwurf="d1" gewaehlt={{ datei: "k.pdf", kurzname: "RL Katzen" }}
                            onGeaendert={() => {}} />);
    expect(screen.getByText(/RL Katzen/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Nicht mehr verwenden/ }));
    await waitFor(() => expect(gewaehlt).toHaveBeenCalledWith("d1", null));
  });

  it("ohne Kandidaten wird der Grund genannt", async () => {
    antwort = async () => ({ kandidaten: [], gewaehlt: null, grund: "Erst wenn Titel bestätigt sind." });
    render(<VergleichKasten entwurf="d1" gewaehlt={null} onGeaendert={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Ähnliche Richtlinien suchen/ }));
    await screen.findByText(/Erst wenn Titel bestätigt sind/);
  });

  it("ein Fehler wird sichtbar", async () => {
    antwort = async () => { throw new Error("Suche nicht erreichbar"); };
    render(<VergleichKasten entwurf="d1" gewaehlt={null} onGeaendert={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: /Ähnliche Richtlinien suchen/ }));
    expect((await screen.findByRole("alert")).textContent).toContain("Suche nicht erreichbar");
  });
});
