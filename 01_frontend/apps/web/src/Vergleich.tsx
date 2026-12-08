import { useState } from "react";
import { api, type VergleichSicht } from "./api";
import { Alert } from "./components";

/**
 * Vorbild aus dem Bestand (BF-14).
 *
 * Die Testerin erwartete, dass das Werkzeug die naheliegende Richtlinie heranzieht, ohne dass
 * sie sie nennt (R-039). Das Werkzeug schlägt deshalb die ähnlichsten vor; entscheiden tut
 * die Bearbeiterin. Gesucht wird erst auf Knopfdruck: jede Suche ist ein Aufruf beim Dienst,
 * und auf jeder Seite einen auszulösen, kostet Wartezeit, die niemand bestellt hat.
 */
export function VergleichKasten({
  entwurf,
  gewaehlt,
  onGeaendert,
}: {
  entwurf: string;
  gewaehlt: { datei: string; kurzname: string } | null | undefined;
  onGeaendert: () => void;
}) {
  const [sicht, setSicht] = useState<VergleichSicht | null>(null);
  const [laedt, setLaedt] = useState(false);
  const [fehler, setFehler] = useState("");

  async function suchen() {
    setLaedt(true);
    setFehler("");
    try {
      setSicht(await api.vergleich(entwurf));
    } catch (e) {
      setFehler(e instanceof Error ? e.message : String(e));
    } finally {
      setLaedt(false);
    }
  }

  async function waehlen(wahl: { datei: string; kurzname: string } | null) {
    setFehler("");
    try {
      await api.vergleichWaehlen(entwurf, wahl);
      setSicht(null);
      onGeaendert();
    } catch (e) {
      setFehler(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <section className="vergleich" aria-labelledby="vergleich-titel">
      <h2 id="vergleich-titel">Vorbild aus dem Bestand</h2>
      <p>
        Bei den Vorschlägen sucht das Werkzeug zuerst im gewählten Vorbild. Aus ihm darf der
        Inhalt einer Regelung übernommen und auf Ihren Fall übertragen werden; jeder
        Vorschlag bleibt zu bestätigen. Das Werkzeug schlägt vor, Sie entscheiden.
      </p>
      {gewaehlt ? (
        <p>
          Gewählt: <strong>{gewaehlt.kurzname}</strong>{" "}
          <button type="button" className="button button--tertiary" onClick={() => waehlen(null)}>
            Nicht mehr verwenden
          </button>
        </p>
      ) : null}
      <button type="button" className="button button--secondary" disabled={laedt} onClick={suchen}>
        {laedt ? "Wird gesucht …" : gewaehlt ? "Andere ähnliche Richtlinien suchen" : "Ähnliche Richtlinien suchen"}
      </button>
      {sicht && !sicht.kandidaten.length && (
        <p role="status">{sicht.grund ?? "Keine ähnliche Richtlinie im Bestand gefunden."}</p>
      )}
      {sicht && sicht.kandidaten.length > 0 && (
        <ol>
          {sicht.kandidaten.map((k) => (
            <li key={k.datei}>
              <span>{k.kurzname}</span>{" "}
              {gewaehlt?.datei === k.datei ? (
                <em>gewählt</em>
              ) : (
                <button type="button" className="button button--tertiary"
                        onClick={() => waehlen({ datei: k.datei, kurzname: k.kurzname })}>
                  Als Vorbild verwenden
                </button>
              )}
            </li>
          ))}
        </ol>
      )}
      {fehler && (
        <Alert kind="error" title="Vorbild">
          <p>{fehler}</p>
        </Alert>
      )}
    </section>
  );
}
