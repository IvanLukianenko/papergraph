import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Background,
  Controls,
  MarkerType,
  MiniMap,
  ReactFlow,
  ReactFlowProvider,
  addEdge,
  applyEdgeChanges,
  applyNodeChanges,
  type Connection,
  type Edge as RFEdge,
  type EdgeChange,
  type Node as RFNode,
  type NodeChange,
} from "@xyflow/react";
import { PaperNode } from "./PaperNode";
import type { Edge, EdgeKind, Paper, PublicPaper } from "../lib/types";

/**
 * Structural subset the canvas + PaperNode actually read. Both `Paper`
 * (logged-in members) and `PublicPaper` (anonymous share viewers) satisfy
 * this — internal-only annotation fields (`notes`, `methodology_summary`,
 * etc.) are NEVER read by the canvas itself, so widening here lets the
 * public share page reuse the same canvas component without leaking
 * internal-paper types into the wire.
 */
export type CanvasPaper = Paper | PublicPaper;

const nodeTypes = { paper: PaperNode };

const EDGE_STYLES: Record<EdgeKind, { stroke: string; dasharray?: string }> = {
  cites: { stroke: "#0f172a" },
  related: { stroke: "#64748b", dasharray: "4 3" },
  contradicts: { stroke: "#dc2626" },
  extends: { stroke: "#2563eb" },
  custom: { stroke: "#7c3aed", dasharray: "2 3" },
};

interface NodeMeta {
  citesIn: number;
  citesInMax: number;
}

/** Shape we read off a node's `data` field to decide whether to spread. */
interface PaperNodeDataLike {
  paper: CanvasPaper;
  citesIn?: number;
  citesInMax?: number;
  hovered?: boolean;
  brushed?: boolean;
  dimmed?: boolean;
}

interface HighlightState {
  hovered: boolean;
  brushed: boolean;
  /** True iff a brush is active *somewhere* and this node falls outside it. */
  dimmed: boolean;
}

function paperToNode(p: CanvasPaper, meta: NodeMeta, hl: HighlightState): RFNode {
  return {
    id: p.id,
    type: "paper",
    position: { x: p.x, y: p.y },
    data: {
      paper: p,
      citesIn: meta.citesIn,
      citesInMax: meta.citesInMax,
      hovered: hl.hovered,
      brushed: hl.brushed,
      dimmed: hl.dimmed,
    },
  };
}

function edgeToRF(e: Edge): RFEdge {
  const s = EDGE_STYLES[e.kind] ?? EDGE_STYLES.related;
  return {
    id: e.id,
    source: e.source_id,
    target: e.target_id,
    label: e.label || (e.kind !== "related" ? e.kind : undefined),
    style: { stroke: s.stroke, strokeDasharray: s.dasharray },
    labelStyle: { fontSize: 10, fill: s.stroke },
    markerEnd: { type: MarkerType.ArrowClosed, color: s.stroke },
  };
}

/**
 * Shallow-compare the RF-edge surface produced by `edgeToRF`. Used to keep
 * stable references when an edge's underlying data hasn't actually changed,
 * so React Flow's per-edge memoization can skip re-rendering it.
 *
 * NOTE: must mirror the fields produced by `edgeToRF`. If `edgeToRF` grows
 * a new field, add it here too.
 */
function shallowEqualRf(a: RFEdge, b: RFEdge): boolean {
  if (a === b) return true;
  if (a.id !== b.id) return false;
  if (a.source !== b.source) return false;
  if (a.target !== b.target) return false;
  if (a.label !== b.label) return false;
  const as = a.style ?? {};
  const bs = b.style ?? {};
  if (as.stroke !== bs.stroke) return false;
  if (as.strokeDasharray !== bs.strokeDasharray) return false;
  const al = (a.labelStyle ?? {}) as { fontSize?: number; fill?: string };
  const bl = (b.labelStyle ?? {}) as { fontSize?: number; fill?: string };
  if (al.fontSize !== bl.fontSize) return false;
  if (al.fill !== bl.fill) return false;
  const am = (a.markerEnd ?? {}) as { type?: string; color?: string };
  const bm = (b.markerEnd ?? {}) as { type?: string; color?: string };
  if (am.type !== bm.type) return false;
  if (am.color !== bm.color) return false;
  return true;
}

interface Props {
  papers: CanvasPaper[];
  edges: Edge[];
  selectedId: string | null;
  onSelect: (kind: "paper" | "edge" | null, id: string | null) => void;
  onNodeMoved?: (id: string, x: number, y: number) => void;
  onConnect?: (sourceId: string, targetId: string) => void;
  readOnly?: boolean;
  /** Cross-component hover (e.g. from TimelineStrip). Null = nothing hovered. */
  hoveredId?: string | null;
  /** Multi-select set from the timeline brush. Empty = no brush active. */
  brushedIds?: ReadonlySet<string>;
  /** Notify parent when the user hovers a node on the canvas itself. */
  onNodeHover?: (id: string | null) => void;
}

