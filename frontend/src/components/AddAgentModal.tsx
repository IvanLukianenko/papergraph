import { FormEvent, useState } from "react";
import { api } from "../lib/api";
import type { AgentCreated, GraphRole } from "../lib/types";
import { Modal } from "./Modal";

interface Props {
  open: boolean;
  onClose: () => void;
  graphId: string;
  onCreated: () => void;
}

export function AddAgentModal({ open, onClose, graphId, onCreated }: Props) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [role, setRole] = useState<GraphRole>("editor");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<AgentCreated | null>(null);
  const [copied, setCopied] = useState(false);

  function reset() {
    setName("");
    setDescription("");
    setRole("editor");
    setError(null);
    setCreated(null);
    setCopied(false);
  }

  function close() {
    reset();
    onClose();
  }

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const r = await api.createAgent(graphId, name.trim(), role, description.trim() || undefined);
      setCreated(r);
      onCreated();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  async function onCopy() {
    if (!created) return;
    try {
      await navigator.clipboard.writeText(created.token);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* ignore */
    }
  }

  return (
    <Modal
      open={open}
      onClose={close}
      title={created ? "Save the agent's token" : "Add an agent"}
    >
      {created ? (
        <div className="space-y-3 text-sm">
          <p className="text-amber-700 bg-amber-50 border border-amber-200 rounded p-2 text-xs">
            Copy this now — you won't see the full token again. You can rotate it
            later from the member list.
          </p>
          <div className="flex gap-2">
            <input
              readOnly
              value={created.token}
              className="input font-mono text-[11px]"
              onFocus={(e) => e.currentTarget.select()}
            />
            <button onClick={onCopy} className="btn btn-secondary">
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <details className="text-xs text-slate-600">
            <summary className="cursor-pointer font-medium">
              Use it with Claude Desktop
            </summary>
            <pre className="mt-2 bg-slate-50 border border-slate-200 rounded p-2 overflow-x-auto text-[11px]">
{`{
  "mcpServers": {
    "papergraph": {
      "url": "${window.location.origin}/mcp/sse",
      "headers": {
        "Authorization": "Bearer ${created.token}"
      }
    }
  }
}`}
            </pre>
          </details>
          <details className="text-xs text-slate-600">
            <summary className="cursor-pointer font-medium">
              Use it with Claude Code
            </summary>
            <pre className="mt-2 bg-slate-50 border border-slate-200 rounded p-2 overflow-x-auto text-[11px]">
{`claude mcp add papergraph ${window.location.origin}/mcp/sse \\
  --transport sse \\
  --header "Authorization: Bearer ${created.token}"`}
            </pre>
          </details>
          <div className="flex justify-end">
            <button onClick={close} className="btn btn-primary">
              I've saved it
            </button>
          </div>
        </div>
      ) : (
        <form onSubmit={onSubmit} className="space-y-3">
          <p className="text-xs text-slate-500">
            Create a non-human account that joins this graph and authenticates
            with its own API token. Use it for Claude Desktop, Claude Code,
            Codex, Cursor — anything that speaks MCP.
          </p>
          <div>
            <label className="label">Name</label>
            <input
              className="input"
              placeholder="e.g. Codex agent"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </div>
          <div>
            <label className="label">Description (optional)</label>
            <input
              className="input"
              placeholder="What this agent is for"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          </div>
          <div>
            <label className="label">Role</label>
            <select
              className="input"
              value={role}
              onChange={(e) => setRole(e.target.value as GraphRole)}
            >
              <option value="viewer">Viewer (read + comment)</option>
              <option value="editor">Editor (full edit)</option>
            </select>
          </div>
          {error && <p className="text-xs text-red-600">{error}</p>}
          <div className="flex justify-end gap-2">
            <button type="button" onClick={close} className="btn btn-secondary">
              Cancel
            </button>
            <button className="btn btn-primary" disabled={busy || !name.trim()}>
              {busy ? "Creating…" : "Create agent"}
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
