/**
 * Interactive concept graph.
 *
 * Layout: grouped circular, not a physics simulation
 * -------------------------------------------------
 * Nodes sit on one ring, ordered by entity type, with edges drawn as quadratic
 * curves bowed toward the centre. Three reasons over a force-directed layout:
 *
 * * it is **deterministic** - the same data always draws the same picture, so a
 *   screenshot in a dissertation is reproducible and a snapshot test cannot flake;
 * * it needs **no dependency and no animation loop** - a force simulation would
 *   mean either d3-force or hand-rolled physics running rAF for seconds;
 * * grouping by entity type is **legible**: a reader can see at a glance that
 *   symptoms connect to screening items, which a hairball does not show.
 *
 * The trade-off is honest: a ring cannot convey clusters as vividly as a force
 * layout. Clusters are conveyed by the grouping arcs and colour instead.
 *
 * Every edge is evidence, which is the whole point
 * ----------------------------------------------
 * Edge opacity and dashing encode `strength`: solid for `sourced` edges (a citable
 * document or the active ruleset) and dashed for `classification` edges (the
 * terminology puts both concepts in one semantic group). A reader can therefore
 * tell a documented relationship from a filing decision, and selecting a node
 * lists the evidence behind each of its connections.
 *
 * Nothing here infers a relationship. The backend refuses to draw embedding
 * proximity as an edge, and this component draws only what it is given.
 */

import { useMemo, useState } from 'react';

import { humaniseKey } from '@/lib/format';
import type { ConceptGraph as ConceptGraphData, GraphEdge, GraphNode } from '@/lib/types';

const SIZE = 720;
const CENTRE = SIZE / 2;
const RADIUS = SIZE / 2 - 96;

/** Entity-type order around the ring. Related types sit next to each other so the
 *  commonest edges are short. Unlisted types follow, alphabetically. */
const TYPE_ORDER = [
  'SYMPTOM',
  'SCREENING_ITEM',
  'RED_FLAG',
  'BODY_LOCATION',
  'SEVERITY',
  'FREQUENCY',
  'TEMPORAL_PATTERN',
  'AGGRAVATING_FACTOR',
  'RISK_FACTOR',
  'MEDICAL_HISTORY',
  'CLINICAL_CONCEPT',
];

/** Colour per entity type, from the chart palette so it themes correctly. */
const TYPE_COLOUR: Record<string, string> = {
  SYMPTOM: 'var(--accent)',
  SCREENING_ITEM: 'var(--info-ink)',
  RED_FLAG: 'var(--danger-ink)',
  BODY_LOCATION: 'var(--ok-ink)',
  RISK_FACTOR: 'var(--warn-ink)',
  MEDICAL_HISTORY: 'var(--warn-ink)',
  CLINICAL_CONCEPT: 'var(--muted)',
};

function colourFor(entityType: string): string {
  return TYPE_COLOUR[entityType] ?? 'var(--faint)';
}

interface Placed extends GraphNode {
  x: number;
  y: number;
  angle: number;
  degree: number;
}

/**
 * Place nodes on the ring, grouped by entity type.
 *
 * Exported so the ordering rule can be asserted directly rather than by reading
 * SVG coordinates out of the DOM.
 */
export function layoutNodes(nodes: GraphNode[], edges: GraphEdge[]): Placed[] {
  const degree = new Map<string, number>();
  for (const edge of edges) {
    degree.set(edge.source, (degree.get(edge.source) ?? 0) + 1);
    degree.set(edge.target, (degree.get(edge.target) ?? 0) + 1);
  }

  const rank = (type: string) => {
    const index = TYPE_ORDER.indexOf(type);
    return index === -1 ? TYPE_ORDER.length : index;
  };

  const ordered = [...nodes].sort((a, b) => {
    const byType = rank(a.entity_type) - rank(b.entity_type);
    if (byType !== 0) return byType;
    if (a.entity_type !== b.entity_type) return a.entity_type.localeCompare(b.entity_type);
    // Within a type, best-connected first, so hubs are easy to find.
    const byDegree = (degree.get(b.concept_key) ?? 0) - (degree.get(a.concept_key) ?? 0);
    if (byDegree !== 0) return byDegree;
    return a.concept_key.localeCompare(b.concept_key);
  });

  return ordered.map((node, index) => {
    // -90deg start puts the first group at the top, which reads as the beginning.
    const angle = (index / ordered.length) * Math.PI * 2 - Math.PI / 2;
    return {
      ...node,
      angle,
      x: CENTRE + RADIUS * Math.cos(angle),
      y: CENTRE + RADIUS * Math.sin(angle),
      degree: degree.get(node.concept_key) ?? 0,
    };
  });
}

