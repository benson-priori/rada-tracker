import type { PositionOut, ReportsFleetDay } from "@rada/contracts";
import { formatMoney } from "@rada/format";

import { takingsBars, takingsGeometry } from "./chart-data";

export function PositionMap({ positions }: { positions: readonly PositionOut[] }) {
  const valid = positions.filter(
    (item) =>
      item.lat !== null &&
      item.lon !== null &&
      Math.abs(item.lat) <= 90 &&
      Math.abs(item.lon) <= 180,
  );
  const lats = valid.map((item) => item.lat ?? 0);
  const lons = valid.map((item) => item.lon ?? 0);
  const minLat = Math.min(...lats),
    maxLat = Math.max(...lats);
  const minLon = Math.min(...lons),
    maxLon = Math.max(...lons);

  return (
    <>
      <svg
        className="fleet-map"
        viewBox="0 0 700 310"
        role="img"
        aria-label="Schematic of the reported vehicle positions"
      >
        <defs>
          <pattern id="map-blocks" width="90" height="70" patternUnits="userSpaceOnUse">
            <rect x="6" y="6" width="78" height="58" rx="5" fill="#e3eae1" />
          </pattern>
        </defs>
        <rect width="700" height="310" fill="url(#map-blocks)" />
        <path
          d="M-20 260 Q180 190 300 205 T730 100 M50 -10 Q250 80 260 330"
          fill="none"
          stroke="#fff"
          strokeWidth="20"
        />
        <path
          d="M-20 260 Q180 190 300 205 T730 100 M50 -10 Q250 80 260 330"
          fill="none"
          stroke="#d9dfd6"
          strokeWidth="1"
        />
        <path d="M450 -10 Q370 130 570 330" fill="none" stroke="#d7e4ed" strokeWidth="24" />
        {valid.map((position) => {
          const x = 90 + (((position.lon ?? 0) - minLon) / (maxLon - minLon || 1)) * 490;
          const y = 250 - (((position.lat ?? 0) - minLat) / (maxLat - minLat || 1)) * 170;
          const current = position.online && !position.stale;

          return (
            <g key={position.vehicle_id} transform={`translate(${x} ${y})`}>
              <title>
                {position.plate}:{" "}
                {current ? (position.moving ? "Moving" : "Stopped") : "Last known position"}
              </title>
              <circle
                r="19"
                fill={current ? "#0e1a24" : "#7b878d"}
                stroke="white"
                strokeWidth="3"
              />
              <text textAnchor="middle" y="4" fill="white" fontSize="10">
                PSV
              </text>
              <rect x="-43" y="25" width="86" height="23" rx="5" fill="white" stroke="#c6d0c8" />
              <text textAnchor="middle" y="40" fill="#0e1a24" fontSize="10" fontWeight="600">
                {position.plate}
              </text>
            </g>
          );
        })}
      </svg>
      <div className="map-caption">
        Schematic map · Positions shown as reported · Grey markers indicate stale or offline data.
      </div>
    </>
  );
}

export function TakingsChart({ days }: { days: readonly ReportsFleetDay[] }) {
  const { unit, bars } = takingsBars(days);
  const geometry = takingsGeometry(bars.map((bar) => bar.amount));

  return (
    <>
      <svg
        className="money-chart"
        viewBox="0 0 650 240"
        role="img"
        aria-label={`M-Pesa collected by ${unit === "day" ? "operating day" : "month"}`}
      >
        {[50, 100, 150, 200].map((y) => (
          <line key={y} x1="35" x2="630" y1={y} y2={y} stroke="#e5eae7" strokeDasharray="3 4" />
        ))}
        <line x1="35" x2="630" y1={geometry.baseline} y2={geometry.baseline} stroke="#64717a" />
        {bars.map(({ key, label, amount }, index) => {
          const bar = geometry.bars[index];
          if (!bar) {
            return null;
          }

          return (
            <g key={key}>
              <title>
                {key}: {formatMoney(amount)}
              </title>
              {bar.height === null ? (
                <text
                  x={bar.x + bar.width / 2}
                  y={geometry.baseline - 8}
                  textAnchor="middle"
                  fill="#64717a"
                  fontSize="9"
                >
                  ×
                </text>
              ) : (
                <rect
                  x={bar.x}
                  y={bar.y}
                  width={bar.width}
                  height={bar.height}
                  rx="2"
                  fill={index === bars.length - 1 ? "#ffc21a" : "#243947"}
                />
              )}
              {bar.showLabel ? (
                <text
                  x={bar.x + bar.width / 2}
                  y="223"
                  textAnchor="middle"
                  fill="#64717a"
                  fontSize="9"
                >
                  {label}
                </text>
              ) : null}
            </g>
          );
        })}
      </svg>
      <div className="chart-caption">
        {unit === "day" ? "Daily" : "Monthly"} M-Pesa collections for the selected period. × means
        the amount is unavailable.
      </div>
    </>
  );
}
