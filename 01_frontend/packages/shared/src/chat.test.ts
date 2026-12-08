import { describe, expect, it } from "vitest";
import {
  chatStages,
  emptySections,
  feldLeer,
  feldwertAusVorschlag,
  freigabeGueltig,
  istBelegSatz,
  istWiederholung,
  naechsteFrage,
  nextChatStage,
  schlussformel,
  UNTERZEICHNUNG,
  ersteFrage,
  sections,
  stufenFelder,
  suchtextFuer,
  type FieldValue,
  type RichtlinieDraft,
  type SectionId,
} from "./index";

/**
 * Was der Chat einsammelt — und was er dabei verliert.
 *
 * Anlass ist ein Durchlauf über die Oberfläche am 18.09.2026: Die Bearbeiterin schrieb „der
 * Fördersatz soll 90 Prozent betragen, als Anteilfinanzierung in Form eines Zuschusses". In
 * den Feldern kam nichts davon an, weil die Chat-Stufe nur ihre beiden gefragten Felder an
 * den Vorschlagsdienst weitergab. Die Prüfregeln dazu sind vorhanden und einzeln getestet —
 * sie schlugen trotzdem nicht an, denn ihre Eingangsgrößen blieben leer.
 *
 * Kein einziger Test hätte das gemeldet: geprüft war die Regel, nicht der Weg der Angabe
 * dorthin. Diese Datei deckt den Weg ab.
 */

const entwurf = (): RichtlinieDraft => ({
  id: "1",
  ownerId: "u",
  title: "",
  profile: { jurisdiction: "land", gak: false, stateAid: false, fundingType: "project" },
  sections: emptySections(),
  validation: { valid: false, issues: [] },
  status: "draft",
  version: 1,
  createdAt: "",
  updatedAt: "",
});

const stufe = (sectionId: string) =>
  chatStages.find((s) => s.sectionId === sectionId)!;

describe("stufenFelder sammelt den ganzen Abschnitt", () => {
  it("nimmt mehr Felder, als die Frage nennt", () => {
    const s = stufe("5");
    const gesammelt = stufenFelder(s, entwurf()).map((f) => f.id);
    expect(gesammelt.length).toBeGreaterThan(s.fieldIds.length);
  });

  it("nimmt den Fördersatz mit — daran hängt der kommunale Höchstsatz", () => {
    const gesammelt = stufenFelder(stufe("5"), entwurf()).map((f) => f.id);
    expect(gesammelt).toContain("fundingRate");
    expect(gesammelt).toContain("financingType");
  });

  it("lässt weg, was ein Mensch schon bestätigt hat", () => {
    const d = entwurf();
    d.sections["5"] = {
      fields: {
        fundingRate: { value: 60, status: "confirmed", source: "user-chat", confirmedByUser: true },
      },
    };
    expect(stufenFelder(stufe("5"), d).map((f) => f.id)).not.toContain("fundingRate");
  });

  it("lässt weg, was der gegenwärtige Pfad ausblendet", () => {
    const d = entwurf();
    const alle = sections.find((s) => s.id === "5")!.fields;
    const sichtbar = stufenFelder(stufe("5"), d);
    // Baustein 5 führt Felder, die erst eine Auswahl nötig macht (etwa der Festbetrag bei
    // Festbetragsfinanzierung). Ohne die Auswahl dürfen sie nicht mitgefragt werden.
    expect(sichtbar.length).toBeLessThan(alle.length);
  });
});

describe("Stufen und Abschnitte passen zusammen", () => {
  // Ohne diese Prüfung fällt ein Tippfehler in `fieldIds` nirgends auf: `stufeGilt` fragt
  // dann sicherheitshalber, und die Stufe endet nie, weil ihr Feld nicht existiert.
  it.each(chatStages.map((s) => [s.sectionId, s] as const))(
    "Baustein %s fragt nur nach Feldern, die es gibt",
    (sectionId, s) => {
      const vorhanden = sections.find((x) => x.id === sectionId)!.fields.map((f) => f.id);
      for (const id of s.fieldIds) expect(vorhanden, id).toContain(id);
    },
  );

  it("erhebt den Empfängerkreis als Auswahl, nicht nur als Beschreibung", () => {
    expect(stufe("3").fieldIds).toContain("recipients");
  });
});

