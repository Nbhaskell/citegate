import { useSyncExternalStore } from "react";

// A tiny hash router. Addresses hold only screen names and ids, never request text.

export type Route =
  | { name: "overview" }
  | { name: "requests" }
  | { name: "request"; id: number }
  | { name: "keys" }
  | { name: "routes" }
  | { name: "loadtests" }
  | { name: "notfound" };

const SIMPLE = ["requests", "keys", "routes", "loadtests"] as const;

export function parseHash(hash: string): Route {
  const path = hash.replace(/^#\/?/, "").replace(/\/+$/, "");
  if (path === "") return { name: "overview" };
  const one = /^requests\/(\d{1,12})$/.exec(path);
  if (one) return { name: "request", id: Number(one[1]) };
  const simple = SIMPLE.find((name) => name === path);
  return simple ? { name: simple } : { name: "notfound" };
}

export function hrefFor(route: Route): string {
  switch (route.name) {
    case "overview":
    case "notfound":
      return "#/";
    case "request":
      return `#/requests/${route.id}`;
    default:
      return `#/${route.name}`;
  }
}

function subscribe(callback: () => void): () => void {
  window.addEventListener("hashchange", callback);
  return () => window.removeEventListener("hashchange", callback);
}

export function useRoute(): Route {
  const hash = useSyncExternalStore(subscribe, () => window.location.hash);
  return parseHash(hash);
}
