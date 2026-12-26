// GOAL-2: loaded only in the evaluator's own Pi session: its verdict tool, turn limit and default bash timeout.
import { writeFileSync } from "node:fs";

const MAX_TURNS = 20;
const HALFWAY_TURNS = Math.floor(MAX_TURNS / 2);
const DEFAULT_TIMEOUT_SEC = 600; // as AGENT-17
const HALFWAY_NOTICE =
  `You have used ${HALFWAY_TURNS} of your ${MAX_TURNS} turns. Check the most important open requirements next, and call ` +
  "submit_verdict as soon as you can judge the solution.";
const LAST_TURN_NOTICE = "This is your last turn. Call submit_verdict now with what you have found so far.";

// GOAL-3: the sessions and the harness's own files; the same as in index.ts.
const PRIVATE = /\/logs\/agent|\/opt\/goal-evaluator/;

const PARAMETERS = {
  type: "object",
  properties: {
    done: { type: "boolean", description: "True if the solution fulfils the task" },
    problems: {
      type: "array",
      description: "The most serious problems first, at most 3; empty if done",
      maxItems: 3,
      items: {
        type: "object",
        properties: {
          problem: { type: "string", description: "What is wrong and which requirement it violates" },
          command: { type: "string", description: "A command or input that shows the problem without any file you created" },
        },
        required: ["problem", "command"],
      },
    },
  },
  required: ["done", "problems"],
};

export default function (pi: any) {
  let turns = 0;

  pi.registerTool({
    name: "submit_verdict",
    label: "Submit verdict",
    description: "Submit the final verdict on the solution. This ends the evaluation.",
    promptSnippet: "Submit the final verdict and end the evaluation",
    parameters: PARAMETERS,
    async execute(_toolCallId: string, verdict: unknown) {
      writeFileSync(process.env.GOAL_VERDICT_FILE ?? "", JSON.stringify(verdict));
      return { content: [{ type: "text", text: "Verdict saved." }], details: { verdict }, terminate: true };
    },
  });

  pi.on("before_agent_start", () => pi.setActiveTools(["read", "bash", "submit_verdict"]));

  pi.on("tool_call", (event: any) => {
    if (PRIVATE.test(event.input.command ?? event.input.path ?? "")) {
      return { block: true, reason: "This path belongs to the harness and is not available." };
    }
    if (event.toolName === "bash" && event.input.timeout === undefined) event.input.timeout = DEFAULT_TIMEOUT_SEC;
  });

  pi.on("turn_end", (event: any, ctx: any) => {
    if (event.outcome !== "completed") return;
    turns += 1;
    if (turns >= MAX_TURNS) {
      ctx.abort();
      return;
    }
    if (turns !== HALFWAY_TURNS && turns !== MAX_TURNS - 1) return;
    const content = turns === HALFWAY_TURNS ? HALFWAY_NOTICE : LAST_TURN_NOTICE;
    const notice = { type: "custom_message", customType: "turn-limit", content, display: true };
    return { entries: [...event.entries, notice] };
  });
}
