import { useEffect, useState, type RefObject } from "react";

export interface BracketLink {
  from: number;
  to: number;
  done: boolean;
}

/** Garis penghubung antar match, dihitung dari posisi kartu di layar. */
export function BracketConnectors({
  container,
  links,
  gutter,
}: {
  container: RefObject<HTMLDivElement | null>;
  links: BracketLink[];
  /** Jika diisi, garis belok vertikal di `gutter` px sebelum kartu tujuan (menghindari menabrak kartu lain). */
  gutter?: number;
}) {
  const [lines, setLines] = useState<Array<{ d: string; done: boolean }>>([]);

  useEffect(() => {
    const root = container.current;
    if (!root) return;
    const card = (id: number) => root.querySelector<HTMLElement>(`[data-match-id="${id}"]`);

    function measure() {
      if (!root) return;
      const origin = root.getBoundingClientRect();
      const next: Array<{ d: string; done: boolean }> = [];
      for (const link of links) {
        const from = card(link.from);
        const to = card(link.to);
        if (!from || !to) continue;
        const a = from.getBoundingClientRect();
        const b = to.getBoundingClientRect();
        const x1 = a.right - origin.left;
        const y1 = a.top + a.height / 2 - origin.top;
        const x2 = b.left - origin.left;
        const y2 = b.top + b.height / 2 - origin.top;
        const mid = gutter != null ? x2 - gutter : (x1 + x2) / 2;
        next.push({ d: `M ${x1} ${y1} H ${mid} V ${y2} H ${x2}`, done: link.done });
      }
      setLines(next);
    }

    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(root);
    root.querySelectorAll("[data-match-id]").forEach((el) => observer.observe(el));
    return () => observer.disconnect();
  }, [container, links, gutter]);

  return (
    <svg
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 h-full w-full overflow-visible"
      fill="none"
    >
      {lines.map((line) => (
        <path
          key={line.d}
          d={line.d}
          stroke={line.done ? "var(--bracket-line-done)" : "var(--bracket-line)"}
          strokeWidth="1.5"
        />
      ))}
    </svg>
  );
}
