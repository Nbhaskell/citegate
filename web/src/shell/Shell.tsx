import { useEffect, useRef, type ReactNode } from "react";

import { api } from "../api/client";
import { hrefFor, useRoute, type Route } from "../lib/router";
import { useApi } from "../lib/useApi";
import Banner from "../ui/Banner";

const NAV: { route: Route; label: string }[] = [
  { route: { name: "overview" }, label: "Overview" },
  { route: { name: "requests" }, label: "Requests" },
  { route: { name: "keys" }, label: "Keys" },
  { route: { name: "routes" }, label: "Routes" },
  { route: { name: "loadtests" }, label: "Load tests" },
];

const TITLE: Record<Route["name"], string> = {
  overview: "Overview",
  requests: "Requests",
  request: "Request",
  keys: "Keys",
  routes: "Routes",
  loadtests: "Load tests",
  notfound: "Not found",
};

/** The frame around every screen: the name, the places to go, the hosted-model notice and the
 * demo-data label. */
export default function Shell({
  onLogout,
  children,
}: {
  onLogout: () => void;
  children: ReactNode;
}) {
  const route = useRoute();
  const { last: status, load } = useApi("status", (signal) => api.status(signal), {
    poll: true,
    pollMs: 30_000,
  });
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  const active = route.name === "request" ? "requests" : route.name;

  useEffect(() => {
    document.title = `${TITLE[route.name]} – CiteGate`;
    if (first.current) {
      first.current = false;
      return;
    }
    main.current?.focus(); // after moving to another screen, keyboard users start at its top
  }, [route.name]);

  return (
    <>
      <a className="skip" href="#main" onClick={() => main.current?.focus()}>
        Skip to the content
      </a>
      {status?.allow_hosted && (
        <Banner tone="warn">
          Hosted models on: prompt text can be sent to Anthropic, within the
          spending limits.
        </Banner>
      )}
      {load.kind === "error" && status && (
        <Banner tone="block">
          Lost contact with CiteGate. What you see may be out of date.
        </Banner>
      )}
      <header className="masthead">
        <a className="brand" href={hrefFor({ name: "overview" })}>
          <span className="brand-mark" aria-hidden="true" />
          CiteGate
        </a>
        <span className="chip chip-warn">Demo data</span>
        <nav aria-label="Main">
          <ul>
            {NAV.map(({ route: target, label }) => (
              <li key={target.name}>
                <a
                  href={hrefFor(target)}
                  aria-current={active === target.name ? "page" : undefined}
                >
                  {label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <span className="who">
          Admin
          <button
            type="button"
            className="link-button"
            onClick={() => {
              void api.logout().finally(onLogout);
            }}
          >
            Log out
          </button>
        </span>
      </header>
      <main id="main" ref={main} tabIndex={-1}>
        {children}
      </main>
      <footer className="demo-footer">
        Demo data. Every key, prompt, request and load test here is synthetic.
      </footer>
    </>
  );
}
