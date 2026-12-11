import Fastify from "fastify";
import cors from "@fastify/cors";
import { randomUUID } from "node:crypto";
import { readFile, writeFile, mkdir, appendFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { Document, Packer, Paragraph, HeadingLevel } from "docx";
import {
  abfrageartFuer,
  gliedern,
  nebenbestimmungenFuer,
  draftSchema,
  rueckmeldungSchema,
  RUECKMELDUNG_MAX_ZEICHEN,
  bestaetigteWerte,
  emptySections,
  feldLeer,
  chatStages,
  fieldVisible,
  feldwertAusVorschlag,
  feldwertText,
  gleicherFeldwert,
  widerspruechlicheFelder,
  suchtextFuer,
  suchkontextFuer,
  freigabeGueltig,
  naechsteFrageMelden,
  kanonischerWert,
  nextChatStage,
  istBelegSatz,
  istWiederholung,
  empfaengerWiederholungKuerzen,
  vergleichsthema,
  pruefungenAnwenden,
  schlussformel,
  stufeGilt,
  stufenFelder,
  textVeraltet,
  sections,
  validateDraft,
  VORSCHLAGSFELDER,
  type ChatReply,
  type FieldDefinition,
  type SectionId,
  type FieldProposal,
  type FieldValue,
  type RichtlinienAbschnitt,
  type RichtlinieDraft,
  type Rueckmeldung,
} from "@richtlinie/shared";

// maxParamLength: Fastify kappt Routenparameter sonst bei 100 Zeichen und antwortet 404, bevor
// die Route läuft. Dateinamen mit Umlauten sind kodiert schnell länger (/api/dokument/:datei).
const app = Fastify({ logger: true, bodyLimit: 200_000, maxParamLength: 1_000 });
await app.register(cors, { origin: true });
// Wo die Entwürfe liegen. Über `DRAFTS_FILE` umlenkbar, und das ist kein Komfort:
// `persist()` SCHREIBT hierhin. Ohne die Umlenkung arbeitete jeder Test auf dem echten
// Bestand der Bearbeiterin und hinterließe dort seine Testentwürfe.
const dataPath = resolve(process.cwd(), process.env.DRAFTS_FILE ?? "data/drafts.json");
const ownerId = "prototype-user";
let drafts: RichtlinieDraft[] = [];
try {
  drafts = draftSchema
    .array()
    .parse(JSON.parse(await readFile(dataPath, "utf8")));
  drafts = drafts.map((draft) => ({
    ...draft,
    validation: validateDraft(draft),
  }));
} catch {
  drafts = [];
}
/**
 * Rückmeldungen: eine Zeile JSON je Eintrag, nur angehängt.
 *
 * Neben `drafts.json` im Datenordner — im Cluster liegt der auf dauerhaftem Speicher, sonst
 * auf der Platte der Entwicklerin. Nicht im Repo (siehe .gitignore): Entwurfstexte.
 *
 * Die Schreibvorgänge laufen nacheinander über diese Kette. Ohne sie könnten zwei gleichzeitig
 * eintreffende Rückmeldungen ihre Zeilen ineinanderschieben, und die Datei wäre nicht mehr
 * zeilenweise lesbar.
 */
const feedbackPath = resolve(
  process.cwd(), process.env.FEEDBACK_FILE ?? "data/feedback.jsonl");
let schreibkette: Promise<unknown> = Promise.resolve();

function rueckmeldungSchreiben(eintrag: Rueckmeldung) {
  schreibkette = schreibkette.then(async () => {
    await mkdir(dirname(feedbackPath), { recursive: true });
    await appendFile(feedbackPath, JSON.stringify(eintrag) + "\n", "utf8");
  });
  return schreibkette;
}

async function persist() {
  await mkdir(dirname(dataPath), { recursive: true });
  await writeFile(dataPath, JSON.stringify(drafts, null, 2));
}
function get(id: string) {
  const d = drafts.find((x) => x.id === id && x.ownerId === ownerId);
  if (!d)
    throw Object.assign(new Error("Entwurf nicht gefunden"), {
      statusCode: 404,
    });
  return d;
}
function touch(d: RichtlinieDraft) {
  d.updatedAt = new Date().toISOString();
  d.version++;
  d.validation = validateDraft(d);
  // Die fachlichen Prüfungen schreiben mit: Einträge fürs MdFE-Anschreiben und
  // Überarbeitungsanforderungen an andere Bausteine. Mehrfach anwendbar — ein Lauf bei
  // unverändertem Entwurf fügt nichts hinzu und verliert nichts.
  const gepruft = pruefungenAnwenden(d);
  d.sections = gepruft.sections;
  d.vermerk = gepruft.vermerk;
  void persist();
}

/**
 * Ein hochgeladener Entwurf kommt als roher Inhalt, nicht als JSON.
 *
 * Fastify kennt von sich aus nur JSON und Text; ohne diesen Leser bekäme die Route einen
 * Fehler statt der Datei. Weitergereicht wird der Puffer unverändert — diese Seite liest
 * nicht in das Dokument hinein, das tut der Prüfdienst.
 */
for (const art of [
  "application/pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  "application/octet-stream",
])
  app.addContentTypeParser(art, { parseAs: "buffer" }, (_req, body, done) =>
    done(null, body),
  );

app.get("/api/health", async () => ({ ok: true, mode: "prototype" }));

/**
 * Zustand von Suchindex und Musterbausteinen, als fertige Sätze für die Oberfläche (#7, BF-28).
 *
 * Ein fehlender Index fällt sonst nicht auf und sieht aus wie schlechte Vorschläge. Die Sätze
 * entstehen hier und nicht in der Oberfläche, damit sie an einer Stelle geprüft werden. Leer
 * heißt: alles in Ordnung. Fehlende GAK-Musterbausteine stehen getrennt: Sie betreffen nur
 * GAK-Entwürfe, und ein Hinweis, der überall dauerhaft steht, wird überlesen.
 */
type DienstStatus = {
  suchindex?: { sammlung?: string; stuecke?: number | null; zustand?: string };
  musterbausteine?: { land?: boolean; gak?: boolean };
};
const MELDEN = " Bitte das Entwicklungsteam informieren.";
export function dienstProbleme(s: DienstStatus | null, httpStatus?: number): string[] {
  if (httpStatus)
    return [`Die fachliche Zuarbeit antwortet nicht wie erwartet (HTTP ${httpStatus}). ` +
      "Vorschläge und Fundstellen können fehlen." + MELDEN];
  if (!s)
    return ["Die fachliche Zuarbeit ist nicht erreichbar. Vorschläge und Fundstellen fehlen, " +
      "bis sie wieder läuft." + MELDEN];
  const p: string[] = [];
  const sammlung = s.suchindex?.sammlung ?? "unbekannt";
  switch (s.suchindex?.zustand) {
    case "nicht_erreichbar":
      p.push("Der Suchindex ist nicht erreichbar. Vorschläge kommen ohne Fundstellen." + MELDEN);
      break;
    case "fehlt":
      p.push(`Der Suchindex fehlt (Sammlung ${sammlung}). Vorschläge kommen ohne Fundstellen.` + MELDEN);
      break;
    case "leer":
      p.push(`Der Suchindex ist leer (Sammlung ${sammlung}). Vorschläge kommen ohne Fundstellen.` + MELDEN);
      break;
  }
  if (s.musterbausteine?.land === false)
    p.push("Die Musterbausteine fehlen. Vorschläge kommen ohne Satzrahmen der Musterrichtlinie." + MELDEN);
  return p;
}

export function gakProbleme(s: DienstStatus | null): string[] {
  return s?.musterbausteine?.gak === false
    ? ["Die GAK-Musterbausteine fehlen. Bei GAK-Richtlinien kommen Vorschläge ohne Satzrahmen." + MELDEN]
    : [];
}

app.get("/api/status", async () => {
  let s: DienstStatus | null = null;
  let httpStatus: number | undefined;
  try {
    // Deutlich über der Summe der Zeitlimits im Dienst (Qdrant 2 s je Aufruf), damit ein
    // hängender Index nicht als ausgefallener Dienst gemeldet wird.
    const res = await fetch(`${VORSCHLAG_URL}/status`, { signal: AbortSignal.timeout(8_000) });
    if (!res.ok) httpStatus = res.status;
    else {
      // Status 200 ohne verwertbares JSON (Fehlseite eines Proxys): Der Dienst ist erreichbar,
      // antwortet aber falsch — nicht „nicht erreichbar“.
      s = (await res.json().catch(() => null)) as DienstStatus | null;
      if (!s || typeof s !== "object") httpStatus = res.status;
    }
  } catch {
    // Nicht erreichbar ist selbst die Auskunft: `dienstProbleme(null)` sagt es.
  }
  return { probleme: dienstProbleme(s, httpStatus), gakProbleme: gakProbleme(s) };
});

// Quelldokument für die Vorschau. Nur Weiterleitung: Register und Datenordner prüft der
// Vorschlagsdienst. Der Name wird neu kodiert, damit `../` als Dateiname dort ankommt und an
// der Registerprüfung scheitert, statt die Adresse zu verändern.
app.get("/api/dokument/:datei", async (req, reply) => {
  const { datei } = req.params as { datei: string };
  // Antworten landen in einem iframe: Ein Fehler als Text bleibt sichtbar, JSON oder eine
  // leere Antwort sähe aus wie ein Dokument, das nicht lädt.
  const fehler = (code: number, text: string) =>
    reply.code(code).header("content-type", "text/plain; charset=utf-8").send(text);
  const vorn = `„${datei}“ lässt sich nicht öffnen.`;
  // Eine Zeitüberschreitung heißt nicht, dass der Dienst fehlt: Er kann laufen und nur langsam
  // sein. Beide Fälle getrennt benennen, sonst sucht man an der falschen Stelle.
  const abbruch = (e: unknown) =>
    (e as Error)?.name === "TimeoutError"
      ? fehler(504, `${vorn} Der Vorschlagsdienst hat nicht rechtzeitig geantwortet.`)
      : fehler(502, `${vorn} Der Vorschlagsdienst ist nicht erreichbar.`);
  let res: Response;
  try {
    res = await fetch(`${VORSCHLAG_URL}/dokument/${encodeURIComponent(datei)}`, {
      signal: AbortSignal.timeout(30_000),
    });
  } catch (e) {
    return abbruch(e);
  }
  if (!res.ok) {
    const b = (await res.json().catch(() => null)) as { detail?: string } | null;
    // „Not Found“ kommt vom Router des Dienstes, nicht aus seinen Schranken.
    const grund = !b?.detail ? `HTTP ${res.status}` : b.detail === "Not Found" ? "Nicht gefunden." : b.detail;
    return fehler(res.status, `${vorn} ${grund}`);
  }
  // Auch der Rumpf kann abbrechen (Zeitgrenze mitten in einem großen PDF); sonst landete das im
  // allgemeinen Fehler-Handler und das iframe zeigte JSON.
  let inhalt: Buffer;
  try {
    inhalt = Buffer.from(await res.arrayBuffer());
  } catch (e) {
    // Der Dienst war erreichbar; abgebrochen ist die Übertragung. Eine Zeitgrenze bleibt 504.
    return (e as Error)?.name === "TimeoutError"
      ? fehler(504, `${vorn} Der Vorschlagsdienst hat nicht rechtzeitig geantwortet.`)
      : fehler(502, `${vorn} Die Übertragung brach ab.`);
  }
  const art = res.headers.get("content-type") ?? "application/octet-stream";
  // Word-Dateien kommen als HTML und laufen im iframe auf dem Ursprung der Anwendung. Die
  // Sperren setzt schon der Vorschlagsdienst; hier noch einmal, damit sie nicht an einem
  // vergessenen Header hängen. Nicht bei PDF: `sandbox` hielte Chrome vom Anzeigen ab.
  if (art.startsWith("text/html")) {
    reply
      .header("content-security-policy", HTML_SCHUTZ)
      .header("x-content-type-options", "nosniff");
  }
  // Gespeichert wird, was ankommt: Eine als HTML gelieferte Word-Datei heißt .html.
  const name = art.startsWith("text/html") ? datei.replace(/\.docx$/i, ".html") : datei;
  return reply
    .header("content-type", art)
    .header("content-disposition", contentDisposition(name, "inline"))
    .send(inhalt);
});
const HTML_SCHUTZ =
  "default-src 'none'; style-src 'unsafe-inline'; img-src data:; " +
  "base-uri 'none'; form-action 'none'; sandbox";
app.get("/api/session", async () => ({
  user: {
    id: ownerId,
    name: "Dr. Alex Beispiel",
    roles: ["Fachbereich", "Haushalt", "Recht"],
  },
  auth: "prototype-oidc",
}));
app.get("/api/drafts", async () => drafts.filter((d) => d.ownerId === ownerId));
app.post("/api/drafts", async (req, reply) => {
  const body = req.body as Partial<RichtlinieDraft> & {
    profile?: RichtlinieDraft["profile"];
  };
  const now = new Date().toISOString();
  const draft: RichtlinieDraft = {
    id: randomUUID(),
    ownerId,
    title: "Neue Förderrichtlinie",
    profile: body.profile ?? {
      jurisdiction: "land",
      gak: false,
      stateAid: true,
      fundingType: "project",
    },
    sections: emptySections(),
    validation: { valid: false, issues: [] },
    status: "draft",
    version: 1,
    createdAt: now,
    updatedAt: now,
  };
  draft.validation = validateDraft(draft);
  drafts.unshift(draft);
  await persist();
  return reply.code(201).send(draft);
});
app.get("/api/drafts/:id", async (req) =>
  get((req.params as { id: string }).id),
);
app.patch("/api/drafts/:id", async (req) => {
  const d = get((req.params as { id: string }).id);
  const body = req.body as Partial<RichtlinieDraft> & {
    expectedVersion?: number;
  };
  if (body.expectedVersion && body.expectedVersion !== d.version)
    throw Object.assign(
      new Error(
        "Der Entwurf wurde zwischenzeitlich geändert. Bitte laden Sie neu.",
      ),
      { statusCode: 409 },
    );
  if (body.title !== undefined) d.title = body.title;
  if (body.profile) d.profile = body.profile;
  if (body.sections) d.sections = { ...d.sections, ...body.sections };
  // Ein im Formular bestätigter Titel ist der Name des Entwurfs, wie beim Chat (BF-20).
  const titel = d.sections["0"]?.fields["title"];
  if (body.sections?.["0"] && titel?.confirmedByUser && !feldLeer(titel.value ?? null))
    d.title = String(titel.value);
  if (body.status) d.status = body.status;
  touch(d);
  return d;
});
/**
 * Die ähnlichsten Richtlinien des Bestands als Vorbild anbieten (BF-14, R-039).
 *
 * Das Werkzeug schlägt vor, die Bearbeiterin wählt. Gesucht wird mit dem bestätigten Thema
 * (`vergleichsthema`); ohne Thema gibt es nichts zu vergleichen, und das wird gesagt.
 */
app.get("/api/drafts/:id/vergleichsrichtlinie", async (req) => {
  const d = get((req.params as { id: string }).id);
  const gewaehlt = d.vergleichsrichtlinie ?? null;
  const thema = vergleichsthema(d);
  if (!thema)
    return { kandidaten: [], gewaehlt,
             grund: "Erst wenn Titel, Ziel, Zweck oder Gegenstand bestätigt sind, lässt sich vergleichen." };
  try {
    const res = await fetch(`${VORSCHLAG_URL}/aehnliche_richtlinien`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ thema, foerderprofil: { gak: d.profile.gak, stateAid: d.profile.stateAid } }),
      signal: AbortSignal.timeout(60_000),
    });
    if (!res.ok) throw new Error(`Vorschlagsdienst: HTTP ${res.status}`);
    return { kandidaten: await res.json(), gewaehlt };
  } catch (e) {
    throw Object.assign(
      new Error("Die Suche nach ähnlichen Richtlinien ist derzeit nicht erreichbar. " +
        `(${e instanceof Error ? e.message : String(e)})`),
      { statusCode: 502 },
    );
  }
});