describe("nextChatStage", () => {
  it("überspringt eine Stufe, deren gefragte Felder schon bestätigt sind", () => {
    const d = entwurf();
    const erste = chatStages[0]!;
    d.sections[erste.sectionId] = {
      fields: Object.fromEntries(
        erste.fieldIds.map((id) => [
          id,
          {
            value: "x",
            status: "confirmed" as const,
            source: "user-chat" as const,
            confirmedByUser: true,
          },
        ]),
      ),
    };
    expect(nextChatStage(d)?.sectionId).not.toBe(erste.sectionId);
  });

  it("fragt eine übersprungene Stufe nicht erneut", () => {
    // Die Sackgasse aus dem Durchlauf vom 22.09.2026: der Empfängerkreis liess sich aus dem
    // Gespräch nicht füllen, also kam dieselbe Frage wieder und wieder. „Überspringen" war
    // folgenlos.
    const d = entwurf();
    const erste = chatStages[0]!;
    d.uebersprungeneStufen = [erste.sectionId];
    expect(nextChatStage(d)?.sectionId).not.toBe(erste.sectionId);
  });

  it("überspringen bestätigt nichts", () => {
    // Übersprungen ist nur die FRAGE. Die Pflichtangabe fehlt weiterhin, und die
    // Gesamtprüfung muss sie anmahnen — sonst verschwindet eine Lücke durch einen Klick.
    const d = entwurf();
    d.uebersprungeneStufen = ["3"];
    const felder = stufenFelder(stufe("3"), d).map((f) => f.id);
    expect(felder).toContain("recipients");
  });

  it("ist am Ende leer", () => {
    const d = entwurf();
    for (const s of chatStages)
      d.sections[s.sectionId] = {
        fields: Object.fromEntries(
          s.fieldIds.map((id) => [
            id,
            {
            value: "x",
            status: "confirmed" as const,
            source: "user-chat" as const,
            confirmedByUser: true,
          },
          ]),
        ),
      };
    expect(nextChatStage(d)).toBeNull();
  });
});

describe("naechsteFrage", () => {
  const bestaetigt = (d: RichtlinieDraft, sectionId: string, felder: Record<string, unknown>) => {
    d.sections[sectionId] = {
      fields: Object.fromEntries(
        Object.entries(felder).map(([id, value]) => [
          id,
          {
            value: value as never,
            status: "confirmed" as const,
            source: "user-chat" as const,
            confirmedByUser: true,
          },
        ]),
      ),
    };
  };

  it("stellt nur die Frage, wenn nichts vorweggenommen wurde", () => {
    expect(naechsteFrage(entwurf())).toBe(chatStages[0]!.question);
  });

  it("zeigt, was aus früheren Angaben schon übernommen wurde", () => {
    // Die Kritik aus dem Durchlauf: wer seine Förderidee am Stück erzählt, füllt mehrere
    // Bausteine — und die zugehörigen Fragen verschwanden wortlos. Das Gespräch sprang.
    const d = entwurf();
    bestaetigt(d, "0", { title: "Richtlinie Katzenkastration" });
    const text = naechsteFrage(d);
    expect(text).toContain("schon übernommen");
    expect(text).toContain("Richtlinie Katzenkastration");
    expect(text).toContain("ergänzen");
    expect(text).toContain(chatStages[1]!.question);
  });

  it("zeigt Auswahlwerte als Beschriftung, nicht als Kennung", () => {
    const d = entwurf();
    bestaetigt(d, "0", { title: "T" });
    bestaetigt(d, "1", { goal: "Z", purpose: "P" });
    bestaetigt(d, "2", { subject: "G" });
    bestaetigt(d, "3", { recipients: ["municipal"], recipientDetails: "Gemeinden" });
    const text = naechsteFrage(d);
    expect(text).toContain("Kommunen und kommunale Einrichtungen");
    expect(text).not.toContain("municipal");
  });

  it("sagt am Ende, dass die Erhebung durch ist", () => {
    const d = entwurf();
    for (const s of chatStages) d.uebersprungeneStufen = [
      ...(d.uebersprungeneStufen ?? []), s.sectionId,
    ];
    expect(naechsteFrage(d)).toContain("abgeschlossen");
  });
});

