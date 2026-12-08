import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChatReply } from "@richtlinie/shared";

/** Prüffall zu Issue #6, BF-06: Eingabe nach einer Antwort ohne Vorschlag. */
const mitVorschlag: ChatReply = {
  message: "Ich schlage vor: Titel.",
  extraction: {
    id: "e2", messageId: "m2", followUpQuestions: [], conflicts: [],
    proposals: [{ sectionId: "0", fieldId: "title", label: "Titel", value: "Titel D",
                  confidence: 1, evidence: "" }],
  },
  progress: 10,
};
let antwort: () => ChatReply = () => leereAntwort;
const korrekturAufrufe: unknown[][] = [];
let bestaetigen: (...args: unknown[]) => Promise<unknown> = async () => {
  throw new Error("nicht gesetzt");
};
let korrekturAntwort: () => ChatReply | Promise<ChatReply> = () => leereAntwort;

const leereAntwort: ChatReply = {
  message: "Aus Ihrer Angabe lässt sich noch kein Vorschlag ableiten.",
  extraction: { id: "e1", messageId: "m1", proposals: [], followUpQuestions: [], conflicts: [] },
  progress: 10,
};

vi.mock("./api", async () => {
  const { staticApi } = await import("./api-static");
  return {
    api: {
      ...staticApi,
      chat: async () => antwort(),
      chatAusVerlauf: async () => leereAntwort,
      confirm: (...args: unknown[]) => bestaetigen(...args),
      korrektur: async (...args: unknown[]) => {
        korrekturAufrufe.push(args);
        return korrekturAntwort();
      },
    },
  };
});

const { ChatPage } = await import("./pages/Chat");
const { staticApi } = await import("./api-static");