/**
 * Vorbild wählen oder abwählen. Ohne `touch`: Die Wahl ändert keine Angabe, eine Freigabe
 * bleibt gültig. Geprüft wird nur die Form — welche Datei wirkt, entscheidet der Dienst
 * (nur Richtlinien aus dem Register).
 */
app.put("/api/drafts/:id/vergleichsrichtlinie", async (req) => {
  const d = get((req.params as { id: string }).id);
  const body = (req.body ?? {}) as { datei?: unknown; kurzname?: unknown };
  if (body.datei === null) {
    d.vergleichsrichtlinie = null;
  } else if (typeof body.datei === "string" && body.datei.trim()) {
    d.vergleichsrichtlinie = {
      datei: body.datei.trim(),
      kurzname: typeof body.kurzname === "string" && body.kurzname.trim() ? body.kurzname.trim() : body.datei.trim(),
    };
  } else {
    throw Object.assign(new Error("Bitte eine Richtlinie wählen oder die Wahl aufheben."),
                        { statusCode: 400 });
  }
  await persist();
  return d;
});

/**
 * Einen Entwurf löschen.
 *
 * Ohne Löschen bliebe alles, was einmal angelegt war, für immer in der Übersicht.
 * Beim Durchtesten entsteht mit jeder Runde ein neuer, und alte tragen Werte aus einem
 * früheren Stand — die Liste wird unbrauchbar, und niemand kann aufräumen.
 *
 * Endgültig, ohne Papierkorb: der Zustand liegt in einer Datei, ein zweiter Stand dafür wäre
 * mehr Maschinerie als der Prototyp trägt. Die Rückfrage steht deshalb in der Oberfläche.
 */
app.delete("/api/drafts/:id", async (req, reply) => {
  const d = get((req.params as { id: string }).id);
  drafts = drafts.filter((x) => x.id !== d.id);
  await persist();
  return reply.code(204).send();
});

/**
 * Eine Rückmeldung entgegennehmen.
 *
 * Zeit, Programmstand und Entwurfsversion setzt der Server — sie sollen nicht aus dem Browser
 * kommen. Alles Übrige beschreibt, worauf sich die Rückmeldung bezieht, und steht im Schema.
 *
 * Ein Schreibfehler beendet die Anfrage NICHT mit einem Fehler des Entwurfs, sondern wird
 * zurückgemeldet: `gespeichert: false`. Die Oberfläche sagt es dann, statt die Rückmeldung
 * still zu verschlucken — wer glaubt, sie sei angekommen, notiert sie sich nicht anders.
 */
app.post("/api/drafts/:id/rueckmeldung", async (req) => {
  const d = get((req.params as { id: string }).id);
  const gepruft = rueckmeldungSchema.safeParse({
    ...(req.body as object),
    zeit: new Date().toISOString(),
    commit: process.env.GIT_COMMIT,
    entwurf: d.id,
    version: d.version,
  });
  if (!gepruft.success)
    throw Object.assign(
      new Error(
        "Die Rückmeldung ist unvollständig oder zu lang. Freitexte dürfen höchstens " +
        `${RUECKMELDUNG_MAX_ZEICHEN} Zeichen haben.`),
      { statusCode: 400 },
    );
  try {
    await rueckmeldungSchreiben(gepruft.data);
    return { gespeichert: true };
  } catch (e) {
    req.log.error({ err: e }, "Rückmeldung konnte nicht geschrieben werden");
    return { gespeichert: false, grund: e instanceof Error ? e.message : String(e) };
  }
});

/**
 * Die gesammelten Rückmeldungen auslesen.
 *
 * Bewusst ohne Knopf in der Oberfläche: Die Datei trägt Entwurfstexte und Freitexte anderer
 * Testender, und die App kennt keine Rollen. Wer die Adresse kennt, holt sie sich; die
 * Anmeldung davor begrenzt den Kreis.
 */
app.get("/api/rueckmeldungen", async (_req, reply) => {
  try {
    const inhalt = await readFile(feedbackPath, "utf8");
    return reply.type("application/x-ndjson").send(inhalt);
  } catch {
    return reply.type("application/x-ndjson").send("");
  }
});

app.post("/api/drafts/:id/validate", async (req) => {
  const d = get((req.params as { id: string }).id);
  d.validation = validateDraft(d);
  return d.validation;
});

/**
 * Prüfvermerk: Begründung einholen und bestätigen.
 *
 * Die BPMN kennt dafür die Aufgabe „Fachliche Begründung beim Nutzer einholen". Zwei
 * Schritte, bewusst getrennt: das Fachreferat begründet, jemand anderes bestätigt. In einem
 * Anschreiben ans MdFE steht am Ende die Unterschrift einer Person, nicht die einer
 * Maschine — ein Vermerk, den niemand gegengelesen hat, ist keine Freigabe.
 */
function vermerkEintrag(d: RichtlinieDraft, eintragId: string) {
  const eintrag = (d.vermerk ?? []).find((v) => v.id === eintragId);
  if (!eintrag)
    throw Object.assign(new Error("Vermerkseintrag nicht gefunden"), { statusCode: 404 });
  if (eintrag.status === "gegenstandslos")
    throw Object.assign(
      new Error(
        "Dieser Eintrag ist gegenstandslos: die Regel greift nicht mehr, weil der " +
        "auslösende Wert geändert wurde. Eine Begründung wird nicht mehr gebraucht.",
      ),
      { statusCode: 409 },
    );
  return eintrag;
}

app.post("/api/drafts/:id/vermerk/:eintragId/begruendung", async (req) => {
  const d = get((req.params as { id: string }).id);
  const eintrag = vermerkEintrag(d, (req.params as { eintragId: string }).eintragId);
  const { begruendung } = req.body as { begruendung?: string };
  if (!begruendung?.trim())
    throw Object.assign(new Error("Bitte geben Sie eine Begründung ein."), {
      statusCode: 400,
    });
  eintrag.begruendung = begruendung.trim();
  eintrag.status = "beantwortet";
  touch(d);
  return eintrag;
});

/**
 * Wie frühere Richtlinien dieselbe Abweichung begründet haben.
 *
 * Das Prozessmodell führt dafür „Vorformulierte Begründung abfragen". Gemeint ist NICHT,
 * dass das Werkzeug die Begründung schreibt — unter einem Anschreiben ans MdFE steht die
 * Unterschrift einer Person. Gemeint ist, dass es zeigt, wie andere es gemacht haben.
 *
 * Deshalb kommt kein Modell zum Einsatz: gesucht wird, und was gefunden wird, geht
 * unverändert und mit Fundstelle zurück. Eine erzeugte Begründung läse sich fertig und würde
 * durchgewunken; eine fremde mit Quellenangabe daneben lädt zum Vergleichen ein.
 */
app.post("/api/drafts/:id/vermerk/:eintragId/vorbilder", async (req) => {
  const d = get((req.params as { id: string }).id);
  const eintrag = vermerkEintrag(d, (req.params as { eintragId: string }).eintragId);
  try {
    const res = await fetch(`${VORSCHLAG_URL}/begruendung`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        regel: eintrag.regel,
        rechtsstelle: eintrag.rechtsstelle ?? null,
        wert: eintrag.beurteilung ?? null,
      }),
      signal: AbortSignal.timeout(120_000),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return { vorbilder: await res.json() };
  } catch (e) {
    throw Object.assign(
      new Error(
        "Die Suche nach Vorbildern ist derzeit nicht erreichbar. Sie können die Begründung " +
          `selbst schreiben. (${e instanceof Error ? e.message : String(e)})`,
      ),
      { statusCode: 502 },
    );
  }
});

app.post("/api/drafts/:id/vermerk/:eintragId/bestaetigen", async (req) => {
  const d = get((req.params as { id: string }).id);
  const eintrag = vermerkEintrag(d, (req.params as { eintragId: string }).eintragId);
  if (!eintrag.begruendung?.trim())
    throw Object.assign(
      new Error("Ohne Begründung gibt es nichts zu bestätigen."),
      { statusCode: 409 },
    );
  eintrag.status = "bestaetigt";
  touch(d);
  return eintrag;
});

/**
 * Die offenen Punkte des Anschreibens ans MdFE.
 *
 * Solange hier etwas offen oder unbestätigt ist, fehlt dem Anschreiben eine Begründung —
 * und ohne die ist die Richtlinie nicht einreichungsreif. Deshalb eine eigene Sicht darauf
 * und nicht nur ein Feld im Entwurf.
 */
app.get("/api/drafts/:id/vermerk", async (req) => {
  const d = get((req.params as { id: string }).id);
  const alle = d.vermerk ?? [];
  const offen = alle.filter((v) => v.status === "offen");
  const unbestaetigt = alle.filter((v) => v.status === "beantwortet");
  return {
    eintraege: alle,
    offen: offen.length,
    unbestaetigt: unbestaetigt.length,
    vollstaendig: offen.length === 0 && unbestaetigt.length === 0,
  };
});

