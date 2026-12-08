import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RichtlinieDraft } from "@richtlinie/shared";
import type { ReactElement } from "react";

// #7 (BF-28): Ein Ausfall von Suchindex oder Musterbausteinen muss in der Oberfläche auffallen.
let status: () => Promise<unknown> = async () => ({ probleme: [] });
let entwurf: RichtlinieDraft;
vi.mock("./api", () => ({
  api: {
    status: () => status(),
    draft: async () => structuredClone(entwurf),
    abschnittsvorschlag: async () => { throw new Error("Die fachliche Zuarbeit ist derzeit nicht erreichbar."); },
  },
}));

const { DienstHinweis } = await import("./DienstHinweis");
const { staticApi } = await import("./api-static");
const { SectionPage } = await import("./pages/Form");

const mitQuery = (kind: ReactElement) =>
  render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    {kind}</QueryClientProvider>);

afterEach(cleanup);

describe("Hinweis zum Dienst", () => {
  it("zeigt die Probleme", async () => {
    status = async () => ({ probleme: ["Der Suchindex fehlt (Sammlung x)."] });
    mitQuery(<DienstHinweis />);
    expect(await screen.findByText(/Der Suchindex fehlt/)).toBeTruthy();
    expect(screen.getByText("Hinweis zum Dienst")).toBeTruthy();
  });

  it("Gegenprobe: ohne Probleme kein Kasten", async () => {
    let geladen = false;
    status = async () => { geladen = true; return { probleme: [] }; };
    mitQuery(<DienstHinweis />);
    // Erst nach der Antwort prüfen, sonst ist der Kasten nur noch nicht da.
    await waitFor(() => expect(geladen).toBe(true));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText("Hinweis zum Dienst")).toBeNull();
  });

  it("Abruffehler wird sichtbar", async () => {
    status = async () => { throw new Error("HTTP 500"); };
    mitQuery(<DienstHinweis />);
    expect(await screen.findByText(/Status des Dienstes nicht abrufbar/)).toBeTruthy();
  });

  it("Antwort ohne Liste lässt die Seite stehen", async () => {
    let geladen = false;
    status = async () => { geladen = true; return {}; };
    mitQuery(<DienstHinweis />);
    await waitFor(() => expect(geladen).toBe(true));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText("Hinweis zum Dienst")).toBeNull();
  });

  it("GAK-Hinweis nur bei GAK-Entwürfen", async () => {
    status = async () => ({ probleme: [], gakProbleme: ["Die GAK-Musterbausteine fehlen."] });
    const { unmount } = mitQuery(<DienstHinweis gak />);
    expect(await screen.findByText(/GAK-Musterbausteine fehlen/)).toBeTruthy();
    unmount();
    let geladen = false;
    status = async () => { geladen = true; return { probleme: [], gakProbleme: ["Die GAK-Musterbausteine fehlen."] }; };
    mitQuery(<DienstHinweis />);
    await waitFor(() => expect(geladen).toBe(true));
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(/GAK-Musterbausteine/)).toBeNull();
  });

  it("ist auf Startseite, Abschnittsübersicht und im Chat eingebunden", async () => {
    const { readFileSync } = await import("node:fs");
    for (const seite of ["pages/Dashboard.tsx", "pages/Form.tsx", "pages/Chat.tsx"])
      expect(readFileSync(new URL(seite, import.meta.url), "utf8")).toMatch(/<DienstHinweis\b/);
    // Abschnittsübersicht und Chat kennen den Entwurf und geben weiter, ob er GAK ist.
    for (const seite of ["pages/Form.tsx", "pages/Chat.tsx"])
      expect(readFileSync(new URL(seite, import.meta.url), "utf8")).toMatch(/<DienstHinweis gak=/);
  });

  it("Offline-Modus meldet keine Probleme", async () => {
    expect((await staticApi.status()).probleme).toEqual([]);
  });
});

// Rückschritt-Schutz: Das Formular war schon vor #7 so; der Test sichert die Erwartung von BF-28.
describe("Formular bei Fehler des Dienstes", () => {
  it("zeigt die Meldung und bleibt bedienbar", async () => {
    entwurf = await staticApi.create({ gak: false, stateAid: false } as never);
    mitQuery(
      <MemoryRouter initialEntries={[`/entwurf/${entwurf.id}/abschnitt/4`]}>
        <Routes><Route path="/entwurf/:id/abschnitt/:sectionId" element={<SectionPage />} /></Routes>
      </MemoryRouter>,
    );
    const knopf = await screen.findByRole("button", { name: "Vorschlag holen" });
    fireEvent.click(knopf);
    expect(await screen.findByText(/nicht erreichbar/)).toBeTruthy();
    expect((screen.getByRole("button", { name: "Vorschlag holen" }) as HTMLButtonElement).disabled).toBe(false);
    const feld = screen.getByLabelText(/Zuwendungsvoraussetzungen/) as HTMLTextAreaElement;
    fireEvent.change(feld, { target: { value: "weiter tippen" } });
    expect(feld.value).toBe("weiter tippen");
  });
});
