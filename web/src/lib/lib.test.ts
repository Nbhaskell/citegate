import { describe, expect, it } from "vitest";

import { bucketsFor } from "../pages/Overview";
import { outcome } from "./copy";
import { parseUsd, usd } from "./money";
import { hrefFor, parseHash } from "./router";

describe("money", () => {
  it("shows micro-dollars without floats", () => {
    expect(usd(0)).toBe("$0.00");
    expect(usd(120)).toBe("$0.00012");
    expect(usd(250_000)).toBe("$0.25");
    expect(usd(1_234_500_000)).toBe("$1,234.50");
    expect(usd(-5_000_000)).toBe("−$5.00");
  });

  it("reads typed amounts", () => {
    expect(parseUsd("$0.25")).toBe("0.25");
    expect(parseUsd("1")).toBe("1");
    expect(parseUsd("0.1234567")).toBeNull();
    expect(parseUsd("-1")).toBeNull();
    expect(parseUsd("abc")).toBeNull();
  });
});

describe("router", () => {
  it("parses and builds addresses", () => {
    expect(parseHash("")).toEqual({ name: "overview" });
    expect(parseHash("#/keys")).toEqual({ name: "keys" });
    expect(parseHash("#/requests/12")).toEqual({ name: "request", id: 12 });
    expect(parseHash("#/requests/x")).toEqual({ name: "notfound" });
    expect(hrefFor({ name: "request", id: 12 })).toBe("#/requests/12");
    expect(hrefFor({ name: "overview" })).toBe("#/");
  });
});

describe("copy", () => {
  it("names known outcomes and shows unknown ones as they are", () => {
    expect(outcome("timeout")).toEqual({ label: "Timed out", tone: "block" });
    expect(outcome("circuit_open").tone).toBe("quiet");
    expect(outcome("http_503")).toEqual({ label: "http 503", tone: "block" });
  });
});

describe("overview buckets", () => {
  const hour = (start: string, requests: number) => ({
    start,
    requests,
    errors: 1,
    cost_microusd: 10,
  });

  it("fills empty hours for a day and sums days for longer ranges", () => {
    const series = [
      hour("2026-12-14T23:00:00Z", 2),
      hour("2026-12-15T01:00:00Z", 3),
      hour("2026-12-15T02:00:00Z", 4),
    ];
    expect(bucketsFor(series, 24)).toEqual([
      series[0],
      { start: "2026-12-15T00:00:00Z", requests: 0, errors: 0, cost_microusd: 0 },
      series[1],
      series[2],
    ]);
    expect(bucketsFor([], 24)).toEqual([]);
    expect(bucketsFor(series, 168)).toEqual([
      { start: "2026-12-14T00:00:00Z", requests: 2, errors: 1, cost_microusd: 10 },
      { start: "2026-12-15T00:00:00Z", requests: 7, errors: 2, cost_microusd: 20 },
    ]);
  });
});
