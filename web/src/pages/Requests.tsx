import { useState } from "react";

import { api, type RequestQuery } from "../api/client";
import { statusTone } from "../lib/copy";
import { usd } from "../lib/money";
import { hrefFor } from "../lib/router";
import { duration, shortTime } from "../lib/time";
import { useApi } from "../lib/useApi";
import EmptyState from "../ui/EmptyState";
import Loaded from "../ui/Loaded";

/** Ledger rows, newest first, 50 a page, with a filter for errors. */
export default function Requests() {
  const [outcome, setOutcome] = useState<RequestQuery["outcome"]>(undefined);
  const [pages, setPages] = useState<number[]>([]); // the `before` ids of the pages behind
  const before = pages[pages.length - 1];
  const { load, reload } = useApi(`requests:${outcome ?? ""}:${before ?? ""}`, (signal) =>
    api.requests({ outcome, before }, signal),
  );
  return (
    <>
      <div className="page-head">
        <h1>Requests</h1>
        <label className="field">
          <span>Show</span>
          <select
            value={outcome ?? ""}
            onChange={(e) => {
              setOutcome((e.target.value || undefined) as RequestQuery["outcome"]);
              setPages([]);
            }}
          >
            <option value="">All requests</option>
            <option value="ok">Answered</option>
            <option value="error">Errors only</option>
          </select>
        </label>
      </div>
      <Loaded load={load} reload={reload} what="requests">
        {(page) =>
          page.rows.length === 0 ? (
            <EmptyState title="No requests">
              Nothing matches. Requests appear here as the gateway answers them.
            </EmptyState>
          ) : (
            <>
              <div className="table-wrap">
                <table className="queue">
                  <thead>
                    <tr>
                      <th scope="col">Time</th>
                      <th scope="col">Key</th>
                      <th scope="col">Rule</th>
                      <th scope="col">Answered by</th>
                      <th scope="col">Status</th>
                      <th scope="col">Steps</th>
                      <th scope="col">Cost</th>
                      <th scope="col">Latency</th>
                    </tr>
                  </thead>
                  <tbody>
                    {page.rows.map((r) => (
                      <tr key={r.id}>
                        <td>
                          <a href={hrefFor({ name: "request", id: r.id })}>
                            {shortTime(r.created_at)}
                          </a>
                        </td>
                        <td>{r.key}</td>
                        <td>{r.route ?? "–"}</td>
                        <td>{r.cache_hit ? "Cache" : (r.model_answered ?? "–")}</td>
                        <td>
                          <span className={`chip chip-${statusTone(r.status)}`}>
                            {r.status}
                          </span>
                        </td>
                        <td className="num">{r.attempts.length}</td>
                        <td className="num">{usd(r.cost_microusd)}</td>
                        <td className="num">{duration(r.latency_ms)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <div className="actions">
                <button
                  type="button"
                  className="button"
                  disabled={pages.length === 0}
                  onClick={() => setPages(pages.slice(0, -1))}
                >
                  Newer
                </button>
                <button
                  type="button"
                  className="button"
                  disabled={page.next_before === null}
                  onClick={() => page.next_before && setPages([...pages, page.next_before])}
                >
                  Older
                </button>
              </div>
            </>
          )
        }
      </Loaded>
    </>
  );
}
