// GOAL-1: when the worker stops, a fresh Pi session of the same model tries the solution; its problems go back.
import { execFileSync, spawn } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, readdirSync, readFileSync } from "node:fs";
import { renameSync, rmSync, writeFileSync } from "node:fs";
import { join, resolve } from "node:path";

const MAX_ROUNDS = 3;
const PI = "/opt/pi/pi"; // AGENT-2
const EVALUATOR_SESSION = "/tmp/pi-agent/extensions/goal_evaluator/evaluator_session.ts";
const SESSIONS_DIR = "/logs/agent/evaluator"; // GOAL-5: beside the worker's sessions, so never taken for one of them
const TMP = "/tmp";
const PI_TMP = ["pi-agent", "jiti", "node-compile-cache"]; // Pi's own files in /tmp
const KEEP = "/opt/goal-evaluator"; // GOAL-3: the harness's data, not in the /tmp the agents work in
const CHANGE = join(TMP, "change.diff"); // for the evaluator, deleted with its /tmp
const INDEX = join(KEEP, "index");
const OBJECTS = join(KEEP, "objects");
const REPO_TAR = join(KEEP, "repo.tar");
const WORKER_TMP = join(KEEP, "worker-tmp");
// GOAL-5: numbered only once it is read, as the evaluator can see this name and must not learn of earlier rounds.
const VERDICT = join(SESSIONS_DIR, "verdict.json");
const PRIVATE = /\/logs\/agent|\/opt\/goal-evaluator/; // the same as in evaluator_session.ts

// The evaluator's prompt: intro, task and the worker's last message, instructions.
const PROMPT_INTRO =
  "Another engineer worked on the task below in this repository and considers it finished. Evaluate whether the " +
  "current implementation completes the task.";
const PROMPT_INSTRUCTIONS = `The complete change is in ${CHANGE}; the working directory already contains it.

Go through the requirements the task states and check that the implementation meets each one. Verify it by running the \
code, not only by reading it or trusting the final message: use the existing tests, sample inputs and the edge cases \
that the task implies.

The aim is a fair judgement, not to find as many faults as possible. If the implementation does what the task asks and \
handles these edge cases correctly, it is done, even if you would have solved it differently.

Report a problem only if a requirement is not met, a result is wrong or existing behaviour is broken, and you have \
confirmed it with a command. Include that command. The engineer does not have your scratch files, so it must work \
without them.

Do not fix anything. Put scratch files in /tmp. All your files and changes are discarded when you finish.

Finish by calling submit_verdict.`;

// The message to the worker: intro, problems, instructions.
const FEEDBACK_INTRO = "An independent evaluator tried your solution and thinks the task is not done yet:";
const FEEDBACK_INSTRUCTIONS =
  "Check each point against the task. Fix what is right, and leave what is not. Then finish.";

type Problem = { problem: string; command: string };
type Verdict = { done: boolean; problems: Problem[] };

function gitPath(...args: string[]): string {
  return resolve(execFileSync("git", ["rev-parse", ...args], { encoding: "utf8" }).trim());
}

// Own index and object store, so that the snapshots leave no trace in the repository.
function git(args: string[]): string {
  const objects = { GIT_OBJECT_DIRECTORY: OBJECTS, GIT_ALTERNATE_OBJECT_DIRECTORIES: gitPath("--git-path", "objects") };
  const env = { ...process.env, ...objects, GIT_INDEX_FILE: INDEX };
  return execFileSync("git", args, { encoding: "utf8", env, maxBuffer: 2 ** 30, stdio: "pipe" });
}

// The working tree as a git tree id, untracked files included, ignored files not.
function snapshot(): string {
  const own = gitPath("--git-path", "index");
  if (existsSync(own)) copyFileSync(own, INDEX);
  git(["add", "-A", ":/"]);
  return git(["write-tree"]).trim();
}

// Every path below `dir`, and whether it is a directory; symlinks are not followed.
function listPaths(dir: string, paths = new Map<string, boolean>()): Map<string, boolean> {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    paths.set(path, entry.isDirectory());
    if (entry.isDirectory()) listPaths(path, paths);
  }
  return paths;
}

function restoreRepo(root: string, before: Map<string, boolean>): void {
  for (const [path, isDirectory] of listPaths(root)) {
    if (before.get(path) !== isDirectory) rmSync(path, { recursive: true, force: true });
  }
  execFileSync("tar", ["-xf", REPO_TAR, "-C", root], { stdio: "pipe" });
}

function scratchFiles(dir: string): string[] {
  return readdirSync(dir).filter((name) => !PI_TMP.includes(name)).map((name) => join(dir, name));
}

function moveScratchFiles(from: string, to: string): void {
  const paths = scratchFiles(from);
  // mv, not rename: directories that come from the image can't be renamed on overlayfs.
  if (paths.length > 0) execFileSync("mv", [...paths, to], { stdio: "pipe" });
}

