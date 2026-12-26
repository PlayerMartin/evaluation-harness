// PLAN-1, PLAN-4: the run starts in a planning phase without edits; submit_plan or PLAN_TURNS turns open the implementation.
import { execFileSync } from "node:child_process";
import { copyFileSync, existsSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const PLAN_TURNS = 40;
const LOGS_DIR = "/logs/agent"; // mounted from the host
const PLAN_NOTICE =
  "You start in the planning phase. Explore the code and run commands to understand the task, but do not make changes " +
  "in the repository, every change is reverted and edit and write calls are refused. Scratch files belong in /tmp. " +
  "When the fix is understood, call submit_plan. The implementation phase starts then, and edit and write work.";
const ACCEPTED =
  "Plan accepted. The implementation phase starts now: edit and write work and changes are kept. " +
  "Implement the plan. You may deviate from it where the code requires it.";
const FORCED =
  "The planning phase is over. The implementation phase starts now: edit and write work and changes are kept. " +
  "Implement your solution.";
const EDIT_REFUSED =
  "[plan mode] You are still planning, so edit and write are refused. Use bash for scratch files in /tmp, or call " +
  "submit_plan to start the implementation phase.";
const PLAN_REFUSED = "[plan mode] The planning phase is over, so submit_plan is refused. Go on with the implementation.";

const PARAMETERS = {
  type: "object",
  properties: {
    requirements: {
      type: "array",
      description: "Every requirement the task states, one per item",
      items: { type: "string" },
    },
    steps: {
      type: "array",
      description: "The implementation steps in order",
      items: {
        type: "object",
        properties: {
          description: { type: "string", description: "What to change" },
          files: { type: "array", description: "The files this step changes", items: { type: "string" } },
        },
        required: ["description", "files"],
      },
    },
    test: { type: "string", description: "The command or commands that will check the result" },
  },
  required: ["requirements", "steps", "test"],
};

type Plan = { requirements: string[]; steps: { description: string; files: string[] }[]; test: string };

function planMarkdown(plan: Plan): string {
  const requirements = plan.requirements.map((requirement) => `- ${requirement}`);
  const steps = plan.steps.map((step, i) => `${i + 1}. ${step.description}\n   Files: ${step.files.join(", ")}`);
  return (
    `# Plan\n\n## Requirements\n\n${requirements.join("\n")}\n\n` +
    `## Steps\n\n${steps.join("\n")}\n\n## Test\n\n${plan.test}\n`
  );
}

function git(args: string[], index: string, input = ""): string {
  // The temporary index leaves the agent's own staging area alone.
  const env = { ...process.env, GIT_INDEX_FILE: index };
  return execFileSync("git", args, { encoding: "utf8", env, input, maxBuffer: 2 ** 30, stdio: "pipe" });
}

// PLAN-2: the working tree as a git tree id, untracked files included, ignored files (node_modules, builds) not.
function snapshot(index: string): string {
  const own = execFileSync("git", ["rev-parse", "--git-path", "index"], { encoding: "utf8" }).trim();
  if (existsSync(own)) copyFileSync(own, index);
  git(["add", "-A", ":/"], index);
  return git(["write-tree"], index).trim();
}

// Puts every file changed since the snapshot back and returns the changed paths.
function restore(tree: string, index: string): string[] {
  const now = snapshot(index);
  if (now === tree) return [];
  const root = execFileSync("git", ["rev-parse", "--show-toplevel"], { encoding: "utf8" }).trim();
  const diff = ["-C", root, "diff", "--name-only", "--no-renames", "-z"];
  const added = git([...diff, "--diff-filter=A", tree, now], index).split("\0").filter(Boolean);
  const others = git([...diff, "--diff-filter=a", tree, now], index).split("\0").filter(Boolean);
  // recursive: git names a repository inside the repository (a clone, a worktree) as one path, its folder.
  for (const path of added) rmSync(join(root, path), { recursive: true, force: true });
  git(["read-tree", tree], index);
  git(["-C", root, "checkout-index", "-f", "-z", "--stdin"], index, others.map((path) => `${path}\0`).join(""));
  return [...added, ...others];
}

export default function (pi: any) {
  const index = join(tmpdir(), `plan-mode-index-${process.pid}`);
  let phase = "start";
  let turns = 0;
  let tree = "";

  pi.registerTool({
    name: "submit_plan",
    label: "Submit plan",
    description: "Submit the implementation plan. This ends the planning phase and starts the implementation phase.",
    promptSnippet: "Submit the implementation plan and start implementing",
    parameters: PARAMETERS,
    async execute(_toolCallId: string, plan: Plan) {
      // PLAN-6: outside a container (AGENT-4) there is no logs dir and the plan is only in the session.
      if (existsSync(LOGS_DIR)) writeFileSync(join(LOGS_DIR, "plan.md"), planMarkdown(plan));
      phase = "implementation";
      return { content: [{ type: "text", text: ACCEPTED }], details: { plan } };
    },
  });

  pi.on("before_agent_start", () => {
    if (phase !== "start") return;
    phase = "planning";
    tree = snapshot(index);
    return { message: { customType: "plan-mode", content: PLAN_NOTICE, display: true } };
  });

  // PLAN-1, PLAN-4: refused here, not taken off the tool list: a new list would drop the prompt cache.
  pi.on("tool_call", (event: any) => {
    const edits = event.toolName === "edit" || event.toolName === "write";
    if (phase === "planning" && edits) return { block: true, reason: EDIT_REFUSED };
    if (phase === "implementation" && event.toolName === "submit_plan") return { block: true, reason: PLAN_REFUSED };
  });

  pi.on("tool_result", (event: any) => {
    if (phase !== "planning" || event.toolName !== "bash") return;
    const paths = restore(tree, index);
    if (paths.length === 0) return;
    const shown = paths.slice(0, 20).join(", ") + (paths.length > 20 ? ` and ${paths.length - 20} more` : "");
    const text = `[plan mode] You are still planning, so these changes were reverted: ${shown}`;
    return { content: [...event.content, { type: "text", text }] };
  });

  pi.on("turn_end", (event: any) => {
    if (phase !== "planning" || event.outcome !== "completed") return;
    turns += 1;
    // PLAN-4: a reply without a tool call, or cut at max_tokens, would end the run before any work.
    const endsRun = event.message.stopReason === "stop" || event.message.stopReason === "length";
    if (turns < PLAN_TURNS && !endsRun) return;
    phase = "implementation";
    const notice = { type: "custom_message", customType: "plan-mode", content: FORCED, display: true };
    return { entries: [...event.entries, notice], continue: true };
  });
}
