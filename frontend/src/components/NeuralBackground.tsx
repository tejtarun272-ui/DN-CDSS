/**
 * Decorative neural-network field for feature surfaces.
 *
 * Generated, not drawn by hand, and not an image
 * ---------------------------------------------
 * Nodes are placed by a small seeded PRNG and edges connect any pair within a
 * radius, so the graph looks organic without a designer positioning 40 circles.
 * The seed is fixed, which matters for two reasons: the layout is stable across
 * re-renders (a reshuffling background is distracting), and the DOM is
 * deterministic so a snapshot test cannot flake.
 *
 * Why SVG rather than canvas
 * -------------------------
 * At this node count SVG is cheaper: no requestAnimationFrame loop, no context
 * to manage, and the whole thing is inert once painted. Motion is CSS on a
 * handful of groups, which stays on the compositor and costs no main-thread time.
 * A canvas particle system would burn frames continuously to look the same.
 *
 * Accessibility and motion
 * -----------------------
 * `aria-hidden` throughout: this carries no information. Every animated element
 * is marked `motion-decorative`, which the reduced-motion rule in `index.css`
 * strips entirely rather than merely shortening.
 */

interface Node {
  x: number;
  y: number;
  r: number;
  delay: number;
}

/** Mulberry32. Small, fast, and good enough for scattering dots. */
function makeRandom(seed: number): () => number {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6d2b79f5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const WIDTH = 800;
const HEIGHT = 400;

function buildGraph(nodeCount: number, linkRadius: number) {
  const random = makeRandom(20260916);
  const nodes: Node[] = Array.from({ length: nodeCount }, () => ({
    x: random() * WIDTH,
    y: random() * HEIGHT,
    r: 1.4 + random() * 2.2,
    delay: random() * 4,
  }));

  const links: Array<{ a: Node; b: Node; length: number }> = [];
  // Iterated with explicit locals rather than repeated indexing: the project
  // compiles with `noUncheckedIndexedAccess`, so `nodes[i]` is `Node | undefined`.
  nodes.forEach((a, index) => {
    nodes.slice(index + 1).forEach((b) => {
      const length = Math.hypot(a.x - b.x, a.y - b.y);
      if (length < linkRadius) {
        links.push({ a, b, length });
      }
    });
  });
  return { nodes, links };
}

export function NeuralBackground({
  nodeCount = 34,
  linkRadius = 132,
  className = '',
}: {
  nodeCount?: number;
  linkRadius?: number;
  className?: string;
}) {
  const { nodes, links } = buildGraph(nodeCount, linkRadius);

  return (
    <div aria-hidden="true" className={`pointer-events-none absolute inset-0 overflow-hidden ${className}`}>
      {/* Two slow-drifting blooms give the flat gradient some depth. */}
      <div
        className="motion-decorative absolute -left-24 -top-32 h-80 w-80 rounded-full opacity-60 blur-3xl animate-drift"
        style={{ background: 'radial-gradient(circle, var(--hero-node), transparent 68%)' }}
      />
      <div
        className="motion-decorative absolute -bottom-40 right-0 h-96 w-96 rounded-full opacity-40 blur-3xl animate-drift"
        style={{
          background: 'radial-gradient(circle, var(--hero-link), transparent 70%)',
          animationDelay: '-11s',
        }}
      />

      <svg
        className="absolute inset-0 h-full w-full"
        preserveAspectRatio="xMidYMid slice"
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      >
        <g stroke="var(--hero-link)" strokeWidth="1">
          {links.map((link, index) => (
            <line
              key={`l${index}`}
              x1={link.a.x}
              x2={link.b.x}
              y1={link.a.y}
              y2={link.b.y}
              /* Longer edges fade out, so the graph reads as depth rather than a
                 uniform mesh. */
              strokeOpacity={1 - link.length / linkRadius}
            />
          ))}
        </g>

        {/*
          A few edges carry a travelling dash, suggesting signal flow. Kept to a
          subset: animating every edge turns the hero into a screensaver.
        */}
        <g stroke="var(--hero-node)" strokeWidth="1.4" strokeLinecap="round">
          {links
            .filter((_, index) => index % 7 === 0)
            .map((link, index) => (
              <line
                className="motion-decorative animate-dash"
                key={`p${index}`}
                strokeDasharray="2 22"
                strokeOpacity="0.5"
                style={{ animationDelay: `${index * 0.35}s` }}
                x1={link.a.x}
                x2={link.b.x}
                y1={link.a.y}
                y2={link.b.y}
              />
            ))}
        </g>

        <g fill="var(--hero-node)">
          {nodes.map((node, index) => (
            <circle
              className="motion-decorative animate-breathe"
              cx={node.x}
              cy={node.y}
              key={`n${index}`}
              r={node.r}
              style={{ animationDelay: `${node.delay}s` }}
            />
          ))}
        </g>
      </svg>
    </div>
  );
}

/**
 * Faint grid for secondary surfaces. Pure CSS, no elements, no animation - it is
 * texture rather than decoration and should not compete with content.
 */
export function GridTexture({ className = '' }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={`pointer-events-none absolute inset-0 ${className}`}
      style={{
        backgroundImage:
          'linear-gradient(to right, var(--line) 1px, transparent 1px), linear-gradient(to bottom, var(--line) 1px, transparent 1px)',
        backgroundSize: '48px 48px',
        maskImage: 'radial-gradient(ellipse 70% 60% at 50% 0%, #000 40%, transparent 100%)',
        WebkitMaskImage:
          'radial-gradient(ellipse 70% 60% at 50% 0%, #000 40%, transparent 100%)',
        opacity: 0.5,
      }}
    />
  );
}
