// Copy of the built-in turn limit (AGENT-10) with 200 turns, for the DeepSWE turn-budget probe.
// Ends the Pi run once MAX_TURNS turns have completed, after warning the model one turn ahead. Pi then exits 0.
const MAX_TURNS = 200;
const LAST_TURN_NOTICE =
  "This is your last turn. Conclude now. Make any final changes in this reply. " +
  "Its tool calls still run, but you will not get another turn after them.";

export default function (pi: any) {
  let turns = 0;
  pi.on("turn_end", (event: any, ctx: any) => {
    // AGENT-10: a failed request (e.g. a 429 Pi retries) fires turn_end too, but is no turn.
    if (event?.message?.stopReason === "error") return;
    turns += 1;
    if (turns >= MAX_TURNS) {
      ctx.abort();
      return;
    }
    if (turns === MAX_TURNS - 1) {
      // AGENT-10: no `continue`, so the notice rides on the next request but never forces one the model didn't ask for.
      return {
        entries: [
          ...event.entries,
          { type: "custom_message", customType: "turn-limit", content: LAST_TURN_NOTICE, display: true },
        ],
      };
    }
  });
}
