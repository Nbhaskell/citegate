// Words the app shows for codes from the API. Codes the app does not know are shown as they are.

export type Tone = "ok" | "warn" | "block" | "info" | "quiet";

export type IconName =
  | "clock"
  | "eye"
  | "check"
  | "close"
  | "alert"
  | "copy"
  | "block"
  | "info"
  | "upload"
  | "camera"
  | "file"
  | "search"
  | "retry"
  | "chevron";

const OUTCOME: Record<string, string> = {
  ok: "Answered",
  timeout: "Timed out",
  connection: "No connection",
  circuit_open: "Skipped: circuit open",
  hosted_off: "Skipped: hosted models off",
  empty_answer: "Empty answer",
  unknown_tool: "Called an unknown tool",
  invalid_tool_arguments: "Tool arguments not valid",
  budget_exceeded: "Refused: over budget",
};

/** A step outcome code as words, and its tone. */
export function outcome(code: string): { label: string; tone: Tone } {
  const label = OUTCOME[code] ?? code.replace(/_/g, " ");
  if (code === "ok") return { label, tone: "ok" };
  if (code === "circuit_open" || code === "hosted_off")
    return { label, tone: "quiet" };
  return { label, tone: "block" };
}

/** The tone for an HTTP status. */
export function statusTone(status: number): Tone {
  if (status < 400) return "ok";
  if (status === 429 || status === 402) return "warn";
  return "block";
}