describe("feldwertAusVorschlag", () => {
  // Der Dienst antwortet in Text, das Formular rechnet in Zahlen und Listen. Ging der Wert
  // ungeprüft durch, stand im Fördersatz "90 Prozent" — und `pruefeBaustein5` verglich eine
  // Zeichenkette mit 80, ohne Fehler und ohne Befund.
  it("macht aus 90 Prozent die Zahl 90", () => {
    expect(feldwertAusVorschlag("90 Prozent", "number")).toBe(90);
  });

  it("lässt eine Zahl Zahl sein", () => {
    expect(feldwertAusVorschlag(90, "number")).toBe(90);
  });

  it("versteht deutsche Tausender- und Dezimaltrennung", () => {
    expect(feldwertAusVorschlag("1.500 Euro", "number")).toBe(1500);
    expect(feldwertAusVorschlag("2,5 %", "number")).toBe(2.5);
  });

  it("erfindet keine Zahl, wo keine steht", () => {
    expect(feldwertAusVorschlag("nach Bedarf", "number")).toBe("nach Bedarf");
  });

  it("macht aus einer Mehrfachauswahl eine Liste", () => {
    expect(feldwertAusVorschlag("municipal", "checkbox")).toEqual(["municipal"]);
    expect(feldwertAusVorschlag(["municipal", "private"], "checkbox")).toEqual([
      "municipal",
      "private",
    ]);
  });

  it("zerlegt eine Aufzählung in einer Zeile", () => {
    expect(feldwertAusVorschlag("municipal, private", "checkbox")).toEqual([
      "municipal",
      "private",
    ]);
    expect(feldwertAusVorschlag("municipal und private", "checkbox")).toEqual([
      "municipal",
      "private",
    ]);
  });

  it("gibt für nichts nichts zurück", () => {
    expect(feldwertAusVorschlag(null, "text")).toBeNull();
  });
});

describe("istWiederholung", () => {
  // Im Durchlauf vom 22.09.2026 zog sich der Abschnitt „Zuwendungsvoraussetzungen" den
  // Empfängerkreis, den Fördergegenstand und die Weiterleitungsregel aus dem Verlauf — alles
  // schon anderswo geregelt. Die Weiterleitungsregel stand danach im Text von Baustein 4
  // und fehlte in Baustein 3.
  const mit = (sectionId: string, fieldId: string, value: string) => {
    const d = entwurf();
    d.sections[sectionId] = {
      fields: {
        [fieldId]: {
          value,
          status: "confirmed",
          source: "user-chat",
          confirmedByUser: true,
        },
      },
    };
    return d;
  };

  const weiterleitung =
    "Eine Weiterleitung der Zuwendung an Dritte ist nicht zulässig und auch nicht in " +
    "Teilen gestattet.";

  it("erkennt eine Wiederholung aus einem anderen Abschnitt", () => {
    const d = mit("3", "forwardingRules", weiterleitung);
    expect(istWiederholung(weiterleitung, d, "4")).toBe(true);
  });

  it("erkennt sie auch umformuliert", () => {
    const d = mit("3", "forwardingRules", weiterleitung);
    const anders =
      "Eine Weiterleitung der Zuwendung an Dritte ist nicht zulässig, auch nicht in Teilen.";
    expect(istWiederholung(anders, d, "4")).toBe(true);
  });

  it("stört den eigenen Abschnitt nicht", () => {
    const d = mit("3", "forwardingRules", weiterleitung);
    expect(istWiederholung(weiterleitung, d, "3")).toBe(false);
  });

  it("lässt eine eigenständige Regelung stehen", () => {
    const d = mit("3", "forwardingRules", weiterleitung);
    const eigen =
      "Der Antragsteller muss seinen Sitz im Land Brandenburg haben und die Maßnahme " +
      "dort durchführen.";
    expect(istWiederholung(eigen, d, "4")).toBe(false);
  });

  it("greift nicht bei kurzen Werten", () => {
    const d = mit("3", "forwarding", "Nicht zulässig");
    expect(istWiederholung("Nicht zulässig", d, "4")).toBe(false);
  });

  it("vergleicht nur bestätigte Werte", () => {
    const d = entwurf();
    d.sections["3"] = {
      fields: {
        forwardingRules: {
          value: weiterleitung,
          status: "suggested",
          source: "ai-extracted",
          confirmedByUser: false,
        },
      },
    };
    expect(istWiederholung(weiterleitung, d, "4")).toBe(false);
  });

  it("lässt Zahlen und Listen unberührt", () => {
    const d = mit("3", "forwardingRules", weiterleitung);
    expect(istWiederholung(90, d, "5")).toBe(false);
    expect(istWiederholung(["municipal"], d, "5")).toBe(false);
  });
});