/**
 * Feldvorschläge vom Python-Dienst holen.
 *
 * Arbeitsteilung: diese Seite kennt Entwurf, Chat-Stufe und Felddefinitionen und schickt sie
 * mit; der Dienst kennt Korpus, Musterbausteine und Modell. Die Felddefinitionen werden
 * bewusst mitgeschickt statt dort nachgebaut — sonst gäbe es zwei Quellen, die auseinander
 * driften können, ohne dass es auffällt.
 *
 * Fällt der Dienst aus, gibt es KEINEN Ersatzvorschlag: lieber keine Zuarbeit als eine
 * erfundene. Die Nachricht sagt das der Nutzerin.
 */
const VORSCHLAG_URL = process.env.VORSCHLAG_URL ?? "http://127.0.0.1:8000";

/** Eine Stelle, die die Suche geliefert hat — mit Datei und Seite zum Aufschlagen. */
export type Fundstelle = {
  text: string;
  datei: string | null;
  seite: number | null;
  feld?: string | null;
  feld_label?: string | null;
  zitat?: string | null;
};

type DienstVorschlag = {
  feld: string; label: string;
  wert: string | number | boolean | string[] | null;
  status: string | null;
  fundstelle: string | null; belegzitat: string | null; deckung: string | null;
  musterbaustein: string | null; begruendung: string | null; konfidenz: number | null;
  quelle?: "eingabe" | "musterbaustein" | "unklar" | null;
  belegdatei: string | null; belegseite: number | null;
};

/**
 * Die Felder, über die der Dienst den Entwurf mit den Korpusrichtlinien abgleicht.
 *
 * Nur Felder, bei denen beide Seiten dasselbe meinen und deren Wert eine RANDBEDINGUNG ist:
 * Wer anteilig als Zuschuss an Kommunen fördert, lernt von einer Richtlinie, die das auch
 * tut, und nicht von einer mit Festbetrag an Einzelunternehmen. Fördersatz und Höchstbetrag
 * stehen bewusst nicht dabei — nach denen wird gesucht, an ihnen wird nicht abgeglichen.
 */
const PROFILFELDER = [
  "legalBasis",
  "financingType",
  "financingForm",
  "recipients",
  "payment",
  "eligibleBasis",
] as const;

async function holeVorschlaege(
  sectionId: string,
  eingabe: string,
  felder: { id: string; label: string; kind: string; options?: { value: string; label: string }[] }[],
  // Die übrigen Felder desselben Abschnitts, die in der ANDEREN Anfrage gefüllt werden.
  // Ohne sie schrieb ein Freitextfeld hin, was ein Auswahlfeld daneben schon aufnimmt —
  // die beiden Anfragen wussten nichts voneinander.
  nachbarfelder: { id: string; label: string }[] = [],
  // Darf ein ungedecktes Feld aus dem Regelfall abgeleitet werden? Im Gespräch nein, beim
  // Knopf im Formular ja — siehe `_MIT_REGELFALL` im Vorschlagsdienst.
  regelfall = false,
  // Was im selben Abschnitt schon bestätigt ist — Vorgabe, an der sich das Modell ausrichtet.
  entschieden: { label: string; wert: string }[] = [],
  // Womit im Korpus GESUCHT wird, falls das etwas anderes sein soll als `eingabe`.
  // Siehe `suchtextFuer`: beim Knopf im Formular sind die beiden verschieden.
  suchtext?: string,
  profil?: Record<string, unknown>,
  suchkontext?: string,
  // GAK und Beihilfe aus dem Entwurf, für den Ebenenfilter im Dienst (#10).
  foerderprofil?: { gak: boolean; stateAid: boolean },
  // BF-14: eigener Text der Bearbeiterin (ein darin genanntes Vorbild) und die gewählte
  // Vergleichsrichtlinie. Wirkt im Dienst nur bei den Vorschlagsfeldern.
  vergleich?: Vergleich,
): Promise<{ vorschlaege: DienstVorschlag[]; vorbild: boolean; fundstellen: Fundstelle[];
             vorbilder: string[] }> {
  // Zeitlimit: eine Anfrage dauert derzeit rund eine Minute (Suche, Satzfilter, Vorschlag —
  // drei Modellrunden). Ohne Limit hinge die Verbindung im Fehlerfall endlos.
  const abbruch = AbortSignal.timeout(180_000);
  // Die Abfragesorte ergibt sich aus den Zielfeldern, siehe VORSCHLAGSFELDER in shared. Sie
  // wird hier bestimmt und nicht im Dienst: welche Felder gerade gefüllt werden, weiß nur
  // diese Seite.
  const abfrageart = abfrageartFuer(felder.map((f) => f.id));
  const res = await fetch(`${VORSCHLAG_URL}/vorschlag`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      abschnitt_nr: Number(sectionId), eingabe, felder, abfrageart, regelfall,
      suchtext: suchtext?.trim() || undefined,
      profil: profil && Object.keys(profil).length ? profil : undefined,
      suchkontext: suchkontext ?? undefined,
      foerderprofil: foerderprofil ?? undefined,
      entschieden: entschieden.length ? entschieden : undefined,
      nachbarfelder: nachbarfelder.length ? nachbarfelder : undefined,
      vorbildtext: vergleich?.vorbildtext?.trim() || undefined,
      vergleichsrichtlinie: vergleich?.vergleichsrichtlinie || undefined,
    }),
    signal: abbruch,
  });
  if (!res.ok) throw new Error(`Vorschlagsdienst: HTTP ${res.status}`);
  const daten = (await res.json()) as {
    vorschlaege: DienstVorschlag[];
    nachweis?: { abfrageart?: string | null; fundstellen?: Fundstelle[]; vorbild?: string[] };
  };
  // Die Sorte kommt aus der ANTWORT zurück und wird nicht aus der Anfrage übernommen: was
  // der Dienst tatsächlich gesehen hat, weiß nur er.
  //
  // Und die Fundstellen der SUCHE, nicht nur die an einem Vorschlag zitierte. Sie blieben
  // bis hierher im Dienst liegen: die Bearbeiterin sah nur, was in einen Wert eingeflossen
  // ist, nie, was das Werkzeug überhaupt gefunden hat. Damit war weder zu beurteilen, ob die
  // Suche taugt, noch ob der Vorschlag die beste der gefundenen Stellen genommen hat.
  return {
    vorschlaege: daten.vorschlaege ?? [],
    vorbild: daten.nachweis?.abfrageart === "vorschlagen",
    fundstellen: daten.nachweis?.fundstellen ?? [],
    vorbilder: daten.nachweis?.vorbild ?? [],
  };
}

type Vergleich = { vorbildtext?: string; vergleichsrichtlinie?: string };

/** Hinweis, wenn ein Vorbild tatsächlich Stellen geliefert hat — sonst nichts (BF-14). */
function vorbildHinweis(vorbilder: string[]): string {
  return vorbilder.length ? ` Zuerst im Vorbild gesucht: ${vorbilder.join(", ")}.` : "";
}

/**
 * Die Richtlinie ausformulieren — der letzte Schritt des Prozessmodells.
 *
 * Die Felddefinitionen gehen mit, wie beim Vorschlag: der Dienst kann ohne sie nicht
 * erkennen, dass ein Text eine Auswahl behauptet, die abgewählt wurde, und er hätte für
 * „minimum" nur eine Feldkennung statt der Beschriftung „Bagatellgrenze in Euro".
 *
 * Das Ergebnis wird am Entwurf abgelegt, nicht nur zurückgegeben: ein Aufruf dauert
 * anderthalb Minuten, und niemand soll ihn wiederholen müssen, um nachzulesen. Mit der
 * Entwurfsversion zusammen — daran erkennt die Oberfläche, dass der Text zu geänderten
 * Angaben nicht mehr passt.
 */
/**
 * Die Angaben freigeben — der Schritt, der im Prozessmodell vor dem Ausformulieren steht.
 *
 * „Richtlinienprüfung durch Verantwortlichen" → „Prüfung und Anpassung der Eingaben" →
 * „Freigabe zur Richtlinienerstellung". Bis hierher fehlte die ganze Kette: das Werkzeug
 * formulierte los, sobald Angaben bestätigt waren.
 *
 * Wer freigibt, ist nicht, wer erhoben hat — deshalb der Name als Pflichtangabe. Im
 * Einzelnutzerbetrieb lässt sich das nicht erzwingen; festgehalten wird es trotzdem, denn
 * im Prüfvermerk steht am Ende, wer wofür geradesteht.
 */
app.post("/api/drafts/:id/freigabe", async (req) => {
  const d = get((req.params as { id: string }).id);
  const { person } = req.body as { person?: string };
  if (!person?.trim())
    throw Object.assign(
      new Error("Bitte geben Sie an, wer die Angaben freigibt."),
      { statusCode: 400 },
    );

  // Offene Pflichtangaben sind kein Freigabehindernis — unvollständig freizugeben ist eine
  // zulässige Entscheidung, und die Gesamtprüfung zeigt die Lücken ohnehin. Ein offener
  // Prüfvermerk ist es dagegen schon: dort steht, was das MdFE begründet sehen will.
  const offen = (d.vermerk ?? []).filter(
    (v) => v.status === "offen" || v.status === "beantwortet",
  );
  if (offen.length)
    throw Object.assign(
      new Error(
        `Der Prüfvermerk hat ${offen.length} Punkt(e), die noch nicht bestätigt sind. ` +
          "Ohne sie ist die Richtlinie nicht einreichungsreif.",
      ),
      { statusCode: 409 },
    );

  d.freigabe = {
    person: person.trim(),
    am: new Date().toISOString(),
    version: d.version,
  };
  await persist();
  return d;
});

/** Eine Freigabe zurücknehmen — etwa, wenn beim Gegenlesen doch etwas auffällt. */
app.delete("/api/drafts/:id/freigabe", async (req) => {
  const d = get((req.params as { id: string }).id);
  delete d.freigabe;
  await persist();
  return d;
});

/**
 * Abschnitte, die im Rechtstext ohne Nummer und ohne Überschrift stehen.
 *
 * 0 ist die Präambel, 10 die Schlussformel, 9 ein freier Anhang. „0 Titel und Präambel" und
 * „10 Schlussformel" sind Namen unseres Formulars, nicht Gliederungspunkte einer Richtlinie.
 */
const OHNE_NUMMER = new Set([0, 9, 10]);

app.post("/api/drafts/:id/richtlinie", async (req, reply) => {
  const d = get((req.params as { id: string }).id);

  // Die Schranke aus dem Prozessmodell: erst freigeben, dann formulieren.
  //
  // Der fertige Text sieht amtlich aus, und genau das ist das Risiko — wer ihn liest, hält
  // ihn für geprüft. Die Freigabe ist der Punkt, an dem ein Mensch die Verantwortung dafür
  // übernimmt, bevor die Maschine Prosa aus den Angaben macht.
  if (!freigabeGueltig(d))
    return reply.code(409).send({
      message: d.freigabe
        ? "Die Angaben wurden nach der Freigabe geändert. Bitte erneut freigeben — sonst " +
          "entsteht Text aus einem Stand, den niemand gegengelesen hat."
        : "Die Angaben sind noch nicht freigegeben. Im Prozessmodell steht die Freigabe vor " +
          "dem Ausformulieren: erst liest jemand die Angaben gegen, dann entsteht Text.",
    });

  // Alle elf, nicht nur die acht mit Musterbausteinen.
  //
  // Mit nur `n >= 1 && n <= 8` fielen Präambel, Sonstiges und Schlussformel aus dem erzeugten
  // Text heraus — im Formular bestätigt, in der Abschnittsliste als vollständig ausgewiesen
  // und in der Word-Datei nicht vorhanden. Der
  // Dienst setzt sie wörtlich zusammen, ohne Modellaufruf; sie kosten also keine Zeit.
  const abschnitte = sections.map((s) => Number(s.id));
  // BF-25: Unbekanntes fällt auf Stichpunkte zurück, die Vorgabe der Testerin.
  const wahl = (req.body as { aufzaehlung?: unknown } | undefined)?.aufzaehlung;
  const aufzaehlung = wahl === "fliesstext" ? "fliesstext" : "stichpunkte";

  let res: Response;
  try {
    res = await fetch(`${VORSCHLAG_URL}/richtlinie`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      // Grosszügiger als beim Chat: ein Modellaufruf je Abschnitt, acht Abschnitte.
      signal: AbortSignal.timeout(900_000),
      body: JSON.stringify({
        entwurf: d,
        abschnitte,
        aufzaehlung,
        titel: Object.fromEntries(sections.map((s) => [s.id, s.title])),
        felder: Object.fromEntries(
          sections.map((s) => [
            s.id,
            s.fields.map((f) => ({
              id: f.id, label: f.label, kind: f.kind,
              options: f.options?.map((o) => ({ value: o.value, label: o.label })),
            })),
          ]),
        ),
      }),
    });
  } catch (e) {
    // Kein Ersatztext, wie beim Vorschlag: lieber keine Richtlinie als eine erfundene.
    return reply.code(502).send({
      message: `Der Vorschlagsdienst ist nicht erreichbar (${String(e)}). Es wurde kein Text erzeugt.`,
    });
  }
  if (!res.ok)
    return reply.code(502).send({
      message: `Vorschlagsdienst: HTTP ${res.status}. Es wurde kein Text erzeugt.`,
    });

  const daten = (await res.json()) as {
    abschnitte: RichtlinienAbschnitt[];
    befunde: string[];
  };
  d.richtlinientext = {
    abschnitte: daten.abschnitte ?? [],
    befunde: daten.befunde ?? [],
    erzeugtAm: new Date().toISOString(),
    ausVersion: d.version,
  };
  await persist();
  return d;
});

