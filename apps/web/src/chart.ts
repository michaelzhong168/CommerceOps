import type { Day } from "./api.js";

export const number = new Intl.NumberFormat("en-US");
const usd = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
export function money(cents: number): string {
  return usd.format(cents / 100);
}

export function salesChart(days: Day[]): string {
  const width = 640;
  const left = 68;
  const right = 16;
  const top = 12;
  const bottom = 160;
  const maxValue = Math.max(100, ...days.map(day => day.revenue_cents));
  const magnitude = 10 ** Math.floor(Math.log10(maxValue));
  const step = [magnitude / 5, magnitude / 2, magnitude, magnitude * 2]
    .find(value => value * 4 >= maxValue) ?? magnitude * 2;
  const y = (value: number) => bottom - value / (step * 4) * (bottom - top);
  // Keep gaps in the data visible on the time axis.
  const dayIndex = (day: Day) => Date.parse(day.date) / 86_400_000;
  const first = days[0];
  const last = days.at(-1);
  if (!first || !last) return "";
  const start = dayIndex(first);
  const span = dayIndex(last) - start;
  const x = (day: Day) => span === 0 ? (left + width - right) / 2 :
    left + (dayIndex(day) - start) / span * (width - right - left);
  const segments: Day[][] = [];
  for (const day of days) {
    const segment = segments.at(-1);
    const previous = segment?.at(-1);
    if (segment && previous && dayIndex(day) - dayIndex(previous) === 1) segment.push(day);
    else segments.push([day]);
  }
  const grid = Array.from({ length: 5 }, (_, index) => {
    const value = index * step;
    return `<path d="M${left} ${y(value)}H${width - right}" class="chart-grid"/>
      <text x="${left - 10}" y="${y(value) + 4}" text-anchor="end">${number.format(value / 100)}</text>`;
  }).join("");
  const ticks = days.length <= 6 ? days : Array.from({ length: 6 }, (_, index) =>
    days[Math.round(index * (days.length - 1) / 5)]!);
  return `<svg class="chart" viewBox="0 0 ${width} 192" aria-label="每日销售额趋势图" role="img">
    ${grid}
    ${segments.map(segment => {
      const from = segment[0]!;
      const to = segment.at(-1)!;
      const line = segment.map(day => `${x(day)},${y(day.revenue_cents)}`).join(" ");
      if (segment.length === 1) return `<circle cx="${x(from)}" cy="${y(from.revenue_cents)}" r="4" class="chart-dot"/>`;
      return `<polygon points="${x(from)},${bottom} ${line} ${x(to)},${bottom}" class="chart-area"/>
        <polyline points="${line}" class="chart-line"/>`;
    }).join("")}
    ${ticks.map(day => `<text x="${x(day)}" y="183" text-anchor="middle">${day.date.slice(5).replace("-", "/")}</text>`).join("")}
  </svg>`;
}