/** Curve bowed toward the centre, so parallel chords stay distinguishable. */
function edgePath(from: Placed, to: Placed): string {
  const bow = 0.42;
  const controlX = CENTRE + (from.x + to.x - 2 * CENTRE) * bow;
  const controlY = CENTRE + (from.y + to.y - 2 * CENTRE) * bow;
  return `M${from.x.toFixed(1)},${from.y.toFixed(1)} Q${controlX.toFixed(1)},${controlY.toFixed(1)} ${to.x.toFixed(1)},${to.y.toFixed(1)}`;
}

export function ConceptGraph({ graph }: { graph: ConceptGraphData }) {
  const [selected, setSelected] = useState<string | null>(null);
  const [hidden, setHidden] = useState<Set<string>>(new Set());

  const visibleEdges = useMemo(
    () => graph.edges.filter((edge) => !hidden.has(edge.kind)),
    [graph.edges, hidden],
  );
  const placed = useMemo(() => layoutNodes(graph.nodes, visibleEdges), [graph.nodes, visibleEdges]);
  const byKey = useMemo(
    () => new Map(placed.map((node) => [node.concept_key, node])),
    [placed],
  );

  const strengthOf = useMemo(() => {
    const map = new Map<string, string>();
    for (const kind of graph.edge_kinds) map.set(kind.kind, kind.strength);
    return map;
  }, [graph.edge_kinds]);

  /** Edges touching the selected node, with the node at the other end. */
  const connections = useMemo(() => {
    if (!selected) return [];
    return visibleEdges
      .filter((edge) => edge.source === selected || edge.target === selected)
      .map((edge) => ({
        edge,
        other: byKey.get(edge.source === selected ? edge.target : edge.source),
      }))
      .filter((entry) => entry.other !== undefined);
  }, [selected, visibleEdges, byKey]);

  const selectedNode = selected ? byKey.get(selected) : undefined;
  const neighbourKeys = useMemo(
    () => new Set(connections.map((entry) => entry.other!.concept_key)),
    [connections],
  );

  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
      <div className="card overflow-hidden">
        <div className="card-header">
          <div className="min-w-0">
            <h3 className="text-sm font-bold text-ink">Concept relationships</h3>
            <p className="mt-0.5 text-xs leading-relaxed text-muted">
              {placed.length} concepts, {visibleEdges.length} relationships. Select a concept to
              see what connects it and why.
            </p>
          </div>
        </div>

        {/* Edge-kind legend doubles as a filter. */}
        <div className="border-b border-line-soft px-5 py-3">
          <ul className="flex flex-wrap gap-2">
            {graph.edge_kinds.map((kind) => {
              const isHidden = hidden.has(kind.kind);
              return (
                <li key={kind.kind}>
                  <button
                    aria-pressed={!isHidden}
                    className={`flex items-center gap-2 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-colors ${
                      isHidden
                        ? 'border-line bg-transparent text-faint'
                        : 'border-line-strong bg-subtle text-ink-soft'
                    }`}
                    onClick={() =>
                      setHidden((current) => {
                        const next = new Set(current);
                        if (next.has(kind.kind)) next.delete(kind.kind);
                        else next.add(kind.kind);
                        return next;
                      })
                    }
                    title={kind.description}
                    type="button"
                  >
                    <svg aria-hidden="true" className="h-2.5 w-6 shrink-0" viewBox="0 0 24 4">
                      <line
                        stroke="currentColor"
                        strokeDasharray={kind.strength === 'sourced' ? undefined : '4 3'}
                        strokeWidth="2"
                        x1="0"
                        x2="24"
                        y1="2"
                        y2="2"
                      />
                    </svg>
                    {kind.label}
                  </button>
                </li>
              );
            })}
          </ul>
          <p className="mt-2 text-[11px] leading-relaxed text-muted">
            Solid lines come from a citable source. Dashed lines are a terminology
            classification, not a documented relationship.
          </p>
        </div>

        <div className="card-body">
          <svg
            className="h-auto w-full"
            role="img"
            aria-label={`Concept graph with ${placed.length} concepts and ${visibleEdges.length} relationships`}
            viewBox={`0 0 ${SIZE} ${SIZE}`}
          >
            {/* Edges first, so nodes sit above them. */}
            <g fill="none">
              {visibleEdges.map((edge, index) => {
                const from = byKey.get(edge.source);
                const to = byKey.get(edge.target);
                if (!from || !to) return null;
                const isTouching =
                  selected !== null && (edge.source === selected || edge.target === selected);
                const dimmed = selected !== null && !isTouching;
                return (
                  <path
                    d={edgePath(from, to)}
                    key={`${edge.source}-${edge.target}-${edge.kind}-${index}`}
                    stroke={isTouching ? 'var(--accent)' : 'var(--line-strong)'}
                    strokeDasharray={
                      strengthOf.get(edge.kind) === 'sourced' ? undefined : '5 4'
                    }
                    strokeOpacity={dimmed ? 0.12 : isTouching ? 0.85 : 0.4}
                    strokeWidth={isTouching ? 2 : 1}
                  />
                );
              })}
            </g>

            <g>
              {placed.map((node) => {
                const isSelected = node.concept_key === selected;
                const isNeighbour = neighbourKeys.has(node.concept_key);
                const dimmed = selected !== null && !isSelected && !isNeighbour;
                // Radius reflects how many surface forms the terminology holds, a
                // real quantity - not an importance score.
                const radius = 4 + Math.min(6, Math.sqrt(node.variant_count));
                const labelAngle = (node.angle * 180) / Math.PI;
                const flip = labelAngle > 90 || labelAngle < -90;
                return (
                  <g
                    className="cursor-pointer"
                    key={node.concept_key}
                    onClick={() => setSelected(isSelected ? null : node.concept_key)}
                    opacity={dimmed ? 0.25 : 1}
                  >
                    <circle
                      cx={node.x}
                      cy={node.y}
                      fill={colourFor(node.entity_type)}
                      r={isSelected ? radius + 3 : radius}
                      stroke="var(--surface)"
                      strokeWidth="2"
                    />
                    {/* Labels only for hubs and the current selection: 84 labels at
                        once is unreadable, and hiding all of them makes the graph
                        decorative. */}
                    {isSelected || isNeighbour || node.degree >= 6 ? (
                      <text
                        fill={isSelected ? 'var(--ink)' : 'var(--muted)'}
                        fontSize="10"
                        fontWeight={isSelected ? 700 : 500}
                        textAnchor={flip ? 'end' : 'start'}
                        transform={`translate(${node.x},${node.y}) rotate(${
                          flip ? labelAngle + 180 : labelAngle
                        })`}
                        x={flip ? -(radius + 5) : radius + 5}
                        y={3}
                      >
                        {node.label_en.length > 26
                          ? `${node.label_en.slice(0, 25)}\u2026`
                          : node.label_en}
                      </text>
                    ) : null}
                  </g>
                );
              })}
            </g>
          </svg>
        </div>
      </div>

      {/* ------------------------------------------------------- detail panel */}
      <aside className="space-y-4 lg:sticky lg:top-28 lg:self-start">
        {selectedNode ? (
          <section aria-live="polite" className="card">
            <div className="card-header">
              <div className="min-w-0">
                <span
                  className="badge mb-1.5"
                  style={{
                    backgroundColor: 'var(--subtle)',
                    color: colourFor(selectedNode.entity_type),
                  }}
                >
                  {humaniseKey(selectedNode.entity_type)}
                </span>
                <h3 className="text-sm font-bold text-ink">{selectedNode.label_en}</h3>
                {selectedNode.label_hi ? (
                  <p className="mt-0.5 text-xs text-muted" lang="hi">
                    {selectedNode.label_hi}
                  </p>
                ) : null}
              </div>
            </div>
            <div className="card-body space-y-3.5">
              {selectedNode.description ? (
                <p className="text-xs leading-relaxed text-muted">{selectedNode.description}</p>
              ) : null}

              <dl className="grid grid-cols-2 gap-2 text-xs">
                <div className="rounded-lg bg-subtle px-2.5 py-2">
                  <dt className="text-muted">Surface forms</dt>
                  <dd className="mt-0.5 font-semibold tabular-nums text-ink">
                    {selectedNode.variant_count}
                  </dd>
                </div>
                <div className="rounded-lg bg-subtle px-2.5 py-2">
                  <dt className="text-muted">Connections</dt>
                  <dd className="mt-0.5 font-semibold tabular-nums text-ink">
                    {connections.length}
                  </dd>
                </div>
              </dl>

              {selectedNode.languages.length > 0 ? (
                <div>
                  <p className="eyebrow mb-1.5">Recognised in</p>
                  <ul className="flex flex-wrap gap-1.5">
                    {selectedNode.languages.map((language) => (
                      <li className="badge bg-subtle text-muted" key={language}>
                        {language}
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {/* Sourced documents naming this concept. */}
              {selectedNode.documents?.length ? (
                <div>
                  <p className="eyebrow mb-1.5">Named in sources</p>
                  <ul className="space-y-1.5">
                    {selectedNode.documents.map((document) => (
                      <li className="text-xs leading-relaxed" key={document.doc_key}>
                        <span className="font-medium text-ink-soft">{document.title}</span>
                        <span className="text-muted"> &middot; {document.organization}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {/* The point of the whole component: why is this connected? */}
              {connections.length > 0 ? (
                <div>
                  <p className="eyebrow mb-1.5">Related concepts, and why</p>
                  <ul className="space-y-2">
                    {connections.map(({ edge, other }) => (
                      <li
                        className="rounded-lg border border-line-soft p-2.5"
                        key={`${edge.kind}-${other!.concept_key}`}
                      >
                        <button
                          className="text-left text-xs font-semibold text-accent-ink hover:underline"
                          onClick={() => setSelected(other!.concept_key)}
                          type="button"
                        >
                          {other!.label_en}
                        </button>
                        <p className="mt-0.5 text-[11px] leading-relaxed text-muted">
                          {edge.label}
                        </p>
                        {/* Verifiable provenance for this specific edge. */}
                        <p className="mt-1 font-mono text-[10px] leading-relaxed text-faint">
                          {edge.evidence.join(', ')}
                        </p>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}

              <button
                className="btn-ghost w-full text-xs"
                onClick={() => setSelected(null)}
                type="button"
              >
                Clear selection
              </button>
            </div>
          </section>
        ) : (
          <section className="card">
            <div className="card-body">
              <p className="text-sm font-semibold text-ink">Select a concept</p>
              <p className="mt-1 text-xs leading-relaxed text-muted">
                Choose any node to see its surface forms, the sources that name it, and every
                concept it connects to with the evidence for each connection.
              </p>
            </div>
          </section>
        )}

        <p className="rounded-xl border border-line-soft bg-subtle p-3.5 text-[11px] leading-relaxed text-muted">
          {graph.provenance}
        </p>

        {graph.notes.length > 0 ? (
          <ul className="space-y-1.5">
            {graph.notes.map((note) => (
              <li className="text-[11px] leading-relaxed text-muted" key={note}>
                {note}
              </li>
            ))}
          </ul>
        ) : null}
      </aside>
    </div>
  );
}