/**
 * Prüf-Modus: einen fertigen Entwurf hochladen und gegen die Musterstruktur halten.
 *
 * Phase 2 der Vereinbarung. Anders als alles andere hier hängt das an keinem Entwurf — man
 * lädt ein fremdes Dokument hoch und bekommt eine Auskunft, ohne dass etwas gespeichert
 * wird. Deshalb kein `:id` in der Adresse.
 *
 * `bodyLimit` eigens gesetzt: der Dienst läuft sonst mit 200 KB, und darunter liegt keine
 * einzige Richtlinie des Korpus.
 */
app.post(
  "/api/pruefen",
  { bodyLimit: 20 * 1024 * 1024 },
  async (req, reply) => {
    const { datei } = req.query as { datei?: string };
    const inhalt = req.body as Buffer;
    if (!inhalt?.length)
      return reply.code(400).send({ message: "Keine Datei empfangen." });

    let res: Response;
    try {
      res = await fetch(
        `${VORSCHLAG_URL}/pruefen?datei=${encodeURIComponent(datei ?? "entwurf.pdf")}`,
        {
          method: "POST",
          headers: { "content-type": "application/octet-stream" },
          body: new Uint8Array(inhalt),
          signal: AbortSignal.timeout(120_000),
        },
      );
    } catch (e) {
      return reply.code(502).send({
        message: `Der Prüfdienst ist nicht erreichbar (${String(e)}).`,
      });
    }
    const daten = await res.json();
    if (!res.ok)
      return reply.code(res.status).send({
        message:
          (daten as { detail?: string }).detail ?? `Prüfdienst: HTTP ${res.status}`,
      });
    return daten;
  },
);

/**
 * Empfängersätze aus Voraussetzungen und Auswahlkriterien streichen (BF-12) und sagen, was
 * gestrichen wurde. Für Formular und Chat; nicht für die Korrektur, dort gilt die Anweisung.
 */
function empfaengerKuerzen(
  proposals: FieldProposal[],
  d: RichtlinieDraft,
): { proposals: FieldProposal[]; hinweis: string } {
  const bleibt: FieldProposal[] = [];
  const teile: string[] = [];
  for (const p of proposals) {
    const r = empfaengerWiederholungKuerzen(p, d);
    if (r.proposal) bleibt.push(r.proposal);
    if (!r.entfernt.length) continue;
    const zitate = r.entfernt.map((s) => `„${s}“`).join(" ") +
      // Stichpunkte enden oft ohne Punkt; der Hinweis braucht trotzdem ein Satzende.
      (/[.!?;:]$/.test(r.entfernt.at(-1)!) ? "" : ".");
    if (r.proposal) {
      teile.push(`Aus „${p.label}“ weggelassen, weil schon in Baustein 3 geregelt: ${zitate}`);
      continue;
    }
    // Fällt der ganze Vorschlag weg, meldet ein leeres Pflichtfeld zugleich „muss ausgefüllt
    // werden“; ohne den Zusatz lesen sich beide Meldungen als Widerspruch. Der Satz spricht über
    // den Vorschlag, nicht über das Feld: Es kann schon Getipptes enthalten. Nur ein Pflichtfeld
    // wird eingefordert; ein Feld wie die Auswahlkriterien darf leer bleiben.
    const pflicht = sections.find((s) => s.id === p.sectionId)?.fields
      .find((f) => f.id === p.fieldId)?.required;
    teile.push(`Kein Vorschlag für „${p.label}“. Er nannte nur den Empfängerkreis aus ` +
      `Baustein 3: ${zitate}` +
      (pflicht ? ` „${p.label}“ ist ein Pflichtfeld; bitte ergänzen Sie es ohne den Empfängerkreis.` : ""));
  }
  // Die gestrichenen Sätze enden selbst mit Punkt; ein weiterer dahinter wäre doppelt.
  return { proposals: bleibt, hinweis: teile.length ? ` ${teile.join(" ")}` : "" };
}

/**
 * Feldvorschläge für einen Abschnitt holen — die gemeinsame Naht von Chat und Formular.
 *
 * Herausgelöst, weil es zwei Eingänge in dieselbe Sache gibt: das Gespräch und der Knopf
 * „Vorschlag holen" im Formular. Zweimal gepflegt liefen die beiden auseinander, und die
 * Bearbeiterin bekäme je nach Weg verschiedene Werte für dieselbe Frage.
 */
async function vorschlaegeFuer(
  sectionId: SectionId,
  eingabe: string,
  targets: FieldDefinition[],
  regelfall = false,
  entschieden: { label: string; wert: string }[] = [],
  suchtext?: string,
  profil?: Record<string, unknown>,
  suchkontext?: string,
  foerderprofil?: { gak: boolean; stateAid: boolean },
  vergleich?: Vergleich,
): Promise<{ proposals: FieldProposal[]; geliefert: DienstVorschlag[]; fundstellen: Fundstelle[];
             vorbilder: string[] }> {
  let proposals: FieldProposal[] = [];
    // Zwei Anfragen statt einer, weil die Abfragesorte am Feld hängt und nicht am Abschnitt:
    // beim ÜBERNEHMEN ist eine Fundstelle ein Nachweis, beim VORSCHLAGEN ein Vorbild aus
    // einem früheren Verfahren. In einer gemeinsamen Anfrage bekäme die ganze Antwort die
    // Sorte des ersten passenden Feldes, und ein aus der Eingabe übernommener Fördersatz
    // sähe aus wie eine Empfehlung. Sie laufen nebeneinander, die Wartezeit bleibt gleich.
    const [uebernahme, vorschlag] = await Promise.all(
      (
        [
          targets.filter((f) => !VORSCHLAGSFELDER.includes(f.id)),
          targets.filter((f) => VORSCHLAGSFELDER.includes(f.id)),
        ] as FieldDefinition[][]
      ).map((gruppe, i, alle) =>
        gruppe.length
          ? holeVorschlaege(
              sectionId,
              eingabe,
              // Mit Hilfetext: Er steht im Prompt (`_felder_text`) und trägt dort Regeln wie
              // „ANBest-G für Gemeinden". Ohne ihn sah nur die Auswertung den Hinweis.
              gruppe.map((f) => ({
                id: f.id, label: f.label, kind: f.kind,
                options: f.options?.map((o) => ({ value: o.value, label: o.label })),
                ...(f.help ? { help: f.help } : {}),
              })),
              // Die jeweils andere Gruppe als Nachbarschaft.
              (alle[1 - i] ?? []).map((f) => ({ id: f.id, label: f.label })),
              regelfall,
              entschieden,
              suchtext,
              profil,
              suchkontext,
              foerderprofil,
              vergleich,
            )
          : Promise.resolve({ vorschlaege: [], vorbild: false, fundstellen: [], vorbilder: [] }),
      ),
    );
    const geliefert = [...uebernahme!.vorschlaege, ...vorschlag!.vorschlaege];
    const istVorbild = new Set(vorschlag!.vorschlaege.map((v) => v.feld));

    // „[Unklar]" ist eine Auskunft, kein Vorschlag: der Dienst sagt damit, dass die Angabe
    // das Feld nicht deckt. Ein solcher Wert gehört nicht in den Bestätigen-Dialog.
    proposals = geliefert
      .filter((v) => v.wert && v.status !== "unklar" && v.status !== "invalid")
      // Je Feld ein Vorschlag: Nennt das Modell ein Feld zweimal, lehnte das Bestätigen den Kasten
      // ab (#38). Der erste gewinnt — die Rangfolge des Dienstes.
      .filter((v, i, alle) => alle.findIndex((x) => x.feld === v.feld) === i)
      .map((v) => {
        // Eine Fundstelle nur dort, wo sie etwas bedeutet. Beim ÜBERNEHMEN kommt der Wert
        // aus der Eingabe der Bearbeiterin — der Korpus hat dazu nichts beizutragen, und was
        // die Suche trotzdem findet, ist bestenfalls themenverwandt. Im Probelauf waren das
        // ein Satzfragment, ein für zwei Felder wortgleicher Rechtsgrundlagensatz und eine
        // Gliederungsüberschrift. Alle drei standen unter „kein Nachweis" und verwirrten
        // trotzdem, weil dort überhaupt etwas stand.
        const beleg = istVorbild.has(v.feld) && istBelegSatz(v.belegzitat);
        const kind = targets.find((f) => f.id === v.feld)?.kind ?? "text";
        return {
          sectionId: sectionId,
          fieldId: v.feld,
          label: v.label,
          value: feldwertAusVorschlag(v.wert, kind),
          confidence: v.konfidenz ?? 0,
          evidence: v.begruendung ?? "",
          // Die Herkunft einzeln durchreichen statt in `evidence` zusammenzupressen: die
          // Oberfläche muss Deckung (aus der Eingabe) und Beleg (aus dem Regelwerk)
          // auseinanderhalten können, sonst sieht beides gleich aus.
          ...(v.deckung ? { deckung: v.deckung } : {}),
          // BF-15: Ohne Deckung nennt die Begründung den Schluss — aber nur, wenn das Modell
          // aus der EINGABE geschlossen hat. Eine Begründung gibt es immer; beim Regelfall aus
          // dem Musterbaustein wäre „Geschlossen aus" ein Bezug auf die Angaben, den es nicht gibt.
          ...(!v.deckung && v.quelle === "eingabe" && v.begruendung?.trim()
            ? { schluss: v.begruendung.trim() } : {}),
          ...(beleg && v.belegzitat ? { belegzitat: v.belegzitat } : {}),
          ...(beleg && v.fundstelle ? { fundstelle: v.fundstelle } : {}),
          // Datei und Seite machen die Fundstelle anklickbar; ohne sie bleibt sie Text.
          ...(beleg && v.belegdatei ? { belegdatei: v.belegdatei } : {}),
          ...(beleg && v.belegseite ? { belegseite: v.belegseite } : {}),
          ...(v.musterbaustein ? { musterbaustein: v.musterbaustein } : {}),
          // Nur wenn es auch eine Fundstelle gibt: ohne sie gibt es nichts zu kennzeichnen.
          ...(beleg && v.fundstelle ? { vorbild: true } : {}),
        };
      });
  // Beide Anfragen suchen getrennt; doppelte Stellen sind dieselbe Fundstelle.
  const alle = [...uebernahme!.fundstellen, ...vorschlag!.fundstellen];
  const fundstellen = alle.filter(
    (f, i) => alle.findIndex((x) => x.text === f.text) === i,
  );
  const vorbilder = [...new Set([...uebernahme!.vorbilder, ...vorschlag!.vorbilder])];
  return { proposals, geliefert, fundstellen, vorbilder };
}

