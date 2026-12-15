import { useEffect, useId, useState, type FormEvent } from "react";

import { api, ApiError, describe, UNREACHABLE } from "../api/client";

/** The one admin password. The API's own messages for a wrong password and the rate limit. */
export default function Login({
  ended,
  onLogin,
}: {
  ended: boolean;
  onLogin: () => void;
}) {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reachable, setReachable] = useState<boolean | null>(null);
  const errorId = useId();

  useEffect(() => {
    document.title = "Log in – CiteGate";
    const controller = new AbortController();
    api.status(controller.signal).then(
      () => setReachable(true),
      (e: unknown) => {
        if (!controller.signal.aborted)
          setReachable(!(e instanceof ApiError && e.code === UNREACHABLE));
      },
    );
    return () => controller.abort();
  }, []);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.login(password);
      onLogin();
    } catch (e) {
      setError(e instanceof ApiError ? describe(e) : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <>
      <main id="main" className="login">
        <section className="card login-card">
          <h1>
            <span className="brand-mark" aria-hidden="true" /> CiteGate
          </h1>
          <p className="quiet">
            Cost, latency and errors of the LLM gateway. Admin only.
          </p>
          {ended && !error && (
            <p className="banner banner-warn" role="status">
              Your session ended. Log in again.
            </p>
          )}
          <form onSubmit={(e) => void submit(e)} noValidate>
            <label className="field field-wide">
              <span>Admin password</span>
              <input
                type="password"
                autoComplete="current-password"
                value={password}
                maxLength={1024}
                required
                aria-invalid={error ? true : undefined}
                aria-describedby={error ? errorId : undefined}
                onChange={(e) => setPassword(e.target.value)}
              />
            </label>
            {error && (
              <p id={errorId} className="field-error" role="alert">
                {error}
              </p>
            )}
            <button
              type="submit"
              className="button button-primary"
              disabled={!password}
              aria-busy={busy || undefined}
            >
              {busy ? "Logging in" : "Log in"}
            </button>
          </form>
          <p className="quiet small">
            {reachable === null && "Checking the API…"}
            {reachable === true && "The API is running."}
            {reachable === false &&
              "Cannot reach CiteGate. Start it with: python -m citegate"}
          </p>
        </section>
      </main>
      <footer className="demo-footer">
        Demo data. Every key, prompt, request and load test here is synthetic.
      </footer>
    </>
  );
}
