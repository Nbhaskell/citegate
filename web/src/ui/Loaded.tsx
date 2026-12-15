import type { ReactNode } from "react";

import { describe } from "../api/client";
import type { Load } from "../lib/useApi";
import EmptyState from "./EmptyState";
import Skeleton from "./Skeleton";

/** The three states every screen has: loading, an error with "Try again", and the data. */
export default function Loaded<T>({
  load,
  reload,
  what,
  children,
}: {
  load: Load<T>;
  reload: () => void;
  what: string;
  children: (data: T) => ReactNode;
}) {
  if (load.kind === "loading")
    return <Skeleton rows={4} label={`Loading the ${what}`} />;
  if (load.kind === "error") {
    return (
      <EmptyState
        role="alert"
        title={`The ${what} could not be loaded`}
        actions={
          <button type="button" className="button" onClick={reload}>
            Try again
          </button>
        }
      >
        {describe(load.error)}
      </EmptyState>
    );
  }
  return <>{children(load.data)}</>;
}
