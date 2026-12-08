import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { Alert } from "./components";

/**
 * Warnkasten, wenn Suchindex, Musterbausteine oder der Dienst selbst fehlen (#7, BF-28).
 *
 * Ein fehlender Index sieht sonst aus wie schlechte Vorschläge. Ein Schlüssel für alle Seiten:
 * einmal abgefragt, nicht je Seite neu. Ohne Probleme erscheint nichts. GAK-Hinweise nur bei
 * GAK-Entwürfen (`gak`), sonst stünde ein Hinweis dauerhaft auf jeder Seite und würde überlesen.
 */
export function DienstHinweis({ gak = false }: { gak?: boolean }) {
  const { data, error } = useQuery({
    queryKey: ["dienststatus"],
    queryFn: () => api.status(),
    staleTime: 60_000,
    retry: false,
  });
  if (error)
    return (
      <Alert kind="warning" title="Hinweis zum Dienst">
        <p>Status des Dienstes nicht abrufbar: {error instanceof Error ? error.message : String(error)}</p>
      </Alert>
    );
  // Eine Antwort ohne Liste (alter Dienst, Fehlseite) darf die Seite nicht abstürzen lassen.
  const probleme = [
    ...(Array.isArray(data?.probleme) ? data!.probleme : []),
    ...(gak && Array.isArray(data?.gakProbleme) ? data!.gakProbleme : []),
  ];
  if (!probleme.length) return null;
  return (
    <Alert kind="warning" title="Hinweis zum Dienst">
      <ul>
        {probleme.map((p) => <li key={p}>{p}</li>)}
      </ul>
    </Alert>
  );
}
