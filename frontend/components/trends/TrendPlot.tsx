import {
  CartesianGrid, Line, LineChart, ReferenceDot, ReferenceLine, ResponsiveContainer,
  Tooltip, XAxis, YAxis
} from "recharts";

import type { TrendSeries, TrendUnit } from "@/lib/trend-model";
import { axisLabel, periodLabel, type trendRows } from "./presentation";

// Each series has its own dash pattern as well as a colour. The same samples
// appear beside the area names in the period table, which doubles as the key.
const styles = [
  { stroke: "var(--civic-teal)", strokeDasharray: undefined },
  { stroke: "var(--civic-blue)", strokeDasharray: "7 3" },
  { stroke: "var(--civic-amber)", strokeDasharray: "2 2" },
  { stroke: "var(--trend-purple)", strokeDasharray: "8 3 2 3" },
  { stroke: "var(--trend-rose)", strokeDasharray: "4 3" },
  { stroke: "var(--civic-muted)", strokeDasharray: "12 4" }
];

export function SeriesKey({ index }: { index: number }) {
  return (
    <svg aria-hidden="true" className="mt-1.5 shrink-0" width="22" height="6">
      <line x1="0" x2="22" y1="3" y2="3" strokeWidth="2.5" {...styles[index]} />
    </svg>
  );
}

type Props = {
  areas: TrendSeries[];
  rows: ReturnType<typeof trendRows>;
  unit: TrendUnit;
  selectedIndex: number;
  highlighted: string | null;
  onSelect: (period: string) => void;
};

export function TrendPlot({ areas, rows, unit, selectedIndex, highlighted, onSelect }: Props) {
  const selected = rows[selectedIndex];
  const axis = { fill: "var(--chart-label)", fontSize: 12 };
  return (
    // The adjacent period picker and table provide the same interaction and
    // exact values to keyboard and screen-reader users.
    <div className="h-56 min-w-0 cursor-crosshair sm:h-64" aria-hidden="true" data-testid="trend-plot">
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={rows} margin={{ left: 2, top: 10, right: 12, bottom: 0 }}
          accessibilityLayer={false}
          onClick={({ activeLabel }) => {
            if (typeof activeLabel === "string" && activeLabel !== selected.period) onSelect(activeLabel);
          }}>
          <CartesianGrid stroke="var(--chart-grid)" vertical={false} />
          <XAxis dataKey="period" tick={axis} tickFormatter={periodLabel} tickLine={false}
            axisLine={false} interval="preserveStartEnd" minTickGap={18} tickMargin={10} />
          <YAxis width="auto" domain={["auto", "auto"]} tick={axis} tickLine={false}
            axisLine={false} allowDecimals={unit === "percent"}
            tickFormatter={value => axisLabel(value, unit)} tickMargin={8} />
          <Tooltip trigger="click" content={() => null} cursor={false} />
          <ReferenceLine x={selected.period} stroke="var(--civic-muted)" strokeDasharray="3 3" />
          {areas.map(({ geoid, name }, index) => {
            const opacity = highlighted && highlighted !== geoid ? 0.2 : 1;
            return (
              <Line key={geoid} dataKey={`values[${index}]`} name={name} type="linear" {...styles[index]}
                isAnimationActive={false} connectNulls={false} activeDot={false}
                strokeWidth={highlighted === geoid ? 3 : 2} opacity={opacity}
                dot={{ r: rows.length > 24 ? 1.25 : 2.5, fill: styles[index].stroke, strokeWidth: 0, opacity }} />
            );
          })}
          {selected.values.map((value, index) => value !== null && (
            <ReferenceDot key={areas[index].geoid} x={selected.period} y={value} r={4}
              opacity={highlighted && highlighted !== areas[index].geoid ? 0.2 : 1}
              fill={styles[index].stroke} stroke="var(--civic-panel)" strokeWidth={1.5} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
