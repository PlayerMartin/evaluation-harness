// AGENT-10: ends the Pi run once MAX_TURNS turns have completed. Adds no prompt text; Pi then exits 0.
const MAX_TURNS = 100;

export default function (pi: any) {
  let turns = 0;
  pi.on("turn_end", (_event: any, ctx: any) => {
    turns += 1;
    if (turns >= MAX_TURNS) ctx.abort();
  });
}
