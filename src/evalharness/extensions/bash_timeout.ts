// AGENT-17: gives every bash call without its own timeout a default one, so a hung command (an install against the
// blocked network, a server started in the foreground) can't block the agent until the trial's timeout.
const DEFAULT_TIMEOUT_SEC = 600;

export default function (pi: any) {
  pi.on("tool_call", (event: any) => {
    if (event?.toolName !== "bash") return;
    // AGENT-17: a timeout the model chose is kept. Pi runs the mutated input as is (no re-validation).
    if (event.input.timeout === undefined) event.input.timeout = DEFAULT_TIMEOUT_SEC;
  });
}
