# PaperGraph

App for connecting the dots between different papers and ideas.

Build mind maps where each node is a paper, each edge is a relationship
(`cites`, `related`, `contradicts`, `extends`, `custom`), and both nodes and
edges can carry notes and threaded comments. Auto-fetches paper metadata from
arXiv, CrossRef (DOI), or Semantic Scholar — paste a link, get a node.
Auto-links `cites` edges to existing papers in the graph via Semantic Scholar's
citation data. Fundamental papers (high in-graph in-degree) are visually
highlighted. Generate read-only public links to share a graph.

## Stack

- **Backend:** FastAPI + SQLAlchemy + Postgres 16 (both local dev and
  production — brought up via `docker compose`). JWT auth, bcrypt passwords.
- **Frontend:** React + Vite + TypeScript + Tailwind + React Flow
  (`@xyflow/react`).
- **Metadata sources:** arXiv Atom API, CrossRef REST, Semantic Scholar Graph
  API.
- **Infra:** Single VPS, `docker compose` with Caddy (auto-TLS) + FastAPI +
  Postgres. CI on every push (pytest + typecheck + build + docker smoke). A
  reference SSH-deploy workflow is described in [DEPLOYMENT.md](DEPLOYMENT.md);
  this repo ships the CI workflow but leaves the deploy workflow to the
  operator (so you supply your own host, domain, and secrets).
- **AI agents:** MCP server at `/mcp/sse` so Claude Desktop, Claude Code,
  Codex, Cursor, etc. can read and edit graphs alongside humans. Agent
  edits broadcast through the same WebSocket layer, so collaborators see
  changes live. See [MCP_INTEGRATION.md](MCP_INTEGRATION.md).

## Run locally

### 1. Bring up Postgres

Tests and dev both run against Postgres. The dev compose file boots a
single Postgres 16 instance hosting both `papergraph_dev` and
`papergraph_test` on host port `5433` (so it does NOT collide with any
other Postgres you may have running on the default `5432`).

```bash
docker compose -f infra/docker-compose.dev.yml up -d
```

Credentials are `papergraph:papergraph` — **DEV ONLY**, hard-coded in
the compose file. Never reuse them anywhere deployed.

### 2. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env       # set JWT_SECRET to something long and random
# Point the app at the dev Postgres:
export DATABASE_URL=postgresql+psycopg://papergraph:papergraph@localhost:5433/papergraph_dev
uvicorn app.main:app --reload --port 8000
```

API is at `http://localhost:8000` (OpenAPI at `/docs`).

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

UI is at `http://localhost:5173`. Vite proxies `/api/*` to the backend on
port 8000.

## Using it

1. Register an account, then create a graph from the dashboard.
2. In the graph view, paste an **arXiv ID** (`1706.03762`), an **arXiv URL**,
   a **DOI** (`10.1038/nature14539`), a **DOI URL**, or even a free-text title
   into the "Add paper" box. Auto-fetch resolves metadata and creates a node.
   If the paper is already in the graph it's returned as-is (no duplicate).
3. `cites` edges to existing papers are drawn automatically via Semantic
   Scholar — both directions (papers this one references, and papers in the
   graph that cite it). A "**★ N**" badge shows how many graph-members cite
   each paper; papers with the most incoming citations glow amber.
4. Drag from the bottom of one node to the top of another to create an edge
   manually. Click any node or edge to open the inspector — change the
   relationship type, add notes, tags, or comments. Edits autosave.
5. To explore a paper's full reference list, click **Find references…** in the
   inspector (requires a DOI, arXiv ID, or Semantic Scholar ID).
6. In the share panel, click **New link** to generate a public read-only URL
   (`/share/<slug>`).

## Project layout

