import { FormEvent, useEffect, useState } from "react";
import { api } from "../lib/api";
import type { ApiToken, ApiTokenWithSecret } from "../lib/types";
import { Modal } from "../components/Modal";

function relativeTime(iso: string | null): string {
  if (!iso) return "Never";
  const ms = Date.now() - new Date(iso).getTime();
  const sec = Math.round(ms / 1000);
  if (sec < 60) return "just now";
  if (sec < 3600) return `${Math.round(sec / 60)} min ago`;
  if (sec < 86400) return `${Math.round(sec / 3600)} h ago`;
  return `${Math.round(sec / 86400)} d ago`;
}

export default function SettingsPage() {
  const [tokens, setTokens] = useState<ApiToken[]>([]);
  const [loading, setLoading] = useState(true);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [justCreated, setJustCreated] = useState<ApiTokenWithSecret | null>(null);
  const [copied, setCopied] = useState(false);

  async function refresh() {
    setLoading(true);
    try {
      setTokens(await api.listApiTokens());
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, []);

  async function onCreate(e: FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const created = await api.createApiToken(name.trim());
      setJustCreated(created);
      setName("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  async function onRevoke(id: string) {
    if (!confirm("Revoke this token? Any agent using it will stop working immediately.")) return;
    await api.revokeApiToken(id);
    await refresh();
  }

  async function onCopy() {
    if (!justCreated) return;
    try {
      await navigator.clipboard.writeText(justCreated.token);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      /* ignore */
    }
  }

  return (
    <div className="max-w-3xl mx-auto p-6 space-y-6">
      <header>
        <h1 className="text-lg font-semibold">Settings</h1>
        <p className="text-sm text-slate-500">
          Long-lived API tokens for AI agents (Claude Desktop, Claude Code, Codex, etc.).
          Tokens grant the same access you have; treat them like passwords.
        </p>
      </header>

      <section className="card p-5 space-y-4">
        <h2 className="text-base font-semibold">API tokens</h2>

        <form onSubmit={onCreate} className="flex gap-2 items-end">
          <div className="flex-1">
            <label className="label">Token name</label>
            <input
              className="input"
              placeholder="e.g. Claude Desktop on laptop"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
            />
          </div>
          <button className="btn btn-primary" disabled={busy || !name.trim()}>
            {busy ? "Creating…" : "Create token"}
          </button>
        </form>
        {error && <p className="text-sm text-red-600">{error}</p>}

        {loading ? (
          <p className="text-sm text-slate-400">Loading…</p>
        ) : tokens.length === 0 ? (
          <p className="text-sm text-slate-500">
            No tokens yet. Create one above and use it in your MCP client config.
          </p>
        ) : (
          <ul className="divide-y divide-slate-200 border border-slate-200 rounded">
            {tokens.map((t) => (
              <li key={t.id} className="p-3 flex items-center gap-3 text-sm">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-medium truncate">{t.name}</span>
                    <code className="text-[11px] text-slate-500 bg-slate-50 px-1 rounded">
                      pgrph_{t.token_prefix}…
                    </code>
                    {t.revoked_at && (
                      <span className="text-[10px] uppercase tracking-wide bg-red-100 text-red-700 rounded px-1.5 py-0.5">
                        revoked
                      </span>
                    )}
                  </div>
                  <div className="text-xs text-slate-500 mt-0.5">
                    Created {new Date(t.created_at).toLocaleDateString()} · last used{" "}
                    {relativeTime(t.last_used_at)}
                  </div>
                </div>
                {!t.revoked_at && (
                  <button
                    onClick={() => onRevoke(t.id)}
                    className="text-red-600 hover:underline text-xs"
                  >
                    Revoke
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <Modal
        open={justCreated !== null}
        onClose={() => setJustCreated(null)}
        title="Save your new token"
      >
        {justCreated && (
          <div className="space-y-3 text-sm">
            <p className="text-amber-700 bg-amber-50 border border-amber-200 rounded p-2 text-xs">
              Copy this now — you won't see the full token again. Storing only its
              SHA-256 hash on the server is what makes revocation possible.
            </p>
            <div className="flex gap-2">
              <input
                readOnly
                value={justCreated.token}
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
        "Authorization": "Bearer ${justCreated.token}"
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
  --header "Authorization: Bearer ${justCreated.token}"`}
              </pre>
            </details>
            <div className="flex justify-end">
              <button onClick={() => setJustCreated(null)} className="btn btn-primary">
                I've saved it
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