/**
 * Vorschläge für einen Abschnitt, aus dem Formular heraus.
 *
 * Das Formular deckt alle elf Bausteine ab, das Gespräch nur die ersten sechs — und ab
 * Baustein 6 stand die Bearbeiterin bis hierher ohne jede Unterstützung da: keine
 * Vorschläge, keine Fundstellen, keine Herkunft. Ein gewöhnliches Verwaltungsformular.
 *
 * Ein Knopf statt einer Frage, weil er nicht wartet, wenn ihn niemand drückt. Für zwei
 * Datumsangaben eine Minute auf ein Modell zu warten wäre Unfug; sie sich vorschlagen zu
 * LASSEN, wenn man unsicher ist, ist es nicht.
 *
 * Als Eingabe dient, was im Chat gesagt UND was im Formular bestätigt wurde. Der Chat allein
 * reichte nicht: Wer einen Abschnitt im Formular ausfüllt und im nächsten den Knopf drückt,
 * bekam „nicht durch Ihre Angaben gedeckt" — der Dienst hatte die Angaben nie gesehen. Das
 * Formular deckt elf Bausteine ab, das Gespräch sechs; ab dort war der Chatverlauf leer und
 * jede Angabe der Bearbeiterin für den Vorschlag verloren.
 *
 * Nur BESTÄTIGTE Werte, und nur aus anderen Abschnitten: die des eigenen gehen als
 * `entschieden` mit, wo sie Vorgabe sind statt Angabe. Ist beides leer, bleibt der Regelfall
 * aus den Musterbausteinen — und der wird als solcher ausgewiesen, nicht als Deckung.
 */
app.post("/api/drafts/:id/abschnitt/:nr/vorschlag", async (req) => {
  const { id, nr } = req.params as { id: string; nr: string };
  const d = get(id);
  const def = sections.find((s) => s.id === nr);
  if (!def)
    throw Object.assign(new Error("Abschnitt nicht gefunden"), { statusCode: 404 });

  // Dieselbe Auswahl wie im Gespräch: sichtbar im gegenwärtigen Pfad, noch nicht bestätigt.
  // Was ein Mensch entschieden hat, schlägt das Werkzeug nicht erneut vor.
  const werte = bestaetigteWerte(d);
  let targets = def.fields.filter(
    (f) =>
      fieldVisible(f, d.profile, werte) &&
      // Bestätigt UND gefüllt. Ein Feld, das jemand geleert und gespeichert hat, trägt die
      // Bestätigung von vorher — angeboten werden muss es trotzdem wieder.
      !(
        d.sections[nr]?.fields[f.id]?.confirmedByUser &&
        !feldLeer(d.sections[nr]?.fields[f.id]?.value ?? null)
      ),
  );
  if (!targets.length) return { proposals: [], hinweis: "In diesem Abschnitt ist alles bestätigt." };

  // Die Schlussformel wird gerechnet, nicht gefragt.
  //
  // Ort, Datum, Ministerium stehen schon im Entwurf, und die Formel sieht in jeder
  // Landesrichtlinie gleich aus. Ein Modellaufruf dafür wäre eine Minute Wartezeit für einen
  // Satz, der sich ausrechnen lässt — und er könnte danebengreifen, was hier nicht kann.
  if (nr === "10" && targets.some((f) => f.id === "closing")) {
    const formel = schlussformel(d);
    return {
      proposals: formel
        ? [{
            sectionId: "10" as const,
            fieldId: "closing",
            label: "Schlussformel, Ort und Datum",
            value: formel,
            confidence: 1,
            berechnet: true,
            evidence:
              "Zusammengesetzt aus dem Titel (Ministerium) und dem Inkrafttreten in " +
              "Baustein 8. Kein Modellaufruf.",
          }]
        : [],
      hinweis: formel
        ? ""
        : "Aus dem Titel lässt sich das Ministerium nicht ablesen — bitte selbst eintragen.",
    };
  }

  // BF-16: Die Nebenbestimmungen folgen aus dem BESTÄTIGTEN Empfängerkreis — gerechnet, nicht
  // geraten. Ohne bestätigten Empfängerkreis entscheidet wie bisher das Modell. Die Regel in
  // `pruefeBaustein6` liest auch unbestätigte Werte; der Vorschlag absichtlich nicht.
  // Nur bei eindeutigen Gruppen gerechnet: „öffentliches Recht" kann ein Gemeindeverband sein,
  // „Sonstige" alles — dort entscheidet das Modell mit den Angaben, nicht eine Faustregel.
  const empfaenger = werte["recipients"];
  const eindeutig = Array.isArray(empfaenger) &&
    !empfaenger.some((e) => e === "public" || e === "other");
  const nebenbestimmung = targets.some((f) => f.id === "ancillary") && eindeutig
    ? nebenbestimmungenFuer(empfaenger) : null;
  const berechnet: FieldProposal[] = nebenbestimmung
    ? [{
        sectionId: def.id, fieldId: "ancillary",
        label: def.fields.find((f) => f.id === "ancillary")!.label,
        value: nebenbestimmung, confidence: 1, berechnet: true,
        evidence: "Aus dem bestätigten Empfängerkreis in Baustein 3. Kein Modellaufruf.",
      }]
    : [];
  if (berechnet.length) {
    targets = targets.filter((f) => f.id !== "ancillary");
    if (!targets.length) return { proposals: berechnet, hinweis: "" };
  }

  try {
    // Was in anderen Abschnitten bestätigt ist, mit Beschriftung — sonst steht dort ein
    // nackter Wert, aus dem weder das Modell noch der Prüfvermerk ablesen kann, wozu er
    // gehört. Die Beschriftung ist zugleich die Stelle, die als Deckung zitiert wird.
    const ausFormular = sections
      .filter((s) => s.id !== nr)
      .flatMap((s) =>
        s.fields.flatMap((f) => {
          const feld = d.sections[s.id]?.fields[f.id];
          if (!feld?.confirmedByUser || feldLeer(feld.value ?? null)) return [];
          const text = feldwertText(s.id, f.id, feld.value);
          return text ? [`${f.label}: ${text}`] : [];
        }),
      );
    // Im eigenen Abschnitt eingetragen, aber noch nicht bestätigt: ohne das bleibt die Eingabe
    // leer, wenn nur das Formular benutzt wurde (BF-09).
    const eingetragen = def.fields.flatMap((f) => {
      const feld = d.sections[nr]?.fields[f.id];
      if (!feld || feld.confirmedByUser || feldLeer(feld.value ?? null)) return [];
      const text = feldwertText(nr, f.id, feld.value);
      return text ? [`${f.label}: ${text}`] : [];
    });
    const eingabe = [...(d.chatVerlauf ?? []), ...eingetragen, ...ausFormular].join("\n\n");

    const { proposals, geliefert, fundstellen, vorbilder } = await vorschlaegeFuer(
      def.id,
      eingabe,
      targets,
      // Beim Knopf im Formular ist der Regelfall das Gewünschte. Die Bearbeiterin hat ihn
      // gedrückt, weil sie etwas vorgelegt bekommen will — und sieht am Feld, dass der Wert
      // nicht durch ihre Angaben gedeckt ist.
      true,
      // Und die schon bestätigten Felder desselben Abschnitts als Vorgabe: „Schriftlich, mit
      // Antragsfrist" macht ein Datum nötig, „Festbetragsfinanzierung" einen Betrag statt
      // eines Satzes. Ohne sie wurde jedes Feld für sich geraten.
      def.fields.flatMap((f) => {
        const feld = d.sections[nr]?.fields[f.id];
        return feld?.confirmedByUser && !feldLeer(feld.value ?? null)
          ? [{ label: f.label, wert: feldwertText(nr, f.id, feld.value) }]
          : [];
      }),
      // Gesucht wird mit dem Abschnitt und den gefragten Feldern, nicht mit dem ganzen
      // Verlauf — siehe `suchtextFuer`.
      suchtextFuer(d, def.id, targets),
      // Und die Randbedingungen des Entwurfs: Gesucht wird dann nur noch in Richtlinien, die
      // dieselben getroffen haben. Eine Richtlinie mit Festbetrag an Einzelunternehmen steht
      // zur Anteilfinanzierung an Kommunen im richtigen Abschnitt und taugt trotzdem nicht
      // zum Vergleich.
      Object.fromEntries(
        PROFILFELDER.flatMap((id) =>
          werte[id] === undefined || feldLeer(werte[id] as never) ? [] : [[id, werte[id]]],
        ),
      ),
      // Derselbe Zusammenhang ohne die Feldnamen: Der Dienst sucht je Zielfeld einzeln und
      // setzt den Namen selbst davor — siehe `suchkontextFuer`.
      suchkontextFuer(d, def.id),
      { gak: d.profile.gak, stateAid: d.profile.stateAid },
      // Nur was die Bearbeiterin selbst geschrieben hat, also der Chat: Bestätigte Werte anderer
      // Abschnitte nennen Richtlinien aus anderen Gründen (Kumulierung, Abgrenzung), und
      // unbestätigte im eigenen Abschnitt stammen vom Werkzeug.
      { vorbildtext: (d.chatVerlauf ?? []).join("\n\n"),
        vergleichsrichtlinie: d.vergleichsrichtlinie?.datei },
    );
    const offen = geliefert
      .filter((v) => v.status === "unklar")
      .map((v) => v.label);
    // Dieselbe Sperre wie im Gespräch: nichts vorschlagen, was ein anderer Abschnitt schon
    // regelt. Sie fehlte hier, und prompt holte sich „Weitere Nebenbestimmungen" wieder den
    // Empfängerkreis und die Voraussetzungen aus den Bausteinen 3 und 4.
    const wiederholt = proposals.filter((p) => istWiederholung(p.value, d, p.sectionId));
    const gekuerzt = empfaengerKuerzen(proposals.filter((p) => !wiederholt.includes(p)), d);
    return {
      proposals: [...berechnet, ...gekuerzt.proposals],
      // Alles, was die Suche zu diesem Baustein gefunden hat — auch das, was in keinen Wert
      // eingeflossen ist. Ohne diese Liste war die Suche für die Bearbeiterin unsichtbar.
      fundstellen,
      hinweis: (
        (offen.length ? `Ohne Vorschlag geblieben: ${offen.join(", ")}. ` : "") +
        (wiederholt.length
          ? `Weggelassen, weil schon in einem anderen Abschnitt geregelt: ${wiederholt
              .map((p) => p.label)
              .join(", ")}.`
          : "") +
        gekuerzt.hinweis + vorbildHinweis(vorbilder)).replace(/ {2,}/g, " ").trim(),
    };
  } catch (e) {
    throw Object.assign(
      new Error(
        "Die fachliche Zuarbeit ist derzeit nicht erreichbar. Sie können die Angaben " +
          `selbst eintragen. (${e instanceof Error ? e.message : String(e)})`,
      ),
      { statusCode: 502 },
    );
  }
});

