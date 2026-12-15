import { api } from "../api/client";
import { outcome, statusTone } from "../lib/copy";
import { usd } from "../lib/money";
import { hrefFor } from "../lib/router";
import { duration, shortTime } from "../lib/time";
import { useApi } from "../lib/useApi";
import Loaded from "../ui/Loaded";

/** One request: its numbers and each step the gateway tried, in order (the trace in brief). */
export default function RequestDetail({ id }: { id: number }) {
  const { load, reload } = useApi(`request:${id}`, (signal) => api.request(id, signal));
  return (
    <>
      <p>
        <a href={hrefFor({ name: "requests" })}>Back to the requests</a>
      </p>
      <Loaded load={load} reload={reload} what="request">
        {(r) => (
          <>
            <h1>Request {r.id}</h1>
            <div className="metric-grid">
              <section className="card" aria-label="Summary">
                <h2>Summary</h2>
                <dl className="facts">
                  <dt>Request id</dt>
                  <dd>
                    <code>{r.request_id}</code>
                  </dd>
                  <dt>Time</dt>
                  <dd>{shortTime(r.created_at)}</dd>
                  <dt>Key</dt>
                  <dd>{r.key}</dd>
                  <dt>Rule</dt>
                  <dd>{r.route ?? "None (ended before a rule was chosen)"}</dd>
                  <dt>Status</dt>
                  <dd>
                    <span className={`chip chip-${statusTone(r.status)}`}>{r.status}</span>
                  </dd>
                  <dt>Answered by</dt>
                  <dd>{r.cache_hit ? "Cache" : (r.model_answered ?? "No answer")}</dd>
                </dl>
              </section>
              <section className="card" aria-label="Usage">
                <h2>Usage</h2>
                <dl className="facts">
                  <dt>Input tokens</dt>
                  <dd>{r.input_tokens.toLocaleString()}</dd>
                  <dt>Output tokens</dt>
                  <dd>{r.output_tokens.toLocaleString()}</dd>
                  <dt>Cost</dt>
                  <dd>{usd(r.cost_microusd)}</dd>
                  <dt>Latency</dt>
                  <dd>{duration(r.latency_ms)}</dd>
                </dl>
              </section>
            </div>
            <section className="card" aria-label="Steps">
              <h2>Steps</h2>
              {r.attempts.length === 0 ? (
                <p className="quiet">
                  {r.cache_hit
                    ? "Answered from the cache; no model was called."
                    : "No model was called."}
                </p>
              ) : (
                <ol className="steps">
                  {r.attempts.map((a, i) => {
                    const o = outcome(a.outcome);
                    return (
                      <li key={i}>
                        <strong>
                          {a.provider} · {a.model}
                        </strong>{" "}
                        <span className={`chip chip-${o.tone}`}>{o.label}</span>
                      </li>
                    );
                  })}
                </ol>
              )}
              <p className="quiet small">
                The full trace with step times is in the OpenTelemetry receiver, under
                the request id. Prompt and answer text is never stored.
              </p>
            </section>
          </>
        )}
      </Loaded>
    </>
  );
}
