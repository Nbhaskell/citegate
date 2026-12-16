// k6 scenarios against the fake provider (docs/TRD.md section 8, Phase 7). Synthetic prompts only.
// Started by loadtest/run.py, which makes the keys and the failover rule and stores the summary.
import http from "k6/http";
import { Counter, Rate, Trend } from "k6/metrics";

const URL = __ENV.CG_URL;
const VUS = Number(__ENV.CG_VUS || 10);
const SECONDS = Number(__ENV.CG_SECONDS || 30);
const GAP = 5; // seconds between scenarios, so they do not overlap

// name -> [key, X-CiteGate-Tag, fixed prompt (cache hit) or null (a new prompt each time), VUs]
const PLAN = {
  cache_miss: [__ENV.CG_KEY, "fake", null, VUS],
  cache_hit: [__ENV.CG_KEY, "fake", "Synthetic load test: the same prompt every time.", VUS],
  failing_provider: [__ENV.CG_KEY, "loadtest-failover", null, VUS],
  over_limit: [__ENV.CG_LIMITED_KEY, "fake", null, 2],
};

const metrics = {};
const scenarios = {};
Object.keys(PLAN).forEach((name, i) => {
  metrics[name] = {
    latency: new Trend(`latency_${name}`, true),
    overhead: new Trend(`overhead_${name}`, true),
    errors: new Rate(`errors_${name}`),
    limited: new Counter(`limited_${name}`),
  };
  scenarios[name] = {
    executor: "constant-vus",
    exec: "run",
    vus: PLAN[name][3],
    duration: `${SECONDS}s`,
    startTime: `${i * (SECONDS + GAP)}s`,
    env: { SCENARIO: name },
  };
});

export const options = {
  scenarios,
  summaryTrendStats: ["count", "avg", "p(50)", "p(95)", "p(99)", "max"],
  discardResponseBodies: true,
};

export function run() {
  const name = __ENV.SCENARIO;
  const [key, tag, fixed] = PLAN[name];
  const prompt = fixed || `Synthetic load test ${__VU}-${__ITER}-${Date.now()}`;
  const res = http.post(
    `${URL}/v1/chat/completions`,
    JSON.stringify({ model: "fake", messages: [{ role: "user", content: prompt }] }),
    {
      headers: {
        Authorization: `Bearer ${key}`,
        "Content-Type": "application/json",
        "X-CiteGate-Tag": tag,
      },
    },
  );
  const m = metrics[name];
  // 429 from an intended limit is counted apart, not as an error (PRD section 7).
  m.limited.add(res.status === 429 ? 1 : 0);
  m.errors.add(res.status !== 200 && res.status !== 429);
  if (res.status !== 200) return;
  m.latency.add(res.timings.duration);
  const own = /gateway;dur=([\d.]+)/.exec(res.headers["Server-Timing"] || "");
  if (own) m.overhead.add(Number(own[1]));
}

export function handleSummary(data) {
  return { [__ENV.CG_OUT]: JSON.stringify(data.metrics) };
}