async function zeigeChat() {
  const d = await staticApi.create({} as never);
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={[`/entwurf/${d.id}/chat`]}>
        <Routes>
          <Route path="/entwurf/:id/chat" element={<ChatPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  const feld = await screen.findByLabelText("Ihre Antwort");
  fireEvent.change(feld, { target: { value: "etwas" } });
  fireEvent.click(screen.getByRole("button", { name: "Antwort senden" }));
}

describe("BF-06 Eingabe nach leerem Vorschlag", () => {
  afterEach(cleanup);

  it("lässt das Eingabefeld frei, wenn kein Vorschlag kommt", async () => {
    antwort = () => leereAntwort;
    await zeigeChat();
    await screen.findByText(leereAntwort.message);
    await waitFor(() => expect(screen.getByLabelText("Ihre Antwort")).not.toBeDisabled());
  });

  it("Gegenprobe: sperrt die Eingabe, solange ein Vorschlag zu entscheiden ist", async () => {
    antwort = () => mitVorschlag;
    await zeigeChat();
    await screen.findByText(mitVorschlag.message);
    expect(screen.getByLabelText("Ihre Antwort")).toBeDisabled();
  });
});

describe("BF-07 Eingabe nach „Korrigieren“", () => {
  afterEach(cleanup);

  it("schickt die nächste Eingabe als Korrektur zum verworfenen Vorschlag", async () => {
    korrekturAufrufe.length = 0;
    korrekturAntwort = () => leereAntwort;
    antwort = () => mitVorschlag;
    await zeigeChat();
    await screen.findByText(mitVorschlag.message);
    fireEvent.click(screen.getByRole("button", { name: /Korrigieren/ }));
    const feld = screen.getByLabelText("Ihre Antwort");
    await waitFor(() => expect(feld).not.toBeDisabled());
    fireEvent.change(feld, { target: { value: "kann so bleiben" } });
    fireEvent.click(screen.getByRole("button", { name: "Antwort senden" }));
    await waitFor(() => expect(korrekturAufrufe).toHaveLength(1));
    expect(korrekturAufrufe[0]![1]).toBe("kann so bleiben");
    expect(korrekturAufrufe[0]![2]).toEqual(mitVorschlag.extraction.proposals);
  });
});

describe("BF-07 Rückfrage bei unklarer Korrektur", () => {
  afterEach(cleanup);

  it("bleibt nach der Rückfrage bei der Korrektur zum selben Vorschlag", async () => {
    korrekturAufrufe.length = 0;
    korrekturAntwort = () => ({ ...leereAntwort, message: "Was genau soll sich ändern?",
                                rueckfrage: true });
    antwort = () => mitVorschlag;
    await zeigeChat();
    await screen.findByText(mitVorschlag.message);
    fireEvent.click(screen.getByRole("button", { name: /Korrigieren/ }));
    const feld = screen.getByLabelText("Ihre Antwort");
    for (const text of ["das stimmt so nicht", "bitte Titel E"]) {
      await waitFor(() => expect(feld).not.toBeDisabled());
      fireEvent.change(feld, { target: { value: text } });
      fireEvent.click(screen.getByRole("button", { name: "Antwort senden" }));
      await waitFor(() => expect(String(korrekturAufrufe.at(-1)?.[1])).toContain(text));
    }
    expect(korrekturAufrufe).toHaveLength(2);
    expect(korrekturAufrufe[1]![2]).toEqual(mitVorschlag.extraction.proposals);
    // #17 Fund 5: die Antwort auf die Rückfrage geht mit der ersten Korrektur zusammen.
    expect(String(korrekturAufrufe[1]![1])).toContain("das stimmt so nicht");
  });
});

describe("#17 Fund 5: Fehler bei der Korrektur", () => {
  afterEach(cleanup);

  it("zeigt den Fehler und lässt die Eingabe frei", async () => {
    korrekturAufrufe.length = 0;
    korrekturAntwort = () => Promise.reject(new Error("Dienst nicht erreichbar"));
    antwort = () => mitVorschlag;
    await zeigeChat();
    await screen.findByText(mitVorschlag.message);
    fireEvent.click(screen.getByRole("button", { name: /Korrigieren/ }));
    const feld = screen.getByLabelText("Ihre Antwort");
    await waitFor(() => expect(feld).not.toBeDisabled());
    fireEvent.change(feld, { target: { value: "statt Titel D bitte Titel E" } });
    fireEvent.click(screen.getByRole("button", { name: "Antwort senden" }));
    await screen.findByText(/nicht ausgewertet/);
    await waitFor(() => expect(screen.getByLabelText("Ihre Antwort")).not.toBeDisabled());
  });
});

describe("#17 Nachprüfung: Übernehmen und erste Nachricht", () => {
  afterEach(cleanup);

  it("zeigt einen abgewiesenen Wert beim Übernehmen an und lässt den Kasten offen", async () => {
    bestaetigen = async () => { throw new Error("„x“ passt nicht zum Feld „Titel“."); };
    antwort = () => mitVorschlag;
    await zeigeChat();
    await screen.findByText(mitVorschlag.message);
    fireEvent.click(screen.getByRole("button", { name: "Vorschlag übernehmen" }));
    await screen.findByText(/passt nicht zum Feld/);
    expect(screen.getByRole("button", { name: "Vorschlag übernehmen" })).toBeInTheDocument();
  });

  it("die erste Nachricht nach dem Laden nennt keine Rückschau", async () => {
    const d = await staticApi.create({} as never);
    await staticApi.update(d.id, { expectedVersion: d.version, sections: {
      "0": { fields: { title: { value: "Titel K", status: "confirmed", source: "user-form",
                                confirmedByUser: true } } },
      "1": { fields: {
        goal: { value: "Ziel K", status: "confirmed", source: "user-form", confirmedByUser: true },
        purpose: { value: "Zweck K", status: "confirmed", source: "user-form", confirmedByUser: true } } },
    } });
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter initialEntries={[`/entwurf/${d.id}/chat`]}>
          <Routes><Route path="/entwurf/:id/chat" element={<ChatPage />} /></Routes>
        </MemoryRouter>
      </QueryClientProvider>,
    );
    await screen.findByLabelText("Ihre Antwort");
    expect(screen.queryByText(/übernommen/)).toBeNull();
  });
});