describe("istBelegSatz", () => {
  it("verwirft eine Gliederungsüberschrift", () => {
    expect(istBelegSatz("Nennung der Fördergegenstände")).toBe(false);
  });

  it("verwirft einen Tabellenrest", () => {
    expect(istBelegSatz("5.4, 1 = Bemessungsgrundlage: Ausgaben..")).toBe(false);
  });

  it("verwirft ein Satzfragment", () => {
    expect(istBelegSatz("nach Maßgabe dieser Richtlinie")).toBe(false);
  });

  it("nimmt einen ganzen Satz", () => {
    expect(
      istBelegSatz(
        "Das Land Brandenburg gewährt Zuwendungen zur Förderung von Vorhaben des " +
          "Tierschutzes nach Maßgabe dieser Richtlinie.",
      ),
    ).toBe(true);
  });

  it("nimmt einen langen Absatz auch ohne Schlusspunkt", () => {
    // Der Satzfilter schneidet mitunter mitten im Satz ab. Ein solcher Rest ist unschön,
    // aber er trägt eine Aussage — anders als eine Überschrift.
    expect(
      istBelegSatz(
        "Zuwendungsfähig sind Investitionskosten zur Umsetzung der Vorhaben, Kosten für " +
          "die Durchführung von Vergabeverfahren sowie Honorarkosten zur Umsetzung der " +
          "Vorhaben und Sachkosten für Öffentlichkeitsarbeit",
      ),
    ).toBe(true);
  });

  it("nimmt nichts, wo nichts ist", () => {
    expect(istBelegSatz(null)).toBe(false);
    expect(istBelegSatz("")).toBe(false);
  });
});

describe("feldLeer", () => {
  // `!wert` gab hier die falsche Antwort: eine leere Liste ist in JavaScript wahr. Wer bei
  // „Prüfberechtigte Stellen" alle Haken entfernte, hatte für die Statusanzeige weiterhin
  // einen Wert — der Abschnitt blieb auf „Vollständig" und mahnte gleichzeitig ein offenes
  // Feld an. Zwei widersprüchliche Meldungen aus derselben Ursache.
  it("die leere Liste ist leer", () => {
    expect(feldLeer([])).toBe(true);
    // Das Missverständnis dahinter: `[]` ist wahrheitswertig, `![]` also falsch.
  });

  it("nichts ist leer", () => {
    expect(feldLeer(null)).toBe(true);
    expect(feldLeer("")).toBe(true);
  });

  it("die Null ist eine Festlegung, keine Leere", () => {
    expect(feldLeer(0)).toBe(false);
  });

  it("ein abgewähltes Ja/Nein ist eine Festlegung", () => {
    expect(feldLeer(false)).toBe(false);
  });

  it("gefüllte Werte sind nicht leer", () => {
    expect(feldLeer("Text")).toBe(false);
    expect(feldLeer(["municipal"])).toBe(false);
    expect(feldLeer(90)).toBe(false);
  });
});

describe("schlussformel", () => {
  // Baustein 10 hat in der Musterrichtlinie keinen Satzrahmen — einen Regelfall hat er
  // trotzdem, er steht nur nicht in der Vorlage. Zusammengesetzt statt vorgeschlagen: eine
  // Minute Wartezeit gespart, und danebengreifen kann es nicht.
  const mit = (titel: string, von?: string): RichtlinieDraft => {
    const d = entwurf();
    d.sections["0"] = {
      fields: {
        title: { value: titel, status: "confirmed", source: "user-chat", confirmedByUser: true },
      },
    };
    if (von)
      d.sections["8"] = {
        fields: {
          validFrom: { value: von, status: "confirmed", source: "user-form", confirmedByUser: true },
        },
      };
    return d;
  };

  const titel =
    "Richtlinie des Ministeriums für Landwirtschaft, Umwelt und Verbraucherschutz über die " +
    "Gewährung von Zuwendungen zur Kastration freilebender Katzen";

  it("unterzeichnet wie die Landesrichtlinien: Name, Amt, Ressort (BF-21)", () => {
    const f = schlussformel(mit(
      `Richtlinie des Ministeriums für ${UNTERZEICHNUNG.ressort} über die Gewährung von Zuwendungen`,
      "2027-01-01"))!.split("\n");
    expect(f).toEqual([
      "Potsdam, den __________",
      UNTERZEICHNUNG.name,
      `${UNTERZEICHNUNG.amt} für`,
      UNTERZEICHNUNG.ressort,
      "des Landes Brandenburg",
    ]);
  });

  it("Gegenprobe: kein „Im Auftrag“, das kommt im Korpus nicht vor", () => {
    expect(schlussformel(mit(titel))).not.toContain("Im Auftrag");
  });

  it("Gegenprobe: „des Landes Brandenburg“ aus dem Titel steht nur einmal da", () => {
    const f = schlussformel(mit(
      "Richtlinie des Ministeriums für Umwelt des Landes Brandenburg über Tests"))!;
    expect(f.match(/des Landes Brandenburg/g)).toHaveLength(1);
    expect(f).toContain("\nUmwelt\n");
  });

  it("trägt kein Datum ein, auch wenn das Inkrafttreten feststeht", () => {
    // Ausfertigung und Inkrafttreten sind zwei Daten. Die Schlussformel trägt den Tag der
    // Unterschrift; der steht beim Entwerfen noch nicht fest. Am 24.09.2026 stand hier
    // „Potsdam, den 1. Januar 2027" — das Inkrafttretensdatum aus Baustein 8.
    const f = schlussformel(mit(titel, "2027-01-01"))!;
    expect(f).toContain("Potsdam, den");
    expect(f).not.toContain("2027");
  });

  it("schneidet den Namen vor der Formel ab", () => {
    // „… über die Gewährung von Zuwendungen …" gehört nicht zum Behördennamen.
    expect(schlussformel(mit(titel, "2027-01-01"))).not.toContain("Gewährung");
  });

  it("ohne Inkrafttreten bleibt das Datum offen", () => {
    const f = schlussformel(mit(titel))!;
    expect(f).toContain("Potsdam, den");
    expect(f).not.toMatch(/\d{4}/);
  });

  it("ohne erkennbares Ministerium lieber nichts", () => {
    // Die Unterschriftszeile einer Richtlinie ist der letzte Ort für eine Vermutung.
    expect(schlussformel(mit("Richtlinie zur Förderung von Tierheimen"))).toBeNull();
  });
});

