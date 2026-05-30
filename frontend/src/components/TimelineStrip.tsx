import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { CanvasPaper } from "./GraphCanvas";

interface Props {
  papers: CanvasPaper[];
  selectedId: string | null;
  hoveredId: string | null;
  brushedIds: ReadonlySet<string>;
  onHover: (id: string | null) => void;
  onSelect: (id: string) => void;
  onBrush: (ids: Set<string>) => void;
}

const STRIP_HEIGHT = 60;
const PAD_X = 16;
const AXIS_Y = STRIP_HEIGHT - 16;
const DOT_R = 4;
const COLS = 5;
const COL_DX = 5;
const ROW_DY = 8;
const CLICK_DRAG_THRESHOLD = 4;

interface Dot {
  id: string;
  cx: number;
  cy: number;
  year: number;
  paper: CanvasPaper;
}

/**
 * Strip above the canvas: one dot per paper, positioned along an x-axis by
 * `paper.year`. Hover ↔ canvas highlight; click selects; horizontal drag
 * brushes a year range and selects every paper inside it.
 *
 * Papers without a `year` are skipped — they have no position on the axis.
 */
export function TimelineStrip({
  papers,
  selectedId,
  hoveredId,
  brushedIds,
  onHover,
  onSelect,
  onBrush,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [drag, setDrag] = useState<{ startX: number; endX: number } | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    const el = containerRef.current;
    const ro = new ResizeObserver(([entry]) => {
      setWidth(entry.contentRect.width);
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const datedPapers = useMemo(
    () => papers.filter((p): p is CanvasPaper & { year: number } => p.year != null),
    [papers]
  );

  const [minYear, maxYear] = useMemo(() => {
    if (datedPapers.length === 0) return [0, 0];
    let lo = Infinity;
    let hi = -Infinity;
    for (const p of datedPapers) {
      if (p.year < lo) lo = p.year;
      if (p.year > hi) hi = p.year;
    }
    return [lo, hi];
  }, [datedPapers]);

  const usableW = Math.max(1, width - PAD_X * 2);

  const yearToX = useCallback(
    (y: number) => {
      if (maxYear === minYear) return PAD_X + usableW / 2;
      const t = (y - minYear) / (maxYear - minYear);
      return PAD_X + t * usableW;
    },
    [minYear, maxYear, usableW]
  );

  const dots = useMemo<Dot[]>(() => {
    const byYear = new Map<number, CanvasPaper[]>();
    for (const p of datedPapers) {
      const arr = byYear.get(p.year);
      if (arr) arr.push(p);
      else byYear.set(p.year, [p]);
    }
    const out: Dot[] = [];
    for (const [year, ps] of byYear) {
      const baseX = yearToX(year);
      for (let i = 0; i < ps.length; i++) {
        const col = i % COLS;
        const row = Math.floor(i / COLS);
        out.push({
          id: ps[i].id,
          cx: baseX + (col - (COLS - 1) / 2) * COL_DX,
          cy: AXIS_Y - 10 - row * ROW_DY,
          year,
          paper: ps[i],
        });
      }
    }
    return out;
  }, [datedPapers, yearToX]);

  const years = useMemo(() => {
    if (datedPapers.length === 0) return [];
    const arr: number[] = [];
    for (let y = minYear; y <= maxYear; y++) arr.push(y);
    return arr;
  }, [minYear, maxYear, datedPapers]);

  // Decide tick label density so labels never overlap (rough budget: 40px/label).
  const labelStride = useMemo(() => {
    if (years.length <= 1 || usableW <= 1) return 1;
    const perLabel = usableW / years.length;
    if (perLabel >= 40) return 1;
    return Math.ceil(40 / perLabel);
  }, [years.length, usableW]);

  const liveBrushIds = useMemo<Set<string>>(() => {
    if (!drag || Math.abs(drag.endX - drag.startX) < CLICK_DRAG_THRESHOLD) {
      return new Set();
    }
    const x1 = Math.min(drag.startX, drag.endX);
    const x2 = Math.max(drag.startX, drag.endX);
    const s = new Set<string>();
    for (const d of dots) if (d.cx >= x1 && d.cx <= x2) s.add(d.id);
    return s;
  }, [drag, dots]);

  // Track drag with window-level listeners so user can release outside the strip.
  useEffect(() => {
    if (!drag) return;
    function onMove(e: MouseEvent) {
      if (!containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      setDrag((d) => (d ? { ...d, endX: e.clientX - rect.left } : d));
    }
    function onUp() {
      setDrag((d) => {
        if (!d) return null;
        if (Math.abs(d.endX - d.startX) < CLICK_DRAG_THRESHOLD) {
          onBrush(new Set());
        } else {
          const x1 = Math.min(d.startX, d.endX);
          const x2 = Math.max(d.startX, d.endX);
          const s = new Set<string>();
          for (const dot of dots) if (dot.cx >= x1 && dot.cx <= x2) s.add(dot.id);
          onBrush(s);
        }
        return null;
      });
    }
    window.addEventListener("mousemove", onMove);
    window.addEventListener("mouseup", onUp);
    return () => {
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [drag, dots, onBrush]);

  function handleBgMouseDown(e: React.MouseEvent<SVGSVGElement>) {
    const target = e.target as Element;
    if (target.closest("circle[data-paper-id]")) return;
    if (!containerRef.current) return;
    const rect = containerRef.current.getBoundingClientRect();
    const x = e.clientX - rect.left;
    setDrag({ startX: x, endX: x });
  }

  const showBrushRect = drag && Math.abs(drag.endX - drag.startX) >= CLICK_DRAG_THRESHOLD;
  const anyBrush = brushedIds.size > 0 || liveBrushIds.size > 0;

  if (datedPapers.length === 0) {
    return (
      <div
        className="border-b border-slate-200 bg-white px-4 flex items-center text-[11px] text-slate-400"
        style={{ height: STRIP_HEIGHT }}
      >
        Timeline unavailable — papers have no year
      </div>
    );
  }

  return (
    <div
      ref={containerRef}
      className="border-b border-slate-200 bg-white relative select-none"
      style={{ height: STRIP_HEIGHT }}
    >
      <svg
        width={width}
        height={STRIP_HEIGHT}
        onMouseDown={handleBgMouseDown}
        onMouseLeave={() => onHover(null)}
        className={drag ? "cursor-grabbing" : "cursor-crosshair"}
      >
        <line
          x1={PAD_X}
          y1={AXIS_Y}
          x2={width - PAD_X}
          y2={AXIS_Y}
          stroke="#cbd5e1"
          strokeWidth={1}
        />
        {years.map((y, i) => {
          const x = yearToX(y);
          const showLabel = i % labelStride === 0 || i === years.length - 1;
          return (
            <g key={y}>
              <line x1={x} y1={AXIS_Y} x2={x} y2={AXIS_Y + 4} stroke="#cbd5e1" strokeWidth={1} />
              {showLabel && (
                <text
                  x={x}
                  y={STRIP_HEIGHT - 3}
                  textAnchor="middle"
                  fontSize={9}
                  fill="#64748b"
                >
                  {y}
                </text>
              )}
            </g>
          );
        })}
        {showBrushRect && drag && (
          <rect
            x={Math.min(drag.startX, drag.endX)}
            y={2}
            width={Math.abs(drag.endX - drag.startX)}
            height={AXIS_Y - 2}
            fill="#0ea5e9"
            fillOpacity={0.08}
            stroke="#0ea5e9"
            strokeWidth={1}
          />
        )}
        {dots.map((d) => {
          const isSelected = d.id === selectedId;
          const isHovered = d.id === hoveredId;
          const isBrushed = liveBrushIds.has(d.id) || brushedIds.has(d.id);
          const dim = anyBrush && !isBrushed;
          const fill = d.paper.color || "#0f172a";
          let stroke: string | undefined;
          let r = DOT_R;
          if (isSelected) {
            stroke = "#0f172a";
            r = DOT_R + 2;
          } else if (isHovered) {
            stroke = "#0ea5e9";
            r = DOT_R + 1;
          } else if (isBrushed) {
            stroke = "#0ea5e9";
          }
          return (
            <circle
              key={d.id}
              data-paper-id={d.id}
              cx={d.cx}
              cy={d.cy}
              r={r}
              fill={fill}
              fillOpacity={dim ? 0.2 : 1}
              stroke={stroke}
              strokeWidth={stroke ? 1.5 : 0}
              onMouseEnter={() => onHover(d.id)}
              onMouseLeave={() => onHover(null)}
              onClick={(e) => {
                e.stopPropagation();
                onSelect(d.id);
              }}
              className="cursor-pointer"
            >
              <title>{`${d.paper.title}${d.year ? ` · ${d.year}` : ""}`}</title>
            </circle>
          );
        })}
      </svg>
    </div>
  );
}
