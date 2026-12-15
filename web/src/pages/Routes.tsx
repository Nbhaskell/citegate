import { useState, type FormEvent } from "react";

import { api, ApiError, describe, type RouteOut } from "../api/client";
import { useApi } from "../lib/useApi";
import Dialog from "../ui/Dialog";
import EmptyState from "../ui/EmptyState";
import Loaded from "../ui/Loaded";
import { useToast } from "../ui/Toast";

const PROVIDERS = ["ollama", "fake", "anthropic"];
const NAME = /^[A-Za-z0-9._:-]{1,128}$/;

interface StepDraft {
  provider: string;
  model: string;
  timeout: string;
}

function Edit({
  rule,
  onDone,
}: {
  rule: RouteOut | null; // null: a new rule
  onDone: (saved: boolean) => void;
}) {
  const [name, setName] = useState(rule?.name ?? "");
  const [steps, setSteps] = useState<StepDraft[]>(
    rule?.steps.map((s) => ({
      provider: s.provider,
      model: s.model,
      timeout: String(s.timeout_s),
    })) ?? [{ provider: "fake", model: "fake", timeout: "30" }],
  );
  const [ttl, setTtl] = useState(String(rule?.cache_ttl_s ?? 0));
  const [isDefault, setIsDefault] = useState(rule?.is_default ?? false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const timeouts = steps.map((s) => Number(s.timeout));
  const valid =
    NAME.test(name) &&
    steps.length >= 1 &&
    steps.every((s) => s.model.trim() !== "") &&
    timeouts.every((t) => t > 0 && t <= 600) &&
    /^\d{1,5}$/.test(ttl) &&
    Number(ttl) <= 86_400;

  function change(i: number, part: Partial<StepDraft>) {
    setSteps(steps.map((s, j) => (j === i ? { ...s, ...part } : s)));
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!valid || busy) return;
    setBusy(true);
    setError(null);
    try {
      await api.saveRoute(name, {
        steps: steps.map((s, i) => ({
          provider: s.provider,
          model: s.model.trim(),
          timeout_s: timeouts[i],
        })),
        cache_ttl_s: Number(ttl),
        is_default: isDefault,
      });
      onDone(true);
    } catch (e) {
      setError(e instanceof ApiError ? describe(e) : "Something went wrong.");
      setBusy(false);
    }
  }

  return (
    <Dialog
      title={rule ? `Edit ${rule.name}` : "New rule"}
      onClose={() => onDone(false)}
      wide
    >
      <form className="stack" onSubmit={(e) => void submit(e)} noValidate>
        <label className="field field-wide">
          <span>Name (a request names it in model or X-CiteGate-Tag)</span>
          <input
            value={name}
            maxLength={128}
            readOnly={rule !== null}
            data-autofocus={rule ? undefined : true}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <fieldset className="steps-edit">
          <legend>Steps, tried in order</legend>
          {steps.map((s, i) => (
            <div className="step-row" key={i}>
              <label className="field">
                <span>Provider {i + 1}</span>
                <select
                  value={s.provider}
                  onChange={(e) => change(i, { provider: e.target.value })}
                >
                  {PROVIDERS.map((p) => (
                    <option key={p}>{p}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                <span>Model {i + 1}</span>
                <input
                  value={s.model}
                  maxLength={128}
                  onChange={(e) => change(i, { model: e.target.value })}
                />
              </label>
              <label className="field">
                <span>Time limit {i + 1} (s)</span>
                <input
                  inputMode="decimal"
                  value={s.timeout}
                  onChange={(e) => change(i, { timeout: e.target.value })}
                />
              </label>
              <button
                type="button"
                className="button button-small"
                disabled={steps.length === 1}
                aria-label={`Remove step ${i + 1}`}
                onClick={() => setSteps(steps.filter((_, j) => j !== i))}
              >
                Remove
              </button>
            </div>
          ))}
          <button
            type="button"
            className="button button-small"
            disabled={steps.length >= 5}
            onClick={() =>
              setSteps([...steps, { provider: "fake", model: "fake", timeout: "30" }])
            }
          >
            Add a step
          </button>
        </fieldset>
        <label className="field">
          <span>Cache time (s; 0 means no cache)</span>
          <input inputMode="numeric" value={ttl} onChange={(e) => setTtl(e.target.value)} />
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={isDefault}
            disabled={rule?.is_default}
            onChange={(e) => setIsDefault(e.target.checked)}
          />{" "}
          Default rule (for a model that names no rule)
          {rule?.is_default && " – to change it, make another rule the default"}
        </label>
        {error && (
          <p className="field-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button type="button" className="button" onClick={() => onDone(false)}>
            Cancel
          </button>
          <button
            type="submit"
            className="button button-primary"
            disabled={!valid}
            aria-busy={busy || undefined}
          >
            Save rule
          </button>
        </div>
      </form>
    </Dialog>
  );
}

/** Routing rules: the models each rule tries, in order. */
export default function Routes() {
  const { load, reload } = useApi("routes", (signal) => api.routes(signal));
  const toast = useToast();
  const [editing, setEditing] = useState<RouteOut | null | undefined>(undefined);
  return (
    <>
      <div className="page-head">
        <h1>Routes</h1>
        <button
          type="button"
          className="button button-primary"
          onClick={() => setEditing(null)}
        >
          New rule
        </button>
      </div>
      <p className="quiet">
        A request uses the rule named in its <code>X-CiteGate-Tag</code> header, else
        the rule named like its model, else the default rule.
      </p>
      <Loaded load={load} reload={reload} what="routes">
        {(rules) =>
          rules.length === 0 ? (
            <EmptyState title="No rules">
              Without a rule, every request is refused. Add one.
            </EmptyState>
          ) : (
            <div className="table-wrap">
              <table className="queue">
                <thead>
                  <tr>
                    <th scope="col">Rule</th>
                    <th scope="col">Steps</th>
                    <th scope="col">Cache</th>
                    <th scope="col">
                      <span className="sr-only">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {rules.map((r) => (
                    <tr key={r.name}>
                      <th scope="row">
                        {r.name}{" "}
                        {r.is_default && <span className="chip chip-info">Default</span>}
                      </th>
                      <td>
                        <ol className="inline-steps">
                          {r.steps.map((s, i) => (
                            <li key={i}>
                              {s.provider} · {s.model} ({s.timeout_s} s)
                            </li>
                          ))}
                        </ol>
                      </td>
                      <td>{r.cache_ttl_s ? `${r.cache_ttl_s} s` : "Off"}</td>
                      <td>
                        <button
                          type="button"
                          className="button button-small"
                          aria-label={`Edit ${r.name}`}
                          onClick={() => setEditing(r)}
                        >
                          Edit
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )
        }
      </Loaded>
      {editing !== undefined && (
        <Edit
          rule={editing}
          onDone={(saved) => {
            if (saved) {
              toast.show("Rule saved. New requests use it at once.");
              reload();
            }
            setEditing(undefined);
          }}
        />
      )}
    </>
  );
}