describe("freigabeGueltig", () => {
  /**
   * Die Schranke aus dem Prozessmodell: „Richtlinienprüfung durch Verantwortlichen" →
   * „Prüfung und Anpassung der Eingaben" → „Freigabe zur Richtlinienerstellung". Sie steht
   * dort VOR dem Ausformulieren.
   *
   * Ohne sie formulierte das Werkzeug los, sobald Angaben bestätigt waren — und ein fertiger
   * Richtlinientext sieht amtlich aus, auch wenn ihn niemand gegengelesen hat.
   */
  it("ohne Freigabe gilt nichts", () => {
    expect(freigabeGueltig(entwurf())).toBe(false);
  });

  it("die Freigabe gilt für ihren Stand", () => {
    const d = entwurf();
    d.version = 12;
    d.freigabe = { person: "Dr. Beispiel", am: "2026-09-24T10:00:00Z", version: 12 };
    expect(freigabeGueltig(d)).toBe(true);
  });

  it("und verfällt bei der nächsten Änderung", () => {
    // Sonst gälte eine Unterschrift für Angaben, die nach ihr geändert wurden — derselbe
    // Gedanke wie bei `textVeraltet`.
    const d = entwurf();
    d.version = 13;
    d.freigabe = { person: "Dr. Beispiel", am: "2026-09-24T10:00:00Z", version: 12 };
    expect(freigabeGueltig(d)).toBe(false);
  });
});

/**
 * Womit gesucht wird, wenn es keine frische Eingabe gibt.
 *
 * Der Knopf „Vorschlag holen" im Formular hatte keine, also ging bis zum 06.10.2026 der
 * ganze Chatverlauf als Suchanfrage an den Index. Daher kam im Durchlauf vom 24.09.2026 der
 * Richtlinien-Titel als Deckung für die Bewilligungsbehörde: er stand im Verlauf und war das
 * Ähnlichste, was die Suche zu „Ministerium" fand.
 */
