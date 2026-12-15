import { useState, type FormEvent } from "react";

import { api, ApiError, describe, type KeyCreated, type KeyOut } from "../api/client";
import { parseUsd, usd } from "../lib/money";
import { shortTime } from "../lib/time";
import { useApi } from "../lib/useApi";
import Dialog from "../ui/Dialog";
import EmptyState from "../ui/EmptyState";
import Loaded from "../ui/Loaded";
import { useToast } from "../ui/Toast";

const NAME = /^[A-Za-z0-9._:-]{1,128}$/;

function NewKey({ onDone }: { onDone: (created: KeyCreated | null) => void }) {
  const [name, setName] = useState("");
  const [rate, setRate] = useState("60");
  const [daily, setDaily] = useState("0.10");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const limit = parseUsd(daily);
  const perMinute = Number(rate);
  const valid =
    NAME.test(name) &&
    limit !== null &&
    Number.isInteger(perMinute) &&
    perMinute >= 1 &&
    perMinute <= 100_000;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid || busy || limit === null) return;
    setBusy(true);
    setError(null);
    try {
      onDone(
        await api.createKey({
          name,
          rate_per_minute: perMinute,
          daily_limit_usd: limit,
        }),
      );
    } catch (e) {
      setError(e instanceof ApiError ? describe(e) : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <Dialog title="New API key" onClose={() => onDone(null)}>
      <form className="stack" onSubmit={(e) => void submit(e)} noValidate>
        <label className="field field-wide">
          <span>Name (letters, digits, . _ : -)</span>
          <input
            value={name}
            maxLength={128}
            data-autofocus
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label className="field">
          <span>Requests per minute</span>
          <input
            inputMode="numeric"
            value={rate}
            onChange={(e) => setRate(e.target.value)}
          />
        </label>
        <label className="field">
          <span>Hosted spending per day (USD)</span>
          <input
            inputMode="decimal"
            value={daily}
            onChange={(e) => setDaily(e.target.value)}
          />
        </label>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="button" onClick={() => onDone(null)}>
            Cancel
          </button>
          <button
            type="submit"
            className="button button-primary"
            disabled={!valid}
            aria-busy={busy || undefined}
          >
            Create key
          </button>
        </div>
      </form>
    </Dialog>
  );
}

function ShowOnce({ created, onClose }: { created: KeyCreated; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  return (
    <Dialog title={`Key for ${created.name}`} onClose={onClose}>
      <p>
        Copy the key now. It is shown only this once; CiteGate keeps only its hash.
      </p>
      <p>
        <code className="secret">{created.key}</code>
      </p>
      <div className="dialog-actions">
        <button
          type="button"
          className="button"
          onClick={() => {
            void navigator.clipboard
              ?.writeText(created.key)
              .then(() => setCopied(true));
          }}
        >
          {copied ? "Copied" : "Copy"}
        </button>
        <button
          type="button"
          className="button button-primary"
          data-autofocus
          onClick={onClose}
        >
          Done
        </button>
      </div>
    </Dialog>
  );
}

function Revoke({ keyName, onDone }: { keyName: string; onDone: (revoked: boolean) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <Dialog title={`Revoke ${keyName}?`} onClose={() => onDone(false)}>
      <p>
        Requests with this key are refused at once. This cannot be undone; make a
        new key instead.
      </p>
      {error && (
        <p className="field-error" role="alert">
          {error}
        </p>
      )}
      <div className="dialog-actions">
        <button
          type="button"
          className="button"
          data-autofocus
          onClick={() => onDone(false)}
        >
          Cancel
        </button>
        <button
          type="button"
          className="button button-danger"
          aria-busy={busy || undefined}
          onClick={() => {
            setBusy(true);
            api.revokeKey(keyName).then(
              () => onDone(true),
              (e: unknown) => {
                setError(e instanceof ApiError ? describe(e) : "Something went wrong.");
                setBusy(false);
              },
            );
          }}
        >
          Revoke key
        </button>
      </div>
    </Dialog>
  );
}

/** API keys with their limits and use; create (shown once) and revoke. */
export default function Keys() {
  const { load, reload } = useApi("keys", (signal) => api.keys(signal));
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [created, setCreated] = useState<KeyCreated | null>(null);
  const [revoking, setRevoking] = useState<KeyOut | null>(null);
  return (
    <>
      <div className="page-head">
        <h1>Keys</h1>
        <button
          type="button"
          className="button button-primary"
          onClick={() => setAdding(true)}
        >
          New key
        </button>
      </div>
      <Loaded load={load} reload={reload} what="keys">
        {(keys) =>
          keys.length === 0 ? (
            <EmptyState title="No keys yet">
              Create a key; each application gets its own.
            </EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="queue">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Rate limit</th>
                    <th scope="col">Daily hosted limit</th>
                    <th scope="col">Requests (24 h)</th>
                    <th scope="col">Cost today</th>
                    <th scope="col">Created</th>
                    <th scope="col">State</th>
                  </tr>
                </thead>
                <tbody>
                  {keys.map((k) => (
                    <tr key={k.name}>
                      <th scope="row">{k.name}</th>
                      <td className="num">{k.rate_per_minute} / min</td>
                      <td className="num">{usd(k.daily_limit_microusd)}</td>
                      <td className="num">{k.requests_24h.toLocaleString()}</td>
                      <td className="num">{usd(k.cost_today_microusd)}</td>
                      <td>{shortTime(k.created_at)}</td>
                      <td>
                        {k.revoked_at ? (
                          <span className="chip chip-quiet">
                            Revoked {shortTime(k.revoked_at)}
                          </span>
                        ) : (
                          <button
                            type="button"
                            className="button button-small"
                            aria-label={`Revoke ${k.name}`}
                            onClick={() => setRevoking(k)}
                          >
                            Revoke
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Loaded>
      {adding && (
        <NewKey
          onDone={(made) => {
            setAdding(false);
            if (made) {
              setCreated(made);
              reload();
            }
          }}
        />
      )}
      {created && <ShowOnce created={created} onClose={() => setCreated(null)} />}
      {revoking && (
        <Revoke
          keyName={revoking.name}
          onDone={(revoked) => {
            if (revoked) {
              toast.show(`Revoked ${revoking.name}.`);
              reload();
            }
            setRevoking(null);
          }}
        />
      )}
    </>
  );
}
