// Packaged by evalharness: ends the run after MAX_TURNS completed model turns. Adds nothing to the prompt.
import { writeFileSync } from "node:fs";

const MAX_TURNS = __MAX_TURNS__;

export default function (pi: any) {
  let turns = 0;
  pi.on("turn_end", (_event: any, ctx: any) => {
    turns += 1;
    if (turns < MAX_TURNS) return;
    const marker = process.env.EVALHARNESS_TURN_LIMIT_MARKER;
    if (marker) {
      try {
        writeFileSync(marker, String(turns));
      } catch {
        // Only a diagnostic; stopping the run is what matters.
      }
    }
    ctx.abort();
  });
}