// What the evaluator started inherits GOAL_VERDICT_FILE, also after its parent is gone.
function killEvaluatorProcesses(): void {
  for (const pid of readdirSync("/proc").filter((name) => /^\d+$/.test(name))) {
    try {
      const env = readFileSync(`/proc/${pid}/environ`, "utf8").split("\0");
      if (env.includes(`GOAL_VERDICT_FILE=${VERDICT}`)) process.kill(Number(pid), "SIGKILL");
    } catch {
      // ended meanwhile, or another user's
    }
  }
}

// GOAL-3: runs the evaluator between a copy of the worker's state and its return.
async function evaluateIsolated(prompt: string, change: string): Promise<string> {
  const root = gitPath("--show-toplevel");
  const before = listPaths(root);
  execFileSync("tar", ["--exclude=node_modules", "-cf", REPO_TAR, "-C", root, "."], { stdio: "pipe" });
  try {
    moveScratchFiles(TMP, WORKER_TMP);
    writeFileSync(CHANGE, change);
    return await runEvaluator(prompt);
  } finally {
    killEvaluatorProcesses();
    for (const path of scratchFiles(TMP)) rmSync(path, { recursive: true, force: true });
    moveScratchFiles(WORKER_TMP, TMP);
    restoreRepo(root, before);
    rmSync(REPO_TAR);
  }
}

function runEvaluator(prompt: string): Promise<string> {
  const args = ["--print", "--mode", "json", "--session-dir", SESSIONS_DIR, "--no-extensions", "-e", EVALUATOR_SESSION];
  const env = { ...process.env, GOAL_VERDICT_FILE: VERDICT };
  return new Promise((resolve, reject) => {
    const child = spawn(PI, [...args, prompt], { env, stdio: ["ignore", "ignore", "pipe"] });
    let stderr = "";
    child.stderr.on("data", (data) => (stderr += data));
    child.on("error", reject);
    // exit, not close: a server the evaluator left running may hold stderr open.
    child.on("exit", () => resolve(stderr));
  });
}

function messageText(message: any): string {
  if (typeof message?.content === "string") return message.content;
  return (message?.content ?? []).filter((c: any) => c.type === "text").map((c: any) => c.text).join("\n");
}

function evaluatorPrompt(task: string, finalMessage: string): string {
  const input = `<task>\n${task}\n</task>\n\n<final_message>\n${finalMessage}\n</final_message>`;
  return [PROMPT_INTRO, input, PROMPT_INSTRUCTIONS].join("\n\n");
}

function feedback(problems: Problem[]): string {
  const items = problems.map((p, i) => `${i + 1}. ${p.problem}\n   Shown by: ${p.command}`);
  return [FEEDBACK_INTRO, ...items, FEEDBACK_INSTRUCTIONS].join("\n\n");
}

export default function (pi: any) {
  if (!existsSync(PI)) return; // AGENT-4: started on the host, whose /tmp and processes are the user's

  let base = "";
  let rounds = 0;

  pi.on("before_agent_start", () => {
    if (base) return;
    for (const dir of [OBJECTS, WORKER_TMP, SESSIONS_DIR]) mkdirSync(dir, { recursive: true });
    base = snapshot();
  });

  // GOAL-3: the worker can't read the sessions or the harness's data either.
  pi.on("tool_call", (event: any) => {
    if (event.toolName !== "bash" && event.toolName !== "read") return;
    if (PRIVATE.test(event.input.command ?? event.input.path ?? "")) {
      return { block: true, reason: "This path belongs to the harness and is not available." };
    }
  });

  pi.on("agent_before_settle", async (event: any, ctx: any) => {
    if (rounds >= MAX_ROUNDS || event.outcome !== "completed" || event.continue) return;
    rounds += 1;
    const messages = ctx.sessionManager.getEntries().map((entry: any) => entry.message);
    const task = messageText(messages.find((m: any) => m?.role === "user"));
    const finalMessage = messageText(messages.filter((m: any) => m?.role === "assistant").at(-1));
    const change = git(["diff", base, snapshot()]);

    const stderr = await evaluateIsolated(evaluatorPrompt(task, finalMessage), change);
    // GOAL-5: what the evaluator got and answered, beside its session.
    writeFileSync(join(SESSIONS_DIR, `change-${rounds}.diff`), change);
    // GOAL-6: Pi reports the error on stderr and settles, so the run ends normally with a warning (EXEC-20).
    if (!existsSync(VERDICT)) throw new Error(`goal evaluator gave no verdict in round ${rounds}: ${stderr.trim()}`);
    const verdictFile = join(SESSIONS_DIR, `verdict-${rounds}.json`);
    renameSync(VERDICT, verdictFile);
    const verdict: Verdict = JSON.parse(readFileSync(verdictFile, "utf8"));

    const record = { type: "custom", customType: "goal-evaluator", data: { round: rounds, ...verdict } };
    if (verdict.done || verdict.problems.length === 0) return { entries: [...event.entries, record] };
    const content = feedback(verdict.problems);
    const message = { type: "custom_message", customType: "goal-evaluator", content, display: true };
    return { entries: [...event.entries, record, message], continue: true };
  });
}
