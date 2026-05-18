import { FormEvent, useEffect, useState } from "react";
import { api } from "../lib/api";
import type { AgentTokenRotated, GraphMembership, GraphRole } from "../lib/types";
import { AddAgentModal } from "./AddAgentModal";
import { Modal } from "./Modal";

interface Props {
  graphId: string;
  ownerId: string;
  myRole: GraphRole;
  myUserId: string;
  onLeft: () => void;
}

export function MembersPanel({ graphId, ownerId, myRole, myUserId, onLeft }: Props) {
  const [members, setMembers] = useState<GraphMembership[]>([]);
  const [loading, setLoading] = useState(false);
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<GraphRole>("editor");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [agentModalOpen, setAgentModalOpen] = useState(false);
  const [rotatedToken, setRotatedToken] = useState<AgentTokenRotated | null>(null);

  const isOwner = myRole === "owner";

  async function refresh() {
    setLoading(true);
    try {
      setMembers(await api.listMembers(graphId));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    refresh();
  }, [graphId]);

  async function onAdd(e: FormEvent) {
    e.preventDefault();
    if (!email.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.addMember(graphId, email.trim().toLowerCase(), role);
      setEmail("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed");
    } finally {
      setBusy(false);
    }
  }

  async function onChangeRole(userId: string, nextRole: GraphRole) {
    await api.changeMemberRole(graphId, userId, nextRole);
    await refresh();
  }

  async function onRemove(m: GraphMembership) {
    const verb = m.kind === "agent" ? "Delete this agent and revoke its tokens?" : "Remove this member?";
    if (!confirm(verb)) return;
    if (m.kind === "agent") {
      await api.removeAgent(graphId, m.user_id);
    } else {
      await api.removeMember(graphId, m.user_id);
    }
    await refresh();
  }

  async function onRotate(userId: string) {
    if (!confirm("Rotate this agent's token? The previous token will stop working immediately.")) return;
    const r = await api.rotateAgentToken(graphId, userId);
    setRotatedToken(r);
  }

  async function onLeave() {
    if (!confirm("Leave this graph? You'll lose access until re-invited.")) return;
    await api.leaveGraph(graphId);
    onLeft();
  }

  return (
    <div className="card p-3 space-y-2">
      <div className="flex items-center justify-between">
        <h3 className="text-sm font-semibold">Members</h3>
        <span className="text-xs text-slate-500">{members.length}</span>
      </div>

      {loading ? (
        <p className="text-xs text-slate-400">Loading…</p>
      ) : (
        <ul className="space-y-1">
          {members.map((m) => {
            const isThemselves = m.user_id === myUserId;
            const isOwnerRow = m.user_id === ownerId;
            const isAgent = m.kind === "agent";
            return (
              <li
                key={m.user_id}
                className={`flex items-center gap-2 text-xs border rounded p-1.5 ${
                  isAgent ? "bg-violet-50 border-violet-200" : "border-slate-200"
                }`}
              >
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-1">
                    {isAgent && (
                      <span className="text-[9px] uppercase tracking-wide bg-violet-600 text-white rounded px-1 py-[1px]">
                        agent
                      </span>
                    )}
                    <span className="font-medium truncate">{m.display_name}</span>
                  </div>
                  <div className="text-slate-500 truncate text-[10px]">
                    {isAgent ? (m.description || "Agent identity") : m.email}
                  </div>
                </div>
                {isOwner && !isOwnerRow ? (
                  <select
                    className="input py-0.5 text-[11px] w-20"
                    value={m.role}
                    onChange={(e) =>
                      onChangeRole(m.user_id, e.target.value as GraphRole)
                    }
                  >
                    <option value="viewer">viewer</option>
                    <option value="editor">editor</option>
                  </select>
                ) : (
                  <span className="text-[10px] uppercase tracking-wide bg-slate-100 text-slate-600 rounded px-1.5 py-0.5">
                    {m.role}
                  </span>
                )}
                {isOwner && isAgent && (
                  <button
                    onClick={() => onRotate(m.user_id)}
                    className="text-violet-700 hover:underline text-[10px]"
                    title="Generate a new token, revoke the previous one"
                  >
                    Rotate
                  </button>
                )}
                {isOwner && !isOwnerRow && (
                  <button
                    onClick={() => onRemove(m)}
                    className="text-red-600 hover:underline text-[10px]"
                  >
                    {isAgent ? "Delete" : "Remove"}
                  </button>
                )}
                {isThemselves && !isOwnerRow && !isAgent && (
                  <button
                    onClick={onLeave}
                    className="text-red-600 hover:underline text-[10px]"
                  >
                    Leave
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}

      {isOwner && (
        <>
          <form onSubmit={onAdd} className="space-y-2 pt-2 border-t border-slate-200">
            <input
              className="input text-xs"
              type="email"
              placeholder="Invite human by email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
            />
            <div className="flex gap-2">
              <select
                className="input text-xs flex-1"
                value={role}
                onChange={(e) => setRole(e.target.value as GraphRole)}
              >
                <option value="viewer">Viewer</option>
                <option value="editor">Editor</option>
              </select>
              <button
                className="btn btn-primary text-xs"
                disabled={busy || !email.trim()}
              >
                {busy ? "…" : "Invite"}
              </button>
            </div>
            {error && <p className="text-xs text-red-600">{error}</p>}
          </form>

          <button
            type="button"
            onClick={() => setAgentModalOpen(true)}
            className="btn btn-secondary text-xs w-full mt-1"
          >
            + Add AI agent
          </button>
        </>
      )}

      <AddAgentModal
        open={agentModalOpen}
        onClose={() => setAgentModalOpen(false)}
        graphId={graphId}
        onCreated={refresh}
      />

      <Modal
        open={rotatedToken !== null}
        onClose={() => setRotatedToken(null)}
        title="New agent token"
      >
        {rotatedToken && (
          <div className="space-y-2 text-sm">
            <p className="text-amber-700 bg-amber-50 border border-amber-200 rounded p-2 text-xs">
              The previous token has been revoked. Copy the new one — you won't see it again.
            </p>
            <div className="flex gap-2">
              <input
                readOnly
                value={rotatedToken.token}
                className="input font-mono text-[11px]"
                onFocus={(e) => e.currentTarget.select()}
              />
              <button
                onClick={() => navigator.clipboard.writeText(rotatedToken.token)}
                className="btn btn-secondary"
              >
                Copy
              </button>
            </div>
            <div className="flex justify-end">
              <button onClick={() => setRotatedToken(null)} className="btn btn-primary">
                Done
              </button>
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
