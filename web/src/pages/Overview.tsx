import { useState } from "react";

import { api, type Bucket, type Group } from "../api/client";
import { usd } from "../lib/money";
import { duration, shortTime } from "../lib/time";
import { useApi } from "../lib/useApi";
import EmptyState from "../ui/EmptyState";
import Loaded from "../ui/Loaded";

const RANGES = [
  { hours: 24, label: "24 hours" },
  { hours: 168, label: "7 days" },
  { hours: 720, label: "30 days" },
];

function ms(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : duration(Math.round(value));
}

function percent(part: number, whole: number): string {
  return whole === 0 ? "–" : `${((100 * part) / whole).toFixed(1)}%`;
}

const HOUR = 3_600_000;
const DAY = 24 * HOUR;

/** Hourly buckets for up to two days, daily buckets for longer ranges (so 30 days is 30
 * bars), with empty hours or days filled in so the bars are evenly spaced in time. */
export function bucketsFor(series: Bucket[], hours: number): Bucket[] {
  const size = hours <= 48 ? HOUR : DAY;
  const sums = new Map<number, Bucket>();
  for (const b of series) {
    const at = Math.floor(Date.parse(b.start) / size) * size;
    const sum = sums.get(at) ?? {
      start: new Date(at).toISOString().replace(".000Z", "Z"),
      requests: 0,
      errors: 0,
      cost_microusd: 0,
    };
    sum.requests += b.requests;
    sum.errors += b.errors;
    sum.cost_microusd += b.cost_microusd;
    sums.set(at, sum);
  }
  if (sums.size === 0) return [];
  const times = [...sums.keys()];
  const out: Bucket[] = [];
  for (let at = Math.min(...times); at <= Math.max(...times); at += size) {
    out.push(
      sums.get(at) ?? {
        start: new Date(at).toISOString().replace(".000Z", "Z"),
        requests: 0,
        errors: 0,
        cost_microusd: 0,
      },
    );
  }
  return out;
}

const W = 720;
const H = 160;

/** One series (requests per bucket): bars in one color, a tooltip per bar, and a table view. */
function RequestChart({ buckets, daily }: { buckets: Bucket[]; daily: boolean }) {
  const top = Math.max(...buckets.map((b) => b.requests), 1);
  const step = W / buckets.length;
  const gap = Math.min(2, step / 4);
  const when = (b: Bucket) =>
    daily ? new Date(b.start).toLocaleDateString() : shortTime(b.start);
  return (
    <figure className="chart">
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={`Requests per ${daily ? "day" : "hour"}: highest ${top}, over ${buckets.length} ${daily ? "days" : "hours"}. The table below has every value.`}
      >
        <line x1={0} y1={H - 0.5} x2={W} y2={H - 0.5} className="chart-axis" />
        {buckets.map((b, i) => {
          const h = Math.max((b.requests / top) * (H - 8), b.requests ? 2 : 0);
          return (
            <rect
              key={b.start}
              className="chart-bar"
              x={i * step + gap / 2}
              y={H - h}
              width={Math.max(step - gap, 1)}
              height={h}
              rx={Math.min(2, (step - gap) / 2)}
            >
              <title>
                {`${when(b)}: ${b.requests} requests, ${b.errors} errors, ${usd(b.cost_microusd)}`}
              </title>
            </rect>
          );
        })}
      </svg>
      <figcaption className="chart-axis-labels quiet small">
        <span>{when(buckets[0])}</span>
        <span>Highest: {top}</span>
        <span>{when(buckets[buckets.length - 1])}</span>
      </figcaption>
      <details>
        <summary>Show as a table</summary>
        <div className="table-wrap">
          <table className="queue">
            <thead>
              <tr>
                <th scope="col">{daily ? "Day" : "Hour"}</th>
                <th scope="col">Requests</th>
                <th scope="col">Errors</th>
                <th scope="col">Cost</th>
              </tr>
            </thead>
            <tbody>
              {buckets.map((b) => (
                <tr key={b.start}>
                  <td>{when(b)}</td>
                  <td className="num">{b.requests}</td>
                  <td className="num">{b.errors}</td>
                  <td className="num">{usd(b.cost_microusd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

function GroupTable({ title, first, rows }: { title: string; first: string; rows: Group[] }) {
  return (
    <section className="card" aria-label={title}>
      <h2>{title}</h2>
      <div className="table-wrap">
        <table className="queue">
          <thead>
            <tr>
              <th scope="col">{first}</th>
              <th scope="col">Requests</th>
              <th scope="col">Error rate</th>
              <th scope="col">Cost</th>
              <th scope="col">p95 latency</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((g) => (
              <tr key={g.name}>
                <th scope="row">{g.name === "none" ? "No answer" : g.name}</th>
                <td className="num">{g.requests}</td>
                <td className="num">{percent(g.errors, g.requests)}</td>
                <td className="num">{usd(g.cost_microusd)}</td>
                <td className="num">{ms(g.p95_latency_ms)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** Totals for a time range, requests over time, and the split by model and by key. */
export default function Overview() {
  const [hours, setHours] = useState(24);
  const { load, reload } = useApi(`overview:${hours}`, (signal) =>
    api.overview(hours, signal),
  );
  return (
    <>
      <div className="page-head">
        <h1>Overview</h1>
        <label className="field">
          <span>Time range</span>
          <select value={hours} onChange={(e) => setHours(Number(e.target.value))}>
            {RANGES.map((r) => (
              <option key={r.hours} value={r.hours}>
                Last {r.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <Loaded load={load} reload={reload} what="overview">
        {(o) =>
          o.requests === 0 ? (
            <EmptyState title="No requests in this time range">
              Send a request through the gateway, or add demo data with{" "}
              <code>python -m citegate.db seed-demo</code>.
            </EmptyState>
          ) : (
            <>
              <dl className="tiles">
                <div className="tile">
                  <dt>Requests</dt>
                  <dd>{o.requests.toLocaleString()}</dd>
                </div>
                <div className="tile">
                  <dt>Error rate</dt>
                  <dd>{percent(o.errors, o.requests)}</dd>
                </div>
                <div className="tile">
                  <dt>Cost</dt>
                  <dd>{usd(o.cost_microusd)}</dd>
                </div>
                <div className="tile">
                  <dt>Latency p50 / p95</dt>
                  <dd>
                    {ms(o.p50_latency_ms)} / {ms(o.p95_latency_ms)}
                  </dd>
                </div>
                <div className="tile">
                  <dt>Cache hits</dt>
                  <dd>{percent(o.cache_hits, o.requests)}</dd>
                </div>
                <div className="tile">
                  <dt>Fallbacks</dt>
                  <dd>{o.fallbacks.toLocaleString()}</dd>
                </div>
              </dl>
              <section className="card" aria-label="Requests over time">
                <h2>Requests over time</h2>
                <RequestChart buckets={bucketsFor(o.series, o.hours)} daily={o.hours > 48} />
              </section>
              <div className="metric-grid wide-grid">
                <GroupTable title="By model" first="Model" rows={o.by_model} />
                <GroupTable title="By key" first="Key" rows={o.by_key} />
              </div>
            </>
          )
        }
      </Loaded>
    </>
  );
}