function Inner({
  papers,
  edges,
  selectedId,
  onSelect,
  onNodeMoved,
  onConnect,
  readOnly = false,
  hoveredId = null,
  brushedIds,
  onNodeHover,
}: Props) {
  // In-degree by `cites` edge — drives "fundamental paper" highlighting.
  const inDegrees = useMemo(() => {
    const m = new Map<string, number>();
    for (const e of edges) {
      if (e.kind !== "cites") continue;
      m.set(e.target_id, (m.get(e.target_id) ?? 0) + 1);
    }
    return m;
  }, [edges]);
  const citesInMax = useMemo(() => {
    let max = 0;
    for (const v of inDegrees.values()) if (v > max) max = v;
    return max;
  }, [inDegrees]);
  const metaFor = useCallback(
    (id: string): NodeMeta => ({
      citesIn: inDegrees.get(id) ?? 0,
      citesInMax,
    }),
    [inDegrees, citesInMax]
  );

  const brushSize = brushedIds ? brushedIds.size : 0;
  const hlFor = useCallback(
    (id: string): HighlightState => {
      const brushed = brushedIds ? brushedIds.has(id) : false;
      return {
        hovered: hoveredId != null && id === hoveredId,
        brushed,
        dimmed: brushSize > 0 && !brushed,
      };
    },
    [hoveredId, brushedIds, brushSize]
  );

  const [nodes, setNodes] = useState<RFNode[]>(() =>
    papers.map((p) => paperToNode(p, metaFor(p.id), hlFor(p.id)))
  );
  const [rfEdges, setRfEdges] = useState<RFEdge[]>(() => edges.map(edgeToRF));

  const dragEnd = useRef<Map<string, { x: number; y: number }>>(new Map());

  useEffect(() => {
    setNodes((prev) => {
      const existing = new Map(prev.map((n) => [n.id, n]));
      return papers.map((p) => {
        const meta = metaFor(p.id);
        const hl = hlFor(p.id);
        const data = {
          paper: p,
          citesIn: meta.citesIn,
          citesInMax: meta.citesInMax,
          hovered: hl.hovered,
          brushed: hl.brushed,
          dimmed: hl.dimmed,
        };
        const old = existing.get(p.id);
        if (!old) return paperToNode(p, meta, hl);
        // Skip the spread when nothing visible changed so React Flow can
        // bail out of the per-node render.
        const od = old.data as unknown as PaperNodeDataLike;
        if (
          od.paper === p &&
          od.citesIn === meta.citesIn &&
          od.citesInMax === meta.citesInMax &&
          od.hovered === hl.hovered &&
          od.brushed === hl.brushed &&
          od.dimmed === hl.dimmed
        ) {
          return old;
        }
        return { ...old, data };
      });
    });
  }, [papers, metaFor, hlFor]);

  useEffect(() => {
    // Preserve reference identity for unchanged edges so React Flow's per-edge
    // memoization can skip re-rendering them. We only construct a fresh RF edge
    // for ids we haven't seen before, or whose `edgeToRF` output has actually
    // changed.
    setRfEdges((prev) => {
      const prevById = new Map(prev.map((e) => [e.id, e]));
      let changed = prev.length !== edges.length;
      const next = edges.map((e) => {
        const old = prevById.get(e.id);
        const candidate = edgeToRF(e);
        if (old && shallowEqualRf(old, candidate)) return old;
        changed = true;
        return candidate;
      });
      return changed ? next : prev;
    });
  }, [edges]);

  const onNodesChange = useCallback(
    (changes: NodeChange[]) => {
      setNodes((nds) => applyNodeChanges(changes, nds));
      for (const ch of changes) {
        if (ch.type === "position" && ch.position && ch.dragging === false) {
          dragEnd.current.set(ch.id, { x: ch.position.x, y: ch.position.y });
          if (onNodeMoved) onNodeMoved(ch.id, ch.position.x, ch.position.y);
        }
      }
    },
    [onNodeMoved]
  );

  const onEdgesChange = useCallback((changes: EdgeChange[]) => {
    setRfEdges((eds) => applyEdgeChanges(changes, eds));
  }, []);

  const handleConnect = useCallback(
    (c: Connection) => {
      if (!c.source || !c.target || c.source === c.target) return;
      setRfEdges((eds) => addEdge({ ...c, id: `tmp-${Date.now()}` }, eds));
      if (onConnect) onConnect(c.source, c.target);
    },
    [onConnect]
  );

  const styledEdges = useMemo(
    () =>
      rfEdges.map((e) =>
        e.id === selectedId
          ? { ...e, style: { ...e.style, strokeWidth: 3 } }
          : e
      ),
    [rfEdges, selectedId]
  );

  // Only spread a node when its selection state actually flips so that
  // unchanged nodes keep their reference identity. React Flow's per-node
  // memoization compares by reference, so this lets it skip re-rendering
  // nodes whose selection didn't change on every parent update.
  const styledNodes = useMemo(
    () =>
      nodes.map((n) => {
        const isSelected = n.id === selectedId;
        return n.selected === isSelected ? n : { ...n, selected: isSelected };
      }),
    [nodes, selectedId]
  );

  return (
    <ReactFlow
      nodes={styledNodes}
      edges={styledEdges}
      nodeTypes={nodeTypes}
      onNodesChange={onNodesChange}
      onEdgesChange={onEdgesChange}
      onConnect={readOnly ? undefined : handleConnect}
      onNodeClick={(_, n) => onSelect("paper", n.id)}
      onEdgeClick={(_, e) => onSelect("edge", e.id)}
      onPaneClick={() => onSelect(null, null)}
      onNodeMouseEnter={onNodeHover ? (_, n) => onNodeHover(n.id) : undefined}
      onNodeMouseLeave={onNodeHover ? () => onNodeHover(null) : undefined}
      nodesDraggable={!readOnly}
      nodesConnectable={!readOnly}
      elementsSelectable
      fitView
      proOptions={{ hideAttribution: true }}
    >
      <Background gap={20} size={1} color="#e2e8f0" />
      <MiniMap pannable zoomable className="!bg-white !border !border-slate-200" />
      <Controls showInteractive={false} />
    </ReactFlow>
  );
}

export function GraphCanvas(props: Props) {
  return (
    <ReactFlowProvider>
      <Inner {...props} />
    </ReactFlowProvider>
  );
}