describe("#19 Ausweg aus dem Korrekturmodus", () => {
  afterEach(cleanup);

  async function inKorrektur() {
    korrekturAufrufe.length = 0;
    antwort = () => mitVorschlag;
    await zeigeChat();
    await screen.findByText(mitVorschlag.message);
    fireEvent.click(screen.getByRole("button", { name: /Korrigieren/ }));
  }

  it("„Korrektur abbrechen“ bringt den Vorschlag zurück in den Kasten", async () => {
    await inKorrektur();
    fireEvent.click(await screen.findByRole("button", { name: "Korrektur abbrechen" }));
    expect(await screen.findByRole("button", { name: "Vorschlag übernehmen" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Korrektur abbrechen" })).toBeNull();
  });

  it("ist gesperrt, solange die Korrektur ausgewertet wird", async () => {
    let fertig: (r: ChatReply) => void = () => {};
    korrekturAntwort = () => new Promise<ChatReply>((res) => { fertig = res; });
    await inKorrektur();
    const feld = screen.getByLabelText("Ihre Antwort");
    await waitFor(() => expect(feld).not.toBeDisabled());
    fireEvent.change(feld, { target: { value: "statt Titel D bitte Titel E" } });
    fireEvent.click(screen.getByRole("button", { name: "Antwort senden" }));
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Korrektur abbrechen" })).toBeDisabled());
    fertig(leereAntwort);
  });

  it("schickt nach einer Rückfrage wegen ungültiger Werte die alten Teile nicht mit", async () => {
    korrekturAntwort = () => ({ ...leereAntwort, message: "passt nicht", rueckfrage: true,
                                rueckfrageArt: "ungueltig", rueckfrageFelder: ["Auszahlungsverfahren"] });
    await inKorrektur();
    const feld = screen.getByLabelText("Ihre Antwort");
    for (const text of ["Auszahlung irgendwie", "lassen Sie es so"]) {
      await waitFor(() => expect(feld).not.toBeDisabled());
      fireEvent.change(feld, { target: { value: text } });
      fireEvent.click(screen.getByRole("button", { name: "Antwort senden" }));
      await waitFor(() => expect(String(korrekturAufrufe.at(-1)?.[1])).toContain(text));
    }
    expect(String(korrekturAufrufe[1]![1])).not.toContain("irgendwie");
    // Der Bezug zum Feld bleibt erhalten (#19, zweite Prüfung).
    expect(String(korrekturAufrufe[1]![1])).toContain("Auszahlungsverfahren");
  });

  // #38: Das Modell sieht die Rückfrage nicht; ohne Feld und Auswahl könnte es eine Antwort
  // wie „Kastration“ keinem Feld zuordnen.
  it("schickt nach einer Rückfrage zu zwei Werten Korrektur und Feldbezug mit, nur einmal", async () => {
    const zu = "Gegenstand der Förderung (zur Wahl: Kastration oder Kennzeichnung)";
    korrekturAntwort = () => ({ ...leereAntwort, message: "Welcher gilt?", rueckfrage: true,
                                rueckfrageArt: "nachfragen", rueckfrageFelder: [zu] });
    await inKorrektur();
    const feld = screen.getByLabelText("Ihre Antwort");
    for (const text of ["beides nach Gegenstand", "Kastration", "wirklich Kastration"]) {
      await waitFor(() => expect(feld).not.toBeDisabled());
      fireEvent.change(feld, { target: { value: text } });
      fireEvent.click(screen.getByRole("button", { name: "Antwort senden" }));
      await waitFor(() => expect(String(korrekturAufrufe.at(-1)?.[1])).toContain(text));
    }
    const zweite = String(korrekturAufrufe[1]![1]);
    expect(zweite).toContain("beides nach Gegenstand");
    expect(zweite).toContain(`Zu „${zu}“:`);
    expect(String(korrekturAufrufe[2]![1]).split(`Zu „${zu}“:`)).toHaveLength(2);
  });
});