app.post("/api/drafts/:id/chat/messages", async (req): Promise<ChatReply> => {
  const d = get((req.params as { id: string }).id);
  const { message } = req.body as { message?: string };
  // Ohne Nachricht heißt: aus dem VERLAUF füllen.
  //
  // Die Bearbeiterin hat ihre Förderidee am Stück erzählt und wurde danach Stufe für Stufe
  // nach Dingen gefragt, die längst dastanden — sie musste jedes Mal „wie oben" tippen,
  // damit das Werkzeug nachsieht. Der Aufruf kostet nicht mehr als dieses „wie oben": er
  // findet nur früher statt und ohne Aufforderung.
  const neu = message?.trim() ?? "";
  if (!neu && !(d.chatVerlauf ?? []).length)
    throw Object.assign(new Error("Bitte geben Sie eine Nachricht ein."), {
      statusCode: 400,
    });
  const stage = nextChatStage(d) ?? chatStages[0]!;
  const def = sections.find((s) => s.id === stage.sectionId)!;
  // Der Verlauf wächst VOR der Anfrage, damit die aktuelle Nachricht mitgeht. Er wird auch
  // dann behalten, wenn der Dienst ausfällt — die Bearbeiterin soll nach einer Störung nicht
  // von vorn erzählen müssen.
  if (neu) d.chatVerlauf = [...(d.chatVerlauf ?? []), neu];
  // Diese Stufe ist damit gefragt worden — auch wenn die Antwort nichts hergibt. Die
  // Rückschau „habe ich schon übernommen" soll nur nennen, wonach NIE gefragt wurde.
  d.gefragteStufen = [...new Set([...(d.gefragteStufen ?? []), stage.sectionId])];
  await persist();
  const eingabe = (d.chatVerlauf ?? []).join("\n\n");
  const targets = stufenFelder(stage, d);

  let proposals: FieldProposal[] = [];
  let hinweis = "";
  let ausRegelfall = false;
  try {
    const ergebnis = await vorschlaegeFuer(
      stage.sectionId, eingabe, targets, false, [], undefined, undefined, undefined, undefined,
      { vorbildtext: eingabe, vergleichsrichtlinie: d.vergleichsrichtlinie?.datei });
    proposals = ergebnis.proposals;
    const geliefert = ergebnis.geliefert;
    // Beim Blick in den Verlauf zählt nur, was dort auch steht.
    //
    // Ein Wert ohne Deckung ist aus dem Regelfall abgeleitet — eine Vermutung, die ihre
    // Berechtigung hat, wenn jemand gerade nach dem Abschnitt gefragt wurde und nichts dazu
    // sagen konnte. Unaufgefordert vorgelegt ist sie etwas anderes: dann behauptet das
    // Werkzeug, in den bisherigen Angaben stehe etwas, das dort nicht steht. Nach dem
    // Bestätigen des Titels kamen so Vorschläge für Rechtsgrundlage und Zuwendungszweck,
    // obwohl im Verlauf nur der Titel stand.
    // Beim Blick in den Verlauf wird auch der REGELFALL vorgelegt — aber nur, wenn die
    // Stufe ohnehin an der Reihe ist und die Bearbeiterin nichts Eigenes dazu gesagt hat.
    //
    // Die Unterscheidung ist wichtig, weil beides schon schiefging: anfangs kamen nach dem
    // Bestätigen des Titels Vorschläge für Rechtsgrundlage und Zuwendungszweck, obwohl im
    // Verlauf nur der Titel stand — das Werkzeug behauptete, dort stehe etwas. Filterte man
    // dagegen alles Ungedeckte weg, konnte es für die Bausteine 6 bis 8 nie etwas anbieten,
    // obwohl die Musterrichtlinie dort meist eine Antwort hat.
    //
    // Maßstab ist deshalb nicht die Deckung, sondern die WORTWAHL: ein abgeleiteter Wert
    // wird als „aus dem Regelfall abgeleitet" ausgewiesen und die Nachricht sagt es auch.
    // Berechnet wird das erst unten, nach dem Kürzen.
    // Und nichts vorschlagen, was ein anderer Abschnitt schon regelt — siehe
    // `istWiederholung`. Der Befund gehört in die Antwort, nicht ins Schweigen: die
    // Bearbeiterin soll sehen, dass hier etwas weggelassen wurde und warum.
    const wiederholt = proposals.filter((p) => istWiederholung(p.value, d, p.sectionId));
    if (wiederholt.length) {
      proposals = proposals.filter((p) => !wiederholt.includes(p));
      hinweis +=
        ` Weggelassen, weil schon in einem anderen Abschnitt geregelt: ` +
        `${wiederholt.map((p) => p.label).join(", ")}.`;
    }
    const gekuerzt = empfaengerKuerzen(proposals, d);
    proposals = gekuerzt.proposals;
    hinweis += gekuerzt.hinweis + vorbildHinweis(ergebnis.vorbilder);
    // Der Maßstab von oben, erst nach dem Kürzen: Fällt die einzige Deckung mit dem gestrichenen Satz weg, ist der
    // Rest nicht mehr aus den Angaben belegt, und die Meldung muss das sagen.
    // Wie die Herkunftsanzeige: ein Schluss aus der Angabe oder ein berechneter Wert ist kein Regelfall.
    ausRegelfall = !neu && proposals.every((p) => !p.deckung && !p.schluss && !p.berechnet);
    // Offen bleibt, was die Stufe ausdrücklich erfragt. Für die übrigen Felder des
    // Abschnitts wird mitgesammelt, aber nicht gemahnt — sonst listet jede Antwort ein
    // Dutzend Felder auf, nach denen niemand gefragt hat.
    const offen = geliefert
      .filter((v) => v.status === "unklar" && stage.fieldIds.includes(v.feld))
      .map((v) => v.label);
    // Anhängen, nicht ersetzen: sonst verschwindet der Hinweis, was weggelassen wurde.
    if (offen.length)
      hinweis +=
        ` Bitte nennen Sie noch: ${offen.join(", ")}. ` +
        "Sie können es auch später im Formular eintragen.";
  } catch (e) {
    const grund = e instanceof Error ? e.message : String(e);
    return {
      message:
        "Die fachliche Zuarbeit ist derzeit nicht erreichbar, deshalb gibt es keinen " +
        `Vorschlag. Sie können die Angaben im Formular selbst eintragen. (${grund})`,
      extraction: {
        id: randomUUID(), messageId: randomUUID(),
        proposals: [], followUpQuestions: [], conflicts: [],
      },
      progress: Math.round(
        ((chatStages.indexOf(stage) + 1) / chatStages.length) * 100,
      ),
    };
  }

  // Die nächste Frage ist die nächste GÜLTIGE Stufe, nicht der nächste Eintrag im Feld.
  // Nach Position gewählt kann sie eine Stufe nennen, die der gegenwärtige Pfad gar nicht
  // vorsieht — die Bearbeiterin liest dann eine Frage, die das Werkzeug beim nächsten Zug
  // überspringt, und der Sprung sieht aus wie ein Fehler.
  const next = chatStages
    .slice(chatStages.indexOf(stage) + 1)
    .find((s) => stufeGilt(s, d));
  // Welche Felder dieser Zug vorschlägt — in der Meldung, nicht nur im Kasten darunter.
  //
  // Ein Abschnitt braucht oft zwei Züge: Der erste füllt das Förderziel, der zweite nach dem
  // Bestätigen den Zuwendungszweck. Ohne die Feldnamen steht zweimal derselbe Satz da, und
  // im Durchlauf vom 09.10.2026 sah das aus wie eine doppelte Meldung. Es waren zwei
  // verschiedene Vorschläge.
  const felderText = proposals.map((p) => p.label).join(", ");

  return {
    message:
      // Der Wortlaut hängt daran, ob gerade etwas gesagt wurde. „Ich habe Ihre Angabe
      // zugeordnet" nach einem Blick in den Verlauf liest sich, als hätte die Bearbeiterin
      // etwas geschrieben — sie hat aber nur bestätigt und wartet.
      (proposals.length
        ? neu
          ? `Ich habe Ihre Angabe dem Abschnitt „${def.title}“ zugeordnet und schlage vor: ${felderText}. Bitte prüfen Sie den Vorschlag, bevor er übernommen wird.`
          : ausRegelfall
            ? `Zu „${def.title}“ schlage ich den Regelfall der Musterrichtlinie vor: ${felderText}. Er ist nicht durch Ihre Angaben gedeckt — bitte besonders prüfen.`
            : `Aus Ihren bisherigen Angaben schlage ich zu „${def.title}“ vor: ${felderText}. Bitte prüfen Sie den Vorschlag, bevor er übernommen wird.`
        : // Ohne Vorschlag sagt der Hinweis bereits, was fehlt. Beides zusammen wäre
          // dieselbe Auskunft zweimal, einmal auf Abschnitts- und einmal auf Feldebene.
          hinweis
          ? `Für „${def.title}“ fehlt noch etwas.`
          : neu
            ? `Aus Ihrer Angabe lässt sich für „${def.title}“ noch kein Vorschlag ableiten.`
            : `Zu „${def.title}“ finde ich in Ihren bisherigen Angaben nichts.`) +
      hinweis,
    extraction: {
      id: randomUUID(),
      messageId: randomUUID(),
      proposals,
      followUpQuestions: next ? [next.question] : [],
      conflicts: [],
    },
    progress: Math.round(
      ((chatStages.indexOf(stage) + 1) / chatStages.length) * 100,
    ),
  };
});
/**
 * Korrektur zu verworfenen Vorschlägen (BF-07).
 *
 * Die Eingabe nach „Korrigieren“ ist keine neue Angabe: sie geht nicht in den Verlauf und
 * wird nie selbst zum Wert. Der Dienst liest sie als Anweisung je Feld; das Ergebnis kommt
 * wieder in den Bestätigen-Kasten.
 */