```
backend/
  app/
    main.py            # FastAPI app, router registration
    config.py          # env-driven settings
    database.py        # SQLAlchemy engine/session
    models.py          # User, Graph, Paper, Edge, Comment, ShareLink
    schemas.py         # Pydantic v2 schemas
    auth.py            # password hashing, JWT, current-user dependency
    deps.py            # ownership guards
    routers/
      auth.py          # register, login, me
      graphs.py        # CRUD + bundle (papers+edges+comments)
      papers.py        # add/edit/delete paper nodes
      edges.py         # add/edit/delete edges
      comments.py      # comment on a paper or edge
      fetch.py         # POST /api/fetch — auto metadata
      share.py         # share-link CRUD + public read-only graph
    services/
      fetch.py         # arXiv / CrossRef / Semantic Scholar adapters
      auto_links.py    # bidirectional cites-edge discovery on paper add
      broadcast.py     # in-process WebSocket fan-out
      imports.py       # dedup + grid-position helpers for bulk import
frontend/
  src/
    App.tsx, main.tsx
    pages/             # Login, Register, Dashboard, Graph, PublicGraph
    components/        # GraphCanvas, PaperNode, *Inspector, AddPaperPanel,
                       # CommentList, SharePanel
    lib/               # api client, auth context, sync hook, types
```

## Tests

Backend tests cover auth, graph CRUD with ownership isolation,
papers/edges/comments, share links, MCP tools, members, agents, imports,
references, and auto-linking (77 tests total; S2 calls are monkeypatched).

Postgres must be running first (see step 1 above). The conftest expects
`papergraph_test` on `localhost:5433`; override via `TEST_DATABASE_URL`
if you run a non-default Postgres locally.

```bash
docker compose -f infra/docker-compose.dev.yml up -d   # if not already up
cd backend
pip install -r requirements-dev.txt
pytest
```

Frontend correctness gate:

```bash
cd frontend
npm run typecheck
npm run build
```

CI runs all of these on every push and pull request.

## Notes & next steps

**Done**
- Multiplayer — WebSocket broadcast, role-based membership (owner / editor /
  viewer), presence indicators.
- MCP server — AI agents can read and edit graphs; agent identities are
  distinct users with scoped tokens; changes appear live in the browser.
- Citation auto-link — on paper add, Semantic Scholar is queried in both
  directions (outgoing references + incoming citations); matching uses S2 ID →
  DOI → arXiv ID → normalized title; results are surfaced in the UI.
- Dedup on create — pasting a duplicate arXiv/DOI/title returns the existing
  paper instead of creating a second node.
- Fundamental-paper highlight — amber halo + ★N badge, scaled by relative
  in-graph in-degree.
- Resilient metadata fetch — arXiv → S2-by-ID fallback → CrossRef → S2-by-DOI
  fallback → S2 text search; each source catches `httpx.HTTPError` so a
  single flaky upstream doesn't 500 the whole request.

**Still to do**
- Add Alembic migrations for schema evolution beyond additive changes.
- Auto-link for BibTeX bulk import (currently skipped to avoid N×2 S2 calls).
- Cross-graph agent identities — today an agent is scoped to one graph at
  creation.
- `papergraph://papers/{id}` MCP resource for fine-grained context attachment.
- stdio MCP transport for clients that don't support remote SSE.
- Add a staging environment — see
  [DEPLOYMENT.md](DEPLOYMENT.md#adding-a-staging-environment).

## License

Copyright (C) 2024-2026 Ivan Lukianenko.

PaperGraph is free software: you can redistribute it and/or modify it under
the terms of the **GNU General Public License v3.0 or later** as published
by the Free Software Foundation. See [LICENSE](LICENSE) for the full text,
or <https://www.gnu.org/licenses/gpl-3.0.html>.

This program is distributed in the hope that it will be useful, but
**WITHOUT ANY WARRANTY**; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.

## Contributing

PRs welcome. Before opening one, please:

1. Run the full local suite: `pytest` in `backend/` and `npm run typecheck && npm run build` in `frontend/`.
2. Keep new code under GPL v3 (by submitting a PR you agree your contribution is licensed under the same terms as the project).
3. For schema changes, follow the additive pattern documented in the source — `Base.metadata.create_all` runs at startup; data migrations live in `app/main.py` as idempotent backfill functions.
