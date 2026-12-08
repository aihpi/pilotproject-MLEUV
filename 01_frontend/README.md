# Oberfläche und Node-API

| Ordner | Was es tut |
|---|---|
| `apps/web` | Oberfläche (React, KERN-UX): Chat, Formular, Prüfvermerk, Richtlinientext |
| `apps/api` | Node-API (Fastify): Entwürfe, Chat, Korrektur, Export; ruft den Vorschlagsdienst |
| `packages/shared` | gemeinsame Schemas, Abschnitte und Felder, feste Prüfregeln |

```sh
npm ci
npm run dev          # Oberfläche http://localhost:5173, Node-API http://localhost:4317
npm test             # shared, api, web
npm run typecheck
```

Die Node-API speichert Entwürfe in einer Datei (`DRAFTS_FILE`) und erwartet den Vorschlagsdienst
unter `VORSCHLAG_URL` (Vorgabe `http://127.0.0.1:8000`). Ohne Dienst läuft die Oberfläche
weiter, zeigt aber einen Hinweis. `npm run build:offline` baut eine Fassung ohne Server.

Überblick, Start des ganzen Werkzeugs und Betrieb: [../README.md](../README.md) und
[../docs/](../docs/).