app.post("/api/drafts/:id/chat/korrektur", async (req): Promise<ChatReply> => {
  const d = get((req.params as { id: string }).id);
  const { message, proposals } = req.body as { message?: string; proposals?: FieldProposal[] };
  const korrektur = message?.trim() ?? "";
  if (!korrektur || !proposals?.length)
    throw Object.assign(new Error("Korrektur und Vorschläge sind nötig."), { statusCode: 400 });
  const kennung = (p: { sectionId: string; fieldId: string }) => `${p.sectionId}.${p.fieldId}`;
  const felder = sections.flatMap((s) =>
    s.fields.map((f) => ({ id: `${s.id}.${f.id}`, sectionId: s.id, def: f, titel: s.title })));
  const leer = { id: randomUUID(), messageId: randomUUID(), followUpQuestions: [], conflicts: [] };

  let anweisungen: { feld: string; aktion: string; wert?: string; ziel?: string }[];
  try {
    const res = await fetch(`${VORSCHLAG_URL}/korrektur`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        korrektur,
        vorschlaege: proposals.map((p) => ({
          feld: kennung(p), label: p.label, wert: feldwertText(p.sectionId, p.fieldId, p.value),
        })),
        felder: felder.map((f) => ({ feld: f.id, label: `${f.def.label} (${f.titel})` })),
      }),
      signal: AbortSignal.timeout(120_000),
    });
    if (!res.ok) throw new Error(`Vorschlagsdienst: HTTP ${res.status}`);
    anweisungen = ((await res.json()) as { anweisungen?: typeof anweisungen }).anweisungen ?? [];
  } catch (e) {
    const grund = e instanceof Error ? e.message : String(e);
    return {
      message: "Die Korrektur ließ sich gerade nicht auswerten. Die Vorschläge stehen wieder " +
        `zur Entscheidung. (${grund})`,
      extraction: { ...leer, proposals },
      progress: 0,
    };
  }

  const fortschritt = Math.round(
    ((chatStages.indexOf(nextChatStage(d) ?? chatStages[0]!) + 1) / chatStages.length) * 100);
  const rueckfrage = (
    message: string, rueckfrageArt: ChatReply["rueckfrageArt"], rueckfrageFelder?: string[],
  ): ChatReply => ({
    message, extraction: { ...leer, proposals: [] }, progress: 0, rueckfrage: true,
    rueckfrageArt, ...(rueckfrageFelder ? { rueckfrageFelder } : {}),
  });

  // Feldnamen in den Meldungen aus der Felddefinition, nicht aus dem Vorschlag: Der trägt, was
  // das Modell geschrieben hat, und dasselbe Feld hieße sonst in einer Meldung zweimal anders.
  // Zusammengefasst nach Feld. Ohne Definition (älterer Entwurf) der Name aus dem Vorschlag.
  const name = (k: string) => felder.find((f) => f.id === k)?.def.label
    ?? proposals.find((p) => kennung(p) === k)?.label ?? k;
  const namen = (kennungen: string[]): string[] => [...new Set(kennungen)].map(name);
  const zitiert = (kennungen: string[]) => namen(kennungen).map((n) => `„${n}“`).join(", ");

  // Unklar, was gelten soll: nachfragen, die Vorschläge bleiben in der Korrektur.
  const nachfragen = proposals.filter((p) =>
    anweisungen.some((a) => a.feld === kennung(p) && a.aktion === "nachfragen"));
  if (nachfragen.length)
    return rueckfrage(
      `Was genau soll sich bei ${zitiert(nachfragen.map(kennung))} ändern? ` +
      "Nennen Sie bitte, was stattdessen gelten soll.", "nachfragen");

  const gleich = gleicherFeldwert;
  const ergaenzungen = anweisungen.filter((a) => a.aktion === "ergaenzen");
  const neu: FieldProposal[] = [];
  const gestrichen: string[] = [];
  // Was nicht passte, als Feldname für Meldung und Rückfrage. Beim Verschieben beide Felder: Die
  // Rückfrage geht als „Zu „…“:“ vor die nächste Eingabe ans Modell, und mit nur dem Ausgangsfeld
  // landete die Antwort dort statt im Zielfeld; mit nur dem Zielfeld wüsste die Bearbeiterin
  // nicht, welche ihrer Angaben gemeint ist.
  const ungueltig: string[] = [];
  // „unklar“ entsteht auch für Felder, die die Korrektur gar nicht erwähnt; daher nicht
  // „nicht verstanden“, sondern „unverändert gelassen“ (#19).
  const unveraendert: string[] = [];
  const geaendertLabels: string[] = [];
  let geaendert = false;
  // Ergänzungen, die schon als neuer Wert eines Vorschlags gelten; alle anderen werden eigene
  // Vorschläge, damit keine still wegfällt (#38).
  const verbraucht = new Set<(typeof ergaenzungen)[number]>();
  for (const p of proposals) {
    let a = anweisungen.find((x) => x.feld === kennung(p));
    // Eine Ergänzung zu einem Feld mit Vorschlag ersetzt dessen Wert, statt es zu verdoppeln.
    const erg = ergaenzungen.find((e) => e.ziel === kennung(p) && !verbraucht.has(e));
    if (erg && (!a || a.aktion === "behalten" || a.aktion === "unklar")) {
      a = { feld: kennung(p), aktion: "ersetzen", wert: erg.wert };
      verbraucht.add(erg);
    }
    if (!a || a.aktion === "behalten" || a.aktion === "unklar") {
      if (a?.aktion === "unklar") unveraendert.push(kennung(p));
      neu.push(p);
      continue;
    }
    // Gestrichen geht als leerer Wert in den Kasten: bestätigt, ist das Feld leer und die
    // Stufe erledigt, statt dass dieselbe Frage wiederkommt.
    if (a.aktion === "streichen") {
      gestrichen.push(kennung(p));
      neu.push({ ...p, value: null, evidence: korrektur, deckung: undefined, schluss: undefined });
      geaendert = true;
      continue;
    }
    const ziel = a.aktion === "verschieben" ? felder.find((f) => f.id === a.ziel) : undefined;
    const def = ziel?.def ?? sections.find((s) => s.id === p.sectionId)?.fields
      .find((f) => f.id === p.fieldId);
    if (!def) { neu.push(p); continue; }
    const k = kanonischerWert(def, a.wert ?? null);
    const zielKennung = `${ziel?.sectionId ?? p.sectionId}.${def.id}`;
    if (!k.gueltig) {
      ungueltig.push(ziel ? `${name(zielKennung)} (aus ${name(kennung(p))})` : name(zielKennung));
      neu.push(p);
      continue;
    }
    if (!ziel && gleich(k.wert, p.value)) { neu.push(p); continue; }
    neu.push({
      ...p,
      sectionId: (ziel?.sectionId ?? p.sectionId) as SectionId,
      fieldId: def.id,
      label: def.label,
      value: k.wert,
      evidence: korrektur,
      deckung: undefined,
      // Der Schluss gehörte zum alten Wert.
      schluss: undefined,
    });
    geaendertLabels.push(zielKennung);
    geaendert = true;
  }
  // Ergänzungen zu Feldern ohne Vorschlag werden eigene Vorschläge (#17).
  for (const a of ergaenzungen) {
    if (verbraucht.has(a)) continue;
    const ziel = felder.find((f) => f.id === a.ziel);
    if (!ziel) continue;
    const k = kanonischerWert(ziel.def, a.wert ?? null);
    if (!k.gueltig || k.wert === null) {
      ungueltig.push(name(ziel.id));
      continue;
    }
    neu.push({
      sectionId: ziel.sectionId as SectionId, fieldId: ziel.def.id, label: ziel.def.label,
      value: k.wert, confidence: 1, evidence: korrektur,
    });
    geaendertLabels.push(ziel.id);
    geaendert = true;
  }
  const passtNicht = ungueltig.length
    ? `Nicht übernommen, weil der Wert nicht zum Feld passt: ${[...new Set(ungueltig)].map((n) => `„${n}“`).join(", ")}.`
    : "";

  // Werte vereinheitlichen, bevor sie verglichen werden: Sonst gälten Beschriftung und Kennung
  // („Anteilfinanzierung“, „share“) als zwei Werte.
  const defVon = (p: FieldProposal) =>
    sections.find((s) => s.id === p.sectionId)?.fields.find((f) => f.id === p.fieldId);
  for (const [i, p] of neu.entries()) {
    const def = defVon(p);
    const k = def ? kanonischerWert(def, p.value) : undefined;
    if (k?.gueltig) neu[i] = { ...p, value: k.wert };
  }
  // Mehrzeilige Texte und Listen zusammenführen statt nachfragen: Meint die Bearbeiterin „beides“,
  // gäbe es sonst keinen Ausweg aus der Rückfrage. Nachgefragt wird, wo ein Feld genau einen Wert
  // trägt (Auswahl, Zahl, Datum, einzeiliger Text wie Behörde oder Titel) oder ein Wert
  // gestrichen werden soll.
  for (const k of widerspruechlicheFelder(neu)) {
    const gruppe = neu.filter((p) => kennung(p) === k);
    const def = defVon(gruppe[0]!);
    if (!def || gruppe.some((p) => p.value === null)) continue;
    let wert: FieldValue["value"] | undefined;
    if (def.kind === "checkbox")
      wert = [...new Set(gruppe.flatMap((p) => (Array.isArray(p.value) ? p.value : [p.value])))] as FieldValue["value"];
    else if (def.kind === "textarea")
      wert = [...new Set(gruppe.map((p) => String(p.value).trim()).filter(Boolean))].join("\n");
    if (wert === undefined) continue;
    const erster = neu.indexOf(gruppe[0]!);
    // Ohne die Herkunft des alten Werts: Deckung, Schluss und Berechnung trugen nur ihn.
    neu[erster] = { ...gruppe[0]!, value: wert, evidence: korrektur,
                    deckung: undefined, schluss: undefined, berechnet: undefined };
    for (const p of gruppe.slice(1)) neu.splice(neu.indexOf(p), 1);
  }
  // Zwei verschiedene Einzelwerte für ein Feld: nachfragen. Im Kasten stünden sonst zwei
  // Vorschläge für dasselbe Feld, und beim Bestätigen gewönne der letzte still (#38).
  // „nachfragen“, weil die Korrektur mit der Antwort zusammen neu gelesen werden muss; die Werte
  // gehen in `rueckfrageFelder` mit, denn die Rückfrage selbst sieht das Modell nicht.
  const doppelt = widerspruechlicheFelder(neu);
  if (doppelt.length) {
    const wahl = (k: string) => {
      const werte: FieldProposal[] = [];
      for (const p of neu.filter((x) => kennung(x) === k))
        if (!werte.some((w) => gleich(w.value, p.value))) werte.push(p);
      return werte.map((p) => {
        // Einzeilig und kurz: Der Bezug geht vor die nächste Eingabe, Zeilenumbrüche zerlegten ihn.
        const t = (feldwertText(p.sectionId, p.fieldId, p.value) || "Feld streichen").replace(/\s+/g, " ");
        return t.length > 80 ? `${t.slice(0, 79)}…` : t;
      });
    };
    const zahl = (n: number) => ["zwei", "drei", "vier"][n - 2] ?? String(n);
    const saetze = doppelt.map((k) =>
      `Für „${name(k)}“ liegen ${zahl(wahl(k).length)} Werte vor: ` +
      `${wahl(k).map((w) => `„${w}“`).join(", ")}.`);
    return rueckfrage(
      `${saetze.join(" ")} Welcher soll gelten? ${passtNicht}`.trim(), "nachfragen",
      doppelt.map((k) => `${name(k)} (zur Wahl: ${wahl(k).join(" oder ")})`));
  }
  // Gleiche Werte aus zwei Anweisungen sind ein Vorschlag.
  const einmal = neu.filter((p, i) => neu.findIndex((q) => kennung(q) === kennung(p)) === i);

  if (!geaendert) {
    // „kann so bleiben“: der Vorschlag kommt unverändert zur Bestätigung zurück (BF-07).
    const nurBehalten = !ungueltig.length && anweisungen.length > 0 &&
      anweisungen.every((a) => a.aktion === "behalten" || (a.aktion === "ersetzen" &&
        proposals.some((p) => kennung(p) === a.feld)));
    if (nurBehalten)
      return {
        message: "Ich lasse den Vorschlag unverändert. Bitte bestätigen Sie ihn.",
        // `einmal`, nicht `proposals`: Kamen zwei Werte schon so an, sind sie hier zusammengeführt;
        // unverändert zurück lehnte das Bestätigen sie ab, und „behalten“ führte wieder hierher.
        extraction: { ...leer, proposals: einmal },
        progress: fortschritt,
      };
    return passtNicht
      ? rueckfrage(`${passtNicht} Was soll stattdessen gelten?`, "ungueltig", [...new Set(ungueltig)])
      : rueckfrage("Aus Ihrer Korrektur kann ich keine Änderung ablesen. Was soll sich bei " +
        `${zitiert(proposals.map(kennung))} ändern?`, "unklar");
  }

  const teile = [
    geaendertLabels.length ? `Neu zur Entscheidung: ${namen(geaendertLabels).join(", ")}.` : "",
    gestrichen.length ? `Gestrichen: ${namen(gestrichen).join(", ")}.` : "",
    unveraendert.length ? `${zitiert(unveraendert)} habe ich unverändert gelassen.` : "",
    passtNicht,
  ].filter(Boolean);
  return {
    message: `Ich habe Ihre Korrektur umgesetzt. ${teile.join(" ")}`.trim(),
    extraction: { ...leer, proposals: einmal },
    progress: fortschritt,
  };
});
app.post("/api/drafts/:id/extractions/:extractionId/confirm", async (req) => {
  const d = get((req.params as { id: string }).id);
  const { proposals } = req.body as { proposals: FieldProposal[] };
  // Erst alle prüfen, dann speichern: ein ungültiger Wert soll nicht halb übernommen werden.
  for (const p of proposals) {
    const def = sections.find((s) => s.id === p.sectionId)?.fields.find((f) => f.id === p.fieldId);
    if (!def) continue;
    const k = kanonischerWert(def, p.value);
    if (!k.gueltig)
      throw Object.assign(
        new Error(`„${String(p.value)}“ passt nicht zum Feld „${def.label}“.`),
        { statusCode: 400 },
      );
    p.value = k.wert;
  }
  // Nach dem Vereinheitlichen, sonst wären Beschriftung und Kennung zwei Werte.
  const doppelt = widerspruechlicheFelder(proposals);
  const feldname = (k: string) => {
    const p = proposals.find((x) => `${x.sectionId}.${x.fieldId}` === k)!;
    return sections.find((s) => s.id === p.sectionId)?.fields.find((f) => f.id === p.fieldId)
      ?.label ?? p.label ?? k;
  };
  if (doppelt.length)
    throw Object.assign(new Error(
      `Für ${doppelt.map((k) => `„${feldname(k)}“`).join(", ")} liegen verschiedene Werte vor. ` +
      "Bitte korrigieren Sie den Vorschlag, damit feststeht, welcher gilt."), { statusCode: 400 });
  for (const p of proposals) {
    d.sections[p.sectionId] ??= { fields: {} };
    d.sections[p.sectionId]!.fields[p.fieldId] = {
      value: p.value,
      status: "confirmed",
      source: "ai-extracted",
      confidence: p.confidence,
      evidence: p.evidence,
      confirmedByUser: true,
    };
    // Gestrichen heißt nicht namenlos: der Entwurf behält seinen Namen (#17).
    if (p.fieldId === "title" && p.value) {
      d.title = String(p.value);
    }
  }
  // Die eben bestätigte Stufe wird nicht noch einmal als „schon übernommen" aufgezählt.
  const nextQuestion = naechsteFrageMelden(d, proposals[0]?.sectionId);
  touch(d);
  return { draft: d, nextQuestion };
});
/**
 * „Überspringen" — und diesmal wird wirklich übersprungen.
 *
 * Vorher gab diese Route nur `ok` zurück. Der Kasten schloss sich, `nextChatStage` fand
 * dieselbe Stufe wieder unerledigt, und die Frage kam erneut. Konnte das Gespräch ein
 * Pflichtfeld nicht füllen, gab es keinen Ausweg mehr — die Bearbeiterin saß fest.
 *
 * Bestätigt wird dabei nichts: die Felder bleiben offen und werden in der Gesamtprüfung
 * weiter angemahnt. Übersprungen ist nur die FRAGE, nicht die Angabe.
 */