describe("suchtextFuer", () => {
  const mitFeldern = (
    nr: SectionId,
    felder: Record<string, { value: FieldValue["value"]; confirmedByUser: boolean }>,
  ): RichtlinieDraft => {
    const d = entwurf();
    d.sections[nr] = {
      fields: Object.fromEntries(
        Object.entries(felder).map(([id, f]) => [
          id,
          { value: f.value, status: "confirmed", source: "user-form", confirmedByUser: f.confirmedByUser },
        ]),
      ),
    };
    return d;
  };

  it("nennt die bestätigten Werte mit ihrer Beschriftung", () => {
    const d = mitFeldern("7", {
      authority: { value: "LELF", confirmedByUser: true },
      payment: { value: "refund", confirmedByUser: true },
    });
    const raus = suchtextFuer(d, "7");
    expect(raus).toContain("LELF");
    // Die Beschriftung gehört dazu: der Wert allein („refund") sagt der Suche nichts.
    expect(raus).toContain("Bewilligungsbehörde");
    expect(raus).toContain("Erstattungsprinzip");
  });

  it("übergeht unbestätigte WERTE, nennt aber ihr Feld", () => {
    // Ein Vorschlag, den niemand angenommen hat, darf die Suche nicht lenken — sonst sucht
    // das Werkzeug nach dem, was es selbst geraten hat. Die Beschriftung gehört trotzdem
    // hinein: nach diesem Feld wird ja gerade gefragt.
    const d = mitFeldern("7", { authority: { value: "LELF", confirmedByUser: false } });
    const raus = suchtextFuer(d, "7");
    expect(raus).not.toContain("LELF");
    expect(raus).toContain("Bewilligungsbehörde");
  });

  it("fragt bei einem frischen Abschnitt nach seinen Feldern", () => {
    // Kein Wert, aber eine Frage: die Beschriftungen sagen der Suche, worum es geht. Die
    // Themen des Abschnitts kommen im Dienst ohnehin dazu (ABSCHNITT_THEMEN in anfrage.py).
    const raus = suchtextFuer(entwurf(), "7");
    expect(raus).toContain("Bewilligungsbehörde");
    expect(raus).toContain("Vorzeitiger Vorhabenbeginn");
  });

  it("stellt die gefragten Felder voran", () => {
    // Die Reihenfolge trägt: das Gesuchte ist die Frage, die bestätigten Werte sind nur der
    // Zusammenhang. In Abschnitt 5 fehlte zuletzt allein die Kumulierungsregel — und genau
    // dieses Wort erreichte die Suche nicht.
    const d = mitFeldern("5", { fundingRate: { value: 90, confirmedByUser: true } });
    const raus = suchtextFuer(d, "5", [
      { id: "cumulation", label: "Kumulierung mit anderen Fördermitteln" },
    ]);
    expect(raus.indexOf("Kumulierung")).toBeLessThan(raus.indexOf("Fördersatz"));
  });

  it("nimmt nur den gefragten Abschnitt, nicht die Nachbarn", () => {
    // Der Kern des Fehlers: der Titel aus Baustein 0 hat in einer Suche zu Baustein 7
    // nichts verloren.
    const d = mitFeldern("7", { authority: { value: "LELF", confirmedByUser: true } });
    d.sections["0"] = {
      fields: {
        title: {
          value: "Richtlinie des Ministeriums für Landwirtschaft über die Gewährung",
          status: "confirmed", source: "user-chat", confirmedByUser: true,
        },
      },
    };
    expect(suchtextFuer(d, "7")).not.toContain("Ministeriums");
  });
});

describe("#17 Fund 6: erste Nachricht nach dem Laden", () => {
  it("nennt nur die Frage, ohne Rückschau, die sonst später doppelt käme", () => {
    const d = entwurf();
    d.sections["0"] = { fields: { title: { value: "T", status: "confirmed", source: "user-form",
                                           confirmedByUser: true } } };
    d.sections["1"] = { fields: {
      goal: { value: "Z", status: "confirmed", source: "user-form", confirmedByUser: true },
      purpose: { value: "P", status: "confirmed", source: "user-form", confirmedByUser: true } } };
    expect(ersteFrage(d)).not.toContain("übernommen");
    expect(ersteFrage(d)).toBe(nextChatStage(d)!.question);
  });
});

describe("#17 Fund 11: Unterschrift nur beim passenden Ministerium", () => {
  const mitTitel = (t: string): RichtlinieDraft => {
    const d = entwurf();
    d.sections["0"] = { fields: { title: { value: t, status: "confirmed", source: "user-chat",
                                           confirmedByUser: true } } };
    return d;
  };
  it("lässt den Namen offen, wenn ein anderes Ministerium im Titel steht", () => {
    const f = schlussformel(mitTitel("Richtlinie des Ministeriums für Bildung über Tests"))!;
    expect(f).not.toContain(UNTERZEICHNUNG.name);
    expect(f).toContain("für\nBildung");
  });
  it("Gegenprobe: beim hinterlegten Ressort steht der Name", () => {
    const f = schlussformel(mitTitel(
      `Richtlinie des Ministeriums für ${UNTERZEICHNUNG.ressort} über Tests`))!;
    expect(f).toContain(UNTERZEICHNUNG.name);
  });
});
