# MCP Integration

PaperGraph ships an [MCP](https://modelcontextprotocol.io) server that lets
any MCP-aware AI agent (Claude Desktop, Claude Code, Codex, Cursor,
Continue, custom agents…) read and edit your graphs.

The agent acts as a user via a Bearer JWT and is bound by the same
role-based permissions humans get. Agent edits broadcast through the same
WebSocket channel that powers live multiplayer, so a human watching the
graph in their browser sees the agent's changes appear in real time.

## Server

- **URL**: `https://<your-domain>/mcp/sse`
- **Transport**: HTTP + Server-Sent Events
- **Auth**: `Authorization: Bearer <jwt>`

## Tools

| Tool | Min role | Purpose |
| ---- | -------- | ------- |
| `list_graphs` | viewer | List every graph the user is a member of, with role + member count. |
| `get_graph(graph_id)` | viewer | Full bundle: papers, edges, comments. |
| `create_graph(title, description?)` | — | New graph; caller becomes owner. |
| `add_paper(graph_id, title, ...)` | editor | Create a paper node with explicit metadata. |
| `add_paper_from_url(graph_id, query, ...)` | editor | Auto-fetch metadata from arXiv ID/URL, DOI/URL, or free-text title and create the node. |
| `update_paper(paper_id, ...)` | editor | Update title/notes/tags/position. Only changed fields are sent. |
| `connect_papers(source_id, target_id, kind?, label?, notes?)` | editor | Create a typed edge. `kind` ∈ `cites/related/contradicts/extends/custom`. |
| `add_comment(target_kind, target_id, body)` | viewer | Comment on a paper or edge. |
| `find_references(paper_id)` | viewer | Pull citation list from Semantic Scholar; flags refs already in the graph. |
| `import_bibtex(graph_id, bibtex, enrich?)` | editor | Bulk-create papers from a `.bib` blob; `enrich=true` runs each entry through the metadata fetcher. |

Tools that mutate publish a WebSocket event to all subscribers of the
graph; humans connected to the graph view see the change appear without
refreshing.

## Resources

Resources are read-only data the agent can attach as context — pin a
graph once at the start of a conversation and the agent has the whole
state in view, no per-turn `get_graph` calls needed.

| URI | MIME | Purpose |
| --- | ---- | ------- |
| `papergraph://graphs/{graph_id}` | `text/markdown` | Full graph rendered as Markdown: papers (with metadata, abstract, notes, comments), typed connections, edge labels and notes. Permission: viewer or above. |

In Claude Desktop, resources show up in the paperclip / "+" attachment
picker once the server is connected. In Claude Code, use
`@papergraph://graphs/{graph_id}` in your prompt or add it explicitly
to context.

## Prompts

Reusable conversation starters. Each takes parameters and returns a
template that steers the agent through a workflow that uses the right
PaperGraph tools and resources.

| Name | Args | What it does |
| ---- | ---- | ------------ |
| `summarize-graph` | `graph_id` | Structured 400–600 word literature review: themes, key papers, edge-grounded relationships, open questions. |
| `find-knowledge-gaps` | `graph_id` | Surface unconnected nodes, missing references (via `find_references` per paper), topical holes, and stale notes — with concrete next-step suggestions. |
| `expand-references` | `paper_id` | Walk the agent through pulling a paper's citations, scoring relevance, presenting top 5 to the user, then importing chosen ones with proper `cites` edges. |

In Claude Desktop, prompts appear in the slash-command menu (or "/").
Type `/summarize-graph` and you'll be asked for the graph id, then the
templated instructions are sent as the next user turn.


## Two ways to authenticate an agent

PaperGraph supports two patterns. Pick whichever fits how the agent will
collaborate.

### 1. Agent identity (recommended for shared graphs)

Open the graph, scroll to **Members**, and click **+ Add AI agent**.
Give the agent a name and description, pick a role (viewer / editor),
hit Create. The agent is a separate user account that lives inside this
graph; the token shown once at creation is its only credential.

Why this is the default:

- Other graph members **see the agent's name in the presence pile and
  member list**, distinct from humans (purple pill, robot avatar). When
  the agent edits a node, the activity is attributed to it, not to you.
- The owner can **rotate** the agent's token (revoking the old one) or
  **delete** the agent without disturbing your personal account.
- The agent's role is **scoped to one graph**, so a coding agent
  invited to "transformers literature" can't accidentally see your
  unrelated personal graphs.

This is what you want for shared workspaces — your team can clearly
distinguish "Claude rewrote this paper's notes" from "Alice rewrote
this paper's notes".

### 2. Personal API token (for solo use)

Sign in to PaperGraph, open **Settings** in the header, and create a
personal API token. The token grants the agent **all your access**: every
graph you can see, every action you can take.

Use this when:

- You're the only person who'll see the graphs the agent touches.
- You want the agent to span multiple graphs you own/edit.

API tokens (both kinds):

- **Don't expire**, unlike browser session JWTs (which last 7 days).
- Are **revocable**; revocation is immediate across REST, MCP, and
  WebSocket connections.
- Track **last-used** timestamps so you can spot stale tokens.
- Are stored hashed (SHA-256) on the server — even DB-level access
  can't recover the plaintext.

> Both UIs generate ready-to-paste config snippets for Claude Desktop
> and Claude Code; the examples below are equivalent regardless of
> which token kind you used.

## Claude Desktop

Edit `~/Library/Application Support/Claude/claude_desktop_config.json`
(macOS) / `%APPDATA%\Claude\claude_desktop_config.json` (Windows):

```json
{
  "mcpServers": {
    "papergraph": {
      "url": "https://papergraph.example.com/mcp/sse",
      "headers": {
        "Authorization": "Bearer eyJhbGciOi..."
      }
    }
  }
}
```

Restart Claude. In the conversation, you'll see PaperGraph tools listed.
Try: *"List my PaperGraph workspaces and pick the most recent one. Add
'Attention Is All You Need' (1706.03762) to it, then look up its
references and add the three most cited."*

## Claude Code

Add a remote MCP server with one command:

```bash
claude mcp add papergraph https://papergraph.example.com/mcp/sse \
  --transport sse \
  --header "Authorization: Bearer eyJhbGciOi..."
```

Or edit the config directly (`~/.claude/mcp.json`):

```json
{
  "mcpServers": {
    "papergraph": {
      "transport": "sse",
      "url": "https://papergraph.example.com/mcp/sse",
      "headers": {
        "Authorization": "Bearer eyJhbGciOi..."
      }
    }
  }
}
```

Now from inside any project: *"Read my 'transformers' PaperGraph graph
and write a short summary of the connections between RoPE, ALiBi, and
the originals — link to the papers we already have notes on."*

## Codex / Cursor / other clients

Anything that accepts a remote MCP server URL with a Bearer header works.
Configuration is the same shape:

- URL: `https://<your-domain>/mcp/sse`
- Header: `Authorization: Bearer <jwt>`

For clients that only support stdio MCP servers, run a small HTTP→stdio
proxy locally — happy to ship one as part of the project if there's
demand.

## Local development

The MCP server is mounted into the same FastAPI app as the REST API, so
it comes up automatically with `uvicorn app.main:app --reload`. Vite's
dev proxy already forwards `/api/*` and now `/mcp/*` upstream.

To smoke-test against the local server:

```bash
TOKEN=$(curl -fsS -X POST http://localhost:8000/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"you@example.com","password":"..."}' \
  | jq -r .access_token)

curl -N "http://localhost:8000/mcp/sse" \
  -H "Authorization: Bearer $TOKEN"
```

You'll see the SSE handshake; from there an MCP client takes over.

## Security notes

- The agent has whatever permissions your user has, including in graphs
  where you're an editor or owner of someone else's workspace. Treat
  your JWT like a password.
- All mutating tools are logged via the same broadcaster events as
  human edits, so other graph members can audit who-did-what (the
  `actor_id` is the user behind the agent).
- Outgoing calls (Semantic Scholar, CrossRef, arXiv) honor the same rate
  limits as REST imports.

## Roadmap

- **Cross-graph agents** — let one agent identity be invited into
  multiple graphs (today, agents are scoped to one graph at creation).
- **Activity log per agent** — audit every tool call an agent made,
  with timestamps and result.
- **Dynamic resource listing** — surface every accessible graph in the
  client's resource picker without the user typing the id.
- **Per-paper resources** — `papergraph://papers/{id}` for fine-grained
  context attachment.
- **stdio transport** for clients that don't yet support remote SSE
  servers.