app.post("/api/drafts/:id/extractions/:extractionId/reject", async (req) => {
  const d = get((req.params as { id: string }).id);
  const stage = nextChatStage(d);
  if (stage)
    d.uebersprungeneStufen = [
      ...new Set([...(d.uebersprungeneStufen ?? []), stage.sectionId]),
    ];
  const nextQuestion = naechsteFrageMelden(d, stage?.sectionId);
  await persist();
  return { ok: true, nextQuestion };
});
app.get("/api/drafts/:id/preview", async (req) => {
  const d = get((req.params as { id: string }).id);
  return {
    title: d.title,
    sections: sections.map((s) => ({
      id: s.id,
      title: s.title,
      paragraphs: s.fields
        .map((f) => ({
          label: f.label,
          value: d.sections[s.id]?.fields[f.id]?.value,
        }))
        .filter((x) => x.value != null && x.value !== ""),
    })),
  };
});
/**
 * Die Richtlinie als Word-Datei — das Dokument, das am Ende weitergegeben wird.
 *
 * Hier stand bis zuletzt eine Formularliste: „Bagatellgrenze in Euro: 1000", Feld für Feld.
 * Das ist eine Zusammenstellung der Angaben, keine Richtlinie. Sobald ein Text erzeugt
 * wurde, wird er ausgegeben — nummerierte Abschnitte, Fließtext, sonst nichts.
 *
 * Ohne Anmerkungen, ohne Befunde, ohne Herkunftsangaben. Die gehören in die Arbeitsansicht
 * und in den Prüfvermerk, nicht in das Dokument, das an das MdFE geht. Das Konzeptpapier
 * verlangt zwei Arbeitsergebnisse, nicht eines mit Randnotizen.
 *
 * Ist der Text älter als der Entwurf, wird NICHT ausgegeben. Eine Word-Datei, die still
 * einen überholten Stand trägt, ist genau der Fehler, den dieses Werkzeug verhindern soll —
 * sie sieht fertig aus und niemand sieht ihr das Alter an.
 */
// GET, nicht POST: ein Download ist ein Verweis, den der Browser öffnet.
// Als POST lief der Knopf ins Leere — Fastify antwortete mit einem JSON-Fehler,
// und der Browser speicherte ihn dank `download` als „export.json". Ein Word-Export,
// der eine Fehlermeldung ausliefert und dabei wie eine Datei aussieht, ist die
// unangenehmste Sorte Fehler: er sieht erfolgreich aus.
/**
 * Ein Dateiname, den ein Mensch wiederfindet.
 *
 * Vorher `richtlinie-<UUID>.docx` — technisch eindeutig und im Downloadordner unbrauchbar.
 * Wer drei Fassungen erzeugt, hat drei Dateien, die sich nur an einer Zeichenkette
 * unterscheiden, die niemand liest.
 *
 * Aus dem Titel wird der tragende Teil genommen: der Behördenname steht in jeder Richtlinie
 * gleich und trennt nichts. Dazu das Datum, denn mehrere Fassungen desselben Entwurfs sind
 * der Normalfall.
 */
/**
 * Die Word-Absätze eines Abschnitts. Nummeriert wie im Vorbild („5.1", „5.2"), weil ein
 * Bescheid auf „Nummer 5.2" verweist. Stichpunkte (BF-25) bekommen keine eigene Nummer: sie
 * gehören zu dem Absatz, der sie einleitet.
 */
export function abschnittAbsaetze(nr: number, text: string): Paragraph[] {
  const ohneNummer = OHNE_NUMMER.has(nr);
  // Die Schlussformel steht links und ungesperrt: Blocksatz würde „Potsdam, den" über die
  // Zeilenbreite ziehen.
  const ausrichtung = ohneNummer ? "left" : "both";
  let n = 0;
  return gliedern(text).flatMap((absatz) => [
    ...(absatz.text
      ? [new Paragraph({
          text: ohneNummer ? absatz.text : `${nr}.${++n} ${absatz.text}`,
          spacing: { after: absatz.punkte.length ? 80 : 160 },
          alignment: ausrichtung,
        })]
      : []),
    ...absatz.punkte.map((p, i, alle) => new Paragraph({
      text: p,
      bullet: { level: 0 },
      spacing: { after: i === alle.length - 1 ? 160 : 40 },
      alignment: ausrichtung,
    })),
  ]);
}

function contentDisposition(name: string, art: "attachment" | "inline" = "attachment") {
  // Umlaute im Dateinamen brauchen die RFC-5987-Form, sonst zeigt der Browser Kauderwelsch.
  // Der ASCII-Name daneben ist der Rückfall für alte Clients.
  const ascii = name.replace(/[^\x20-\x7E]|["\\]/g, "-");
  // encodeURIComponent lässt ' ( ) * stehen, RFC 5987 erlaubt sie in filename* nicht.
  const kodiert = encodeURIComponent(name).replace(
    /['()*]/g,
    (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`,
  );
  return `${art}; filename="${ascii}"; filename*=UTF-8''${kodiert}`;
}

function dateiname(art: string, titel: string) {
  const kern = (titel.match(/(?:zur|über|für)\s+(.{3,60})$/i)?.[1] ?? titel)
    .replace(/^(?:die|der|das|Gewährung von Zuwendungen)\s+/i, "")
    .replace(/[^\wäöüÄÖÜß ]+/g, " ")
    .trim()
    .split(/\s+/)
    .slice(0, 5)
    .join("-");
  const tag = new Date().toISOString().slice(0, 10);
  return `${art}-${kern || "Entwurf"}-${tag}.docx`;
}

app.get("/api/drafts/:id/export", async (req, reply) => {
  const d = get((req.params as { id: string }).id);
  const text = d.richtlinientext;

  if (text && textVeraltet(d))
    return reply.code(409).send({
      message:
        "Der erzeugte Text ist älter als der Entwurf. Erzeugen Sie ihn neu, bevor Sie " +
        "ihn ausgeben — sonst enthält die Datei einen überholten Stand.",
    });

  const children = text
    ? [
        new Paragraph({
          text: d.title,
          heading: HeadingLevel.TITLE,
          spacing: { after: 480 },
        }),
        ...text.abschnitte
          .filter((a) => a.text.trim())
          .flatMap((a) => [
            // Präambel und Schlussformel tragen weder Nummer noch Überschrift.
            //
            // Sie stehen in keiner Richtlinie des Landes unter „0 Titel und Präambel" oder
            // „10 Schlussformel" — das sind unsere Formularnamen, nicht die Gliederung des
            // Rechtstextes. Die Präambel steht vor Nummer 1, die Schlussformel nach der
            // letzten Nummer, beide ohne Zähler.
            ...(OHNE_NUMMER.has(a.nr)
              ? []
              : [
                  // Ohne Punkt hinter der Nummer, wie in den Richtlinien des Landes: dort
                  // steht „5 Art und Umfang, Höhe der Zuwendungen", darunter „5.1", „5.2".
                  // Der Punkt ist eine Gewohnheit aus Aufsätzen, keine aus Rechtstexten.
                  new Paragraph({
                    text: `${a.nr} ${sections.find((s) => s.id === String(a.nr))?.title ?? ""}`,
                    heading: HeadingLevel.HEADING_1,
                    spacing: { before: 360, after: 160 },
                  }),
                ]),
            // Absätze einzeln, nicht als ein Block.
            //
            // Vorher ging der ganze Abschnitt in EIN Paragraph-Element; Word kennt darin
            // keine Absätze, und aus drei Regelungen wurde eine Textwand. Ein Rechtstext
            // lebt von der Gliederung — wer ihn gegenliest, sucht Absatz für Absatz.
            // Nummeriert wie im Vorbild: „5.1", „5.2", „5.3". Die Richtlinien des Landes
            // gliedern jeden Abschnitt so, und wer später auf eine Stelle verweisen will,
            // braucht eine Nummer — „Nummer 5.2" steht in jedem Bewilligungsbescheid.
            ...abschnittAbsaetze(a.nr, a.text),
          ]),
      ]
    : [
        // Ohne erzeugten Text bleibt nur die Zusammenstellung der Angaben. Sie wird als
        // solche überschrieben, damit niemand sie für eine Richtlinie hält.
        new Paragraph({ text: d.title, heading: HeadingLevel.TITLE }),
        new Paragraph({
          text:
            "Zusammenstellung der erfassten Angaben. Dies ist noch kein Richtlinientext — " +
            "erzeugen Sie ihn über „Richtlinientext“.",
        }),
        ...sections.flatMap((s) => {
          const vals = s.fields
            .map((f) => ({ f, v: d.sections[s.id]?.fields[f.id]?.value }))
            .filter((x) => x.v != null && x.v !== "");
          return vals.length
            ? [
                new Paragraph({
                  text: `${s.id}. ${s.title}`,
                  heading: HeadingLevel.HEADING_1,
                }),
                ...vals.map(
                  ({ f, v }) =>
                    new Paragraph({
                      text: `${f.label}: ${Array.isArray(v) ? v.join(", ") : String(v)}`,
                    }),
                ),
              ]
            : [];
        }),
      ];
  const buffer = await Packer.toBuffer(
    new Document({ sections: [{ children }] }),
  );
  return reply
    .header(
      "content-type",
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    .header(
      "content-disposition",
      contentDisposition(dateiname("Richtlinie", d.title)),
    )
    .send(buffer);
});

/**
 * Der Prüfvermerk als eigenes Dokument — das Anschreiben an das MdFE.
 *
 * Das zweite Arbeitsergebnis, das Doc 12 neben der Richtlinie verlangt. Getrennt und nicht
 * als Anhang: die Richtlinie wird veröffentlicht, das Anschreiben geht ans Finanzministerium.
 * Wer beides in einer Datei hat, gibt irgendwann das Falsche weiter.
 *
 * Offene Punkte werden mit ausgegeben und als offen bezeichnet. Sie wegzulassen hiesse, ein
 * unvollständiges Anschreiben vollständig aussehen zu lassen.
 */
// GET, nicht POST: ein Download ist ein Verweis, den der Browser öffnet.
// Als POST lief der Knopf ins Leere — Fastify antwortete mit einem JSON-Fehler,
// und der Browser speicherte ihn dank `download` als „export.json". Ein Word-Export,
// der eine Fehlermeldung ausliefert und dabei wie eine Datei aussieht, ist die
// unangenehmste Sorte Fehler: er sieht erfolgreich aus.
app.get("/api/drafts/:id/export/vermerk", async (req, reply) => {
  const d = get((req.params as { id: string }).id);
  const eintraege = (d.vermerk ?? []).filter((v) => v.status !== "gegenstandslos");

  const stand: Record<string, string> = {
    offen: "OFFEN — Begründung fehlt",
    beantwortet: "begründet, noch nicht bestätigt",
    bestaetigt: "begründet und bestätigt",
    gegenstandslos: "gegenstandslos",
  };

  const children = [
    new Paragraph({ text: `Prüfvermerk zu: ${d.title}`, heading: HeadingLevel.TITLE }),
    new Paragraph({
      text:
        eintraege.length === 0
          ? "Es sind keine begründungspflichtigen Abweichungen festgestellt worden."
          : "Begründungspflichtige Abweichungen von den Vorgaben nach § 44 LHO:",
    }),
    ...eintraege.flatMap((v) => [
      new Paragraph({
        text: `Baustein ${v.sectionId} — ${v.regel}`,
        heading: HeadingLevel.HEADING_1,
      }),
      ...(v.rechtsstelle ? [new Paragraph({ text: `Rechtsstelle: ${v.rechtsstelle}` })] : []),
      new Paragraph({ text: `Feststellung: ${v.beurteilung}` }),
      new Paragraph({
        text: `Begründung: ${v.begruendung ?? "— fehlt —"}`,
      }),
      new Paragraph({ text: `Stand: ${stand[v.status] ?? v.status}` }),
    ]),
  ];
  const buffer = await Packer.toBuffer(new Document({ sections: [{ children }] }));
  return reply
    .header(
      "content-type",
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    .header("content-disposition", contentDisposition(dateiname("Pruefvermerk", d.title)))
    .send(buffer);
});

app.setErrorHandler((error, _req, reply) => {
  const safe = error as { statusCode?: number; message?: string };
  return reply
    .code(safe.statusCode ?? 500)
    .send({ message: safe.message ?? "Interner Serverfehler" });
});
/**
 * Starten nur, wenn diese Datei der Einstiegspunkt ist — sonst exportieren.
 *
 * Ein unbedingtes `listen()` startete bei jedem Import einen Server auf Port 4317, und die
 * Node-API ließe sich nicht testen. Gerade sie ist die Naht zwischen Oberfläche und
 * Vorschlagsdienst, und dort lagen die teuersten Befunde: die Chat-Übergabe, die
 * ausgelassenen Abschnitte 0, 9 und 10, der ganze Chatverlauf als Suchanfrage.
 *
 * Mit dem Export lässt sich `app.inject()` benutzen — Fastifys Weg, eine Route aufzurufen,
 * ohne zu lauschen. Kein Port, kein Netz, keine Wartezeit.
 */
const direktGestartet =
  process.argv[1] !== undefined &&
  import.meta.url === new URL(`file://${process.argv[1]}`).href;

if (direktGestartet)
  await app.listen({ port: Number(process.env.PORT ?? 4317), host: "0.0.0.0" });

export { app };
