import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RichtlinieDraft } from "@richtlinie/shared";

// Die Wahl eines Vorbilds darf ungespeicherte Eingaben im Formular nicht verwerfen (#31).
let entwurf: RichtlinieDraft;
vi.mock("./api", () => ({
  api: {
    // Jedes Laden ein neues Objekt, wie über das Netz.
    draft: async () => structuredClone(entwurf),
    vergleich: async () => ({ kandidaten: [{ datei: "k.pdf", kurzname: "RL Katzen", punkte: 1 }],
                              gewaehlt: null }),
    vergleichWaehlen: async (_id: string, wahl: { datei: string; kurzname: string } | null) => {
      entwurf = { ...entwurf, vergleichsrichtlinie: wahl };
      return structuredClone(entwurf);
    },
  },
}));

const { staticApi } = await import("./api-static");
const { SectionPage } = await import("./pages/Form");

afterEach(cleanup);

describe("Vorbild wählen im Formular", () => {
  it("eingetippter Wert bleibt nach der Wahl stehen", async () => {
    entwurf = await staticApi.create({ gak: false, stateAid: false } as never);
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[`/entwurf/${entwurf.id}/abschnitt/4`]}>
          <Routes><Route path="/entwurf/:id/abschnitt/:sectionId" element={<SectionPage />} /></Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    const feld = (await screen.findByLabelText(/Zuwendungsvoraussetzungen/)) as HTMLTextAreaElement;
    fireEvent.change(feld, { target: { value: "Noch nicht gespeichert" } });
    fireEvent.click(screen.getByRole("button", { name: /Ähnliche Richtlinien suchen/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Als Vorbild verwenden/ }));
    await screen.findByText(/Gewählt:/);
    await waitFor(() => expect(entwurf.vergleichsrichtlinie?.datei).toBe("k.pdf"));
    expect(((await screen.findByLabelText(/Zuwendungsvoraussetzungen/)) as HTMLTextAreaElement).value)
      .toBe("Noch nicht gespeichert");
  });
});
