# Feature: plan mode

The run starts with a planning phase without edits, followed by the implementation. Extension:
`src/evalharness/extensions/plan_mode.ts`.

## Requirements

- **PLAN-1** In the planning phase the tools are the default ones without `edit` and `write`, plus `submit_plan`. One
  fixed message after the task prompt explains the phase.
- **PLAN-2** After every `bash` call in the planning phase the working tree is compared with its state at the start
  (untracked files included, ignored files not). Changed files are put back and the call's result names them. The
  agent's staging area, branches and commits are left alone.
- **PLAN-3** `submit_plan` takes the task's requirements, the steps with the files each one changes, and the test
  command. Its result says that the implementation phase has started; the plan is kept as `details.plan` (AGENT-14).
- **PLAN-4** The implementation phase has the default tools and no restrictions. It starts with `submit_plan`;
  otherwise, with one fixed message, after 40 planning turns (a constant in the file) or when the model replies without
  a tool call or its reply is cut at `max_tokens`, which would end the run before any work.
- **PLAN-5** Planning turns count toward the turn limit (AGENT-10).
- **PLAN-6** The submitted plan is also saved as `attempt-<n>-<token>/agent/plan.md`: the requirements, the numbered
  steps with their files, and the test command. Without `submit_plan` there is no such file. Outside a trial
  (AGENT-4) it is not written. The agent is not told about it.

## Scenarios

- **Plan submitted** (PLAN-1..4, 6): during planning a `bash` call changes a tracked file and creates a new one → both
  are reverted and named in the result; after `submit_plan` the next request offers `edit` and `write`, and changes
  stay; `agent/plan.md` holds the plan.
- **No plan** (PLAN-4): the model replies without a tool call during planning → the implementation phase starts and the
  run goes on; there is no `agent/plan.md`.
- **Planning too long** (PLAN-4): 40 planning turns without `submit_plan` → the next request offers `edit` and `write`
  and carries the fixed message.
