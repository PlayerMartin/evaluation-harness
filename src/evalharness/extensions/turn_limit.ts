// AGENT-10: ends the Pi run once MAX_TURNS turns have completed. Adds no prompt text; Pi then exits 0.
const MAX_TURNS = 100;

export default function (pi: any) {
  let turns = 0;
  pi.on("turn_end", (event: any, ctx: any) => {
    // AGENT-10: a failed request (e.g. a 429 Pi retries) fires turn_end too, but is no turn.
    if (event?.message?.stopReason === "error") return;
    turns += 1;
    if (turns >= MAX_TURNS) ctx.abort();
  });
}
