// A simplified outline of mainland India (longitude, latitude), traced clockwise from Kutch, and
// a label placer so city names on the branch map never overlap. Decorative accuracy only (~20 km).

export const INDIA: [number, number][] = [
  [68.2, 23.7], [68.8, 24.3], [70.0, 24.6], [71.1, 24.4], [70.4, 25.7], [70.1, 26.6], [69.5, 27.0], [70.4, 28.0],
  [71.9, 27.9], [72.9, 29.0], [73.9, 30.0], [74.6, 31.0], [74.5, 32.0], [75.3, 32.3], [74.1, 33.2], [73.9, 34.2],
  [74.6, 35.4], [76.1, 35.8], [77.8, 35.5], [78.9, 34.3], [79.5, 32.6], [78.8, 31.5], [79.4, 30.9], [80.2, 30.6],
  [81.1, 30.0], [80.1, 28.8], [81.0, 28.4], [82.5, 27.5], [84.0, 27.4], [85.0, 26.9], [86.0, 26.6], [87.2, 26.4],
  [88.1, 26.6], [88.2, 27.9], [88.8, 28.1], [88.9, 27.3], [89.8, 26.8], [91.6, 26.8], [92.1, 26.9], [91.8, 27.8],
  [92.5, 27.9], [93.8, 28.7], [95.3, 29.0], [96.2, 29.2], [97.1, 28.4], [97.4, 27.9], [96.2, 27.2], [95.2, 26.6],
  [94.6, 25.5], [94.2, 24.0], [93.4, 23.0], [93.2, 22.2], [92.7, 22.0], [92.0, 23.7], [91.2, 23.6], [91.7, 24.2],
  [92.3, 25.1], [90.0, 25.2], [89.8, 25.9], [88.9, 26.3], [88.1, 25.7], [88.5, 25.2], [88.0, 24.4], [88.7, 24.2],
  [88.9, 22.9], [89.0, 21.8], [88.2, 21.7], [87.0, 21.5], [86.8, 20.8], [86.4, 20.0], [85.2, 19.5], [84.7, 19.2],
  [84.0, 18.3], [83.4, 17.7], [82.3, 16.6], [81.3, 16.0], [81.0, 15.8], [80.3, 15.5], [80.1, 13.8], [80.35, 13.1],
  [79.9, 12.0], [79.8, 11.0], [79.9, 10.3], [79.3, 10.3], [79.0, 9.4], [78.2, 8.9], [77.5, 8.1], [76.8, 8.6],
  [76.3, 9.5], [76.15, 10.0], [75.7, 11.3], [75.0, 12.5], [74.8, 12.9], [74.4, 14.0], [73.9, 15.3], [73.4, 16.5],
  [73.0, 18.0], [72.8, 19.0], [72.7, 20.2], [72.65, 21.2], [72.6, 22.2], [72.2, 21.6], [71.0, 20.8], [70.0, 21.2],
  [69.0, 22.3], [69.7, 22.8], [69.2, 22.9], [68.4, 23.4],
];
export const SRI_LANKA: [number, number][] = [
  [79.9, 9.8], [80.8, 9.2], [81.9, 7.5], [81.6, 6.4], [80.6, 5.9], [79.9, 6.7], [79.8, 8.2],
];

export interface Box { x: number; y: number; w: number; h: number }
export interface LabelPlace { x: number; y: number; anchor: "start" | "middle" | "end"; leader: boolean; box: Box }

const overlaps = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

/**
 * Greedy label placement: crowded points first; for each, try 8 spots around the dot at growing
 * distances and keep the first that hits no other label, no dot and stays inside the map.
 */
export function placeLabels(points: { id: number; x: number; y: number; text: string }[], width: number,
  height: number, charW = 7, lineH = 13): Map<number, LabelPlace> {
  const dots: Box[] = points.map((p) => ({ x: p.x - 6, y: p.y - 6, w: 12, h: 12 }));
  const crowd = (p: { x: number; y: number }) => points.filter((q) => Math.hypot(q.x - p.x, q.y - p.y) < 60).length;
  const order = [...points].sort((a, b) => crowd(b) - crowd(a) || a.id - b.id);
  const placed: Box[] = [];
  const out = new Map<number, LabelPlace>();
  for (const p of order) {
    const w = p.text.length * charW, h = lineH;
    let best: LabelPlace | null = null;
    for (const r of [9, 20, 32, 46]) {
      const spots: [number, number, LabelPlace["anchor"]][] = [
        [r, 0, "start"], [-r, 0, "end"], [0, -r, "middle"], [0, r, "middle"],
        [r * 0.8, -r * 0.8, "start"], [r * 0.8, r * 0.8, "start"], [-r * 0.8, -r * 0.8, "end"], [-r * 0.8, r * 0.8, "end"],
      ];
      for (const [dx, dy, anchor] of spots) {
        const left = anchor === "start" ? p.x + dx : anchor === "end" ? p.x + dx - w : p.x + dx - w / 2;
        const top = p.y + dy - h / 2 + (dy < 0 && dx === 0 ? -h / 2 : dy > 0 && dx === 0 ? h / 2 : 0);
        const box = { x: left - 2, y: top - 1, w: w + 4, h: h + 2 };
        if (box.x < 2 || box.y < 2 || box.x + box.w > width - 2 || box.y + box.h > height - 2) continue;
        if (placed.some((b) => overlaps(b, box)) || dots.some((d, i) => points[i].id !== p.id && overlaps(d, box))) continue;
        best = { x: p.x + dx, y: top + h - 3, anchor, leader: r > 9, box };
        break;
      }
      if (best) break;
    }
    if (!best) {  // nowhere free: put it on the right anyway
      const box = { x: p.x + 9, y: p.y - h / 2, w, h };
      best = { x: p.x + 9, y: p.y + 4, anchor: "start", leader: false, box };
    }
    placed.push(best.box);
    out.set(p.id, best);
  }
  return out;
}
