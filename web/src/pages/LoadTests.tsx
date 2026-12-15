import { api } from "../api/client";
import { shortTime } from "../lib/time";
import { useApi } from "../lib/useApi";
import EmptyState from "../ui/EmptyState";
import Loaded from "../ui/Loaded";

function ms(value: number | null): string {
  return value === null ? "–" : `${value.toFixed(1)} ms`;
}

/** Stored load-test summaries, newest first. */
export default function LoadTests() {
  const { load, reload } = useApi("loadtests", (signal) => api.loadtests(signal));
  return (
    <>
      <h1>Load tests</h1>
      <Loaded load={load} reload={reload} what="load tests">
        {(tests) =>
          tests.length === 0 ? (
            <EmptyState title="No load tests yet">
              The k6 load tests are run in Phase 7; their summaries appear here.
            </EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="queue">
                <thead>
                  <tr>
                    <th scope="col">Test</th>
                    <th scope="col">Target</th>
                    <th scope="col">Run</th>
                    <th scope="col">Requests</th>
                    <th scope="col">Error rate</th>
                    <th scope="col">p50</th>
                    <th scope="col">p95</th>
                    <th scope="col">p99</th>
                    <th scope="col">Gateway overhead p50</th>
                  </tr>
                </thead>
                <tbody>
                  {tests.map((t) => (
                    <tr key={t.id}>
                      <th scope="row">
                        {t.name}{" "}
                        {t.synthetic && <span className="chip chip-warn">Synthetic</span>}
                      </th>
                      <td>{t.target}</td>
                      <td>
                        {shortTime(t.run_at)}, {t.duration_s} s
                      </td>
                      <td className="num">{t.requests.toLocaleString()}</td>
                      <td className="num">{(100 * t.error_rate).toFixed(1)}%</td>
                      <td className="num">{ms(t.p50_ms)}</td>
                      <td className="num">{ms(t.p95_ms)}</td>
                      <td className="num">{ms(t.p99_ms)}</td>
                      <td className="num">{ms(t.overhead_p50_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Loaded>
    </>
  );
}
