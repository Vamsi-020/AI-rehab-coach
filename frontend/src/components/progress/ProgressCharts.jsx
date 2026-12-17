import React from 'react';

export const CHART_COLORS = {
  primary: '#0284c7',
  primaryLight: '#38bdf8',
  teal: '#14b8a6',
  success: '#059669',
  warning: '#d97706',
  danger: '#dc2626',
  muted: '#64748b',
  border: '#e2e8f0',
  bg: '#f8fafc',
  surface: '#ffffff',
};

export function LineChart({ data, label, color = CHART_COLORS.primary, unit = '' }) {
  const W = 100;
  const H = 60;
  const PAD = 6;

  if (!data || data.length === 0) {
    return (
      <div
        style={{
          height: 110,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: CHART_COLORS.muted,
          fontSize: '0.8rem',
        }}
      >
        No data yet
      </div>
    );
  }

  if (data.length === 1) {
    const v = data[0].value;
    return (
      <div
        style={{
          height: 110,
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          gap: 4,
        }}
      >
        <span style={{ fontSize: '1.8rem', fontWeight: 700, color }}>
          {v}
          {unit}
        </span>
        <span style={{ fontSize: '0.75rem', color: CHART_COLORS.muted }}>1 session recorded</span>
      </div>
    );
  }

  const values = data.map((d) => d.value);
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;

  const toSvgX = (i) => PAD + (i / (data.length - 1)) * (W - 2 * PAD);
  const toSvgY = (v) => PAD + (1 - (v - min) / range) * (H - 2 * PAD);

  const points = data.map((d, i) => `${toSvgX(i)},${toSvgY(d.value)}`).join(' ');
  const areaPoints = [
    `${toSvgX(0)},${H}`,
    ...data.map((d, i) => `${toSvgX(i)},${toSvgY(d.value)}`),
    `${toSvgX(data.length - 1)},${H}`,
  ].join(' ');

  const latest = values[values.length - 1];
  const first = values[0];
  const trend = latest - first;
  const trendColor = trend >= 0 ? CHART_COLORS.success : CHART_COLORS.danger;
  const trendSymbol = trend >= 0 ? '▲' : '▼';

  return (
    <div>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-end', marginBottom: 8 }}>
        <span style={{ fontSize: '0.75rem', color: CHART_COLORS.muted }}>{label}</span>
        <span style={{ fontSize: '0.8rem', color: trendColor, fontWeight: 600 }}>
          {trendSymbol} {Math.abs(trend).toFixed(1)}
          {unit}
        </span>
      </div>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        style={{ width: '100%', height: 90, display: 'block', overflow: 'visible' }}
      >
        <polygon points={areaPoints} fill={color} opacity={0.08} />
        <polyline
          points={points}
          fill="none"
          stroke={color}
          strokeWidth="1.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        {data.map((d, i) => (
          <circle key={i} cx={toSvgX(i)} cy={toSvgY(d.value)} r="2" fill={color} />
        ))}
        <text
          x={toSvgX(data.length - 1)}
          y={toSvgY(latest) - 4}
          textAnchor="middle"
          fontSize="5"
          fill={color}
          fontWeight="700"
        >
          {Math.round(latest)}
          {unit}
        </text>
      </svg>
      <div
        style={{
          display: 'flex',
          justifyContent: 'space-between',
          fontSize: '0.68rem',
          color: CHART_COLORS.muted,
          marginTop: 2,
        }}
      >
        <span>{data[0]?.label || data[0]?.date}</span>
        <span>{data[data.length - 1]?.label || data[data.length - 1]?.date}</span>
      </div>
    </div>
  );
}

export function BarChart({ data, color = CHART_COLORS.teal }) {
  if (!data || data.length === 0) {
    return (
      <div
        style={{
          height: 110,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          color: CHART_COLORS.muted,
          fontSize: '0.8rem',
        }}
      >
        No data yet
      </div>
    );
  }

  const values = data.map((d) => d.value);
  const maxVal = Math.max(...values, 1);
  const barW = Math.max(4, Math.floor(200 / data.length) - 2);

  return (
    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 2, height: 90, paddingBottom: 4 }}>
      {data.map((d, i) => {
        const h = Math.round((d.value / maxVal) * 70);
        return (
          <div
            key={i}
            style={{
              flex: 1,
              display: 'flex',
              flexDirection: 'column',
              alignItems: 'center',
              justifyContent: 'flex-end',
            }}
          >
            <span style={{ fontSize: '0.6rem', color, fontWeight: 700, marginBottom: 2 }}>
              {d.value > 0 ? d.value : ''}
            </span>
            <div
              style={{
                width: '70%',
                maxWidth: barW,
                height: `${Math.max(h, 2)}px`,
                background: `linear-gradient(180deg, ${color} 0%, ${CHART_COLORS.primary} 100%)`,
                borderRadius: '3px 3px 0 0',
                opacity: 0.85 + 0.15 * (i / data.length),
              }}
            />
          </div>
        );
      })}
    </div>
  );
}
