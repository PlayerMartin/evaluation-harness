# 09 Scheduler (draft)

One queue for everything that needs the endpoint or the machine: EvalHarness runs and local commands (e.g. grading or
analysing the patches of a finished run). It runs one item at a time, so nothing competes for the endpoint's parallel
requests or causes timeouts by loading the machine. It calls EvalHarness as it is and is no part of it. It can be fixed
and updated while an item runs. Windows only.

```
uv run --no-sync python scripts/scheduler/scheduler.py <command>

work                                            keep the queue going, in this terminal, until Ctrl-C
list                                            running item, queue, last finished items
add <setup.yaml | run-dir>                      queue an EvalHarness run, or the resume of one
add --name <name> [--hours <h>] -- <command>    queue any other command
move <id> <position>                            1 = next
remove <id>
requeue <id>                                    put a finished or failed item back
stop                                            stop the running item now and pause the queue
kill                                            end whatever runs at once, if `stop` doesn't work
resume                                          continue a paused queue
```

## Terms

| Term | Meaning |
|---|---|
| Item | One entry of the queue: one run setup (or run dir), or one command |
| Checkout | The main checkout or a worktree. An EvalHarness item runs with the code and `.venv` of its checkout |
| Step | One short process that looks at the queue, does what is due (e.g. start the next item) and exits |
| Worker | The loop behind `work`: it only starts a step every few seconds |
| Holder | A small process per item that starts it, passes a stop on and writes its exit code. The item ends with it |

## Requirements

### Queue

- **SCHED-1** The queue is `runs/queue.json` in the main checkout, whichever checkout a command is called from. Every
  command works while an item runs, and two at once never lose a change.
- **SCHED-2** An item has an id that is never reused, and one state: `queued`, `running`, `done` (exit code 0) or
  `failed`. New items go to the end.
- **SCHED-3** `add <setup.yaml>`: the checkout is the one the file lies in. The file must load with that checkout's own
  setup check (SETUP-3), so a typo is an error at once. Everything else EvalHarness checks shows when the item starts.
  The file is read again at the start, so later edits count.
- **SCHED-4** `add … -- <command>`: runs without a shell, in the folder it was added from, which can be any folder.
  `--hours` is the user's estimate.
- **SCHED-29** Every command works from any worktree and any other folder. It is always carried out by the main
  checkout's scheduler and `.venv`, whichever copy was called: a worktree's older or newer copy never touches the queue.
- **SCHED-5** `move` and `remove` take every queued item, a stopped one included (SCHED-13). For the running one they
  fail and name `stop`. `remove` never deletes a run dir.
- **SCHED-6** `requeue` puts a `done` or `failed` item first in the queue, with everything it remembers (SCHED-14).

### Running

- **SCHED-7** One item runs at a time, always the first queued one. A second `work` fails. An empty queue waits for new
  items.
- **SCHED-8** An EvalHarness item is `uv run --no-sync evalharness run <target>` in its checkout. No `uv sync`, as it
  would replace programs in use. Before each item the scheduler waits until no EvalHarness started outside it is
  running, and looks again every 60 seconds.
- **SCHED-9** A failed item doesn't stop the queue, but two in a row that each failed within a minute pause it: then the
  cause is probably not the item. Nothing is retried: trials that ended as `error` (EXEC-6) stay as EvalHarness left
  them, and `list` shows their number.
- **SCHED-10** An item's console output goes to `runs/queue/<id>-<name>.log`.

### Stopping

- **SCHED-11** `stop` interrupts the running item at once, as Ctrl-C in its terminal would; one that started less than 3
  seconds ago when it is 3 seconds old, as an earlier Ctrl-C can get lost. EvalHarness then cancels its running trials,
  removes their containers and keeps every finished trial (EXEC-14 to 16); the work of the cancelled trials is lost.
  What still runs after 5 minutes is killed.
- **SCHED-12** Only `stop` and `kill` end an item early. Ctrl-C in the worker's terminal, or closing it, ends only the
  worker: the item goes on, and the next `work` takes over from there.
- **SCHED-30** `kill` is the backup for `stop`. It ends the item's holder, and Windows ends every process the item
  started together with the holder, however the holder ends. So nothing of an item outlives it, also when the holder
  crashes or is ended in the Task Manager. `kill` needs only the holder's files, no readable `queue.json`. The item is
  then treated as a stopped one (SCHED-13).
- **SCHED-31** Containers belong to Docker and would outlive the item. So whenever an EvalHarness item has ended, in any
  way, the containers still left of its run's attempts (EXEC-17) are removed, and no others. Containers that a
  command started are not known to the scheduler.
- **SCHED-32** An item that runs but is not in `queue.json` (deleted or damaged file) is shown by `list`, no other item
  starts beside it, and `kill` ends it.
- **SCHED-13** The stopped item becomes the first queued one and the queue is paused, so it can be moved or removed
  before `resume`.
- **SCHED-14** An EvalHarness item remembers its run dir from its first start, and continues that run when it starts
  again (EXEC-11, 12). A command starts from the beginning.
- **SCHED-15** An item whose holder is gone without an exit code (crash, reboot) becomes the first queued one again. The
  queue is paused only if that happened within a minute of the start, as it would probably repeat forever.

### Updating the scheduler

- **SCHED-16** A running item depends only on its holder, never on the worker or a step. So whatever happens to those,
  it goes on, and its result is picked up by the next step that works.
- **SCHED-17** Every step is a new process that loads the scheduler's code from the main checkout. So a new version is
  live a few seconds after it is merged, without a restart, and the queue stays as it is. The holder's code is loaded
  when an item starts: a new version of it counts from the next item on, and until then the new scheduler manages an
  item of an earlier one.
- **SCHED-18** A step that crashes changes nothing in the queue. The worker prints the error and starts the next step,
  until a fixed version works.
- **SCHED-19** Every version lists, stops, kills, moves, resumes and finishes items that an earlier version queued or
  started. For that:
  - Scheduler and holder share only the files `runs/queue/<id>.lock`, `.pid`, `.stop` and `.exit`. Their names and
    meaning stay; a new version may only add to them. The worker calls `scripts/scheduler/scheduler.py step`, which
    stays too.
  - `tests/` keeps a frozen copy of the holder and queue file of each version that changed them, and tests the current
    scheduler with an item each of them started.
  - `queue.json` holds a format number. A new field has a default and keeps the number; a field the code doesn't know is
    ignored, so a version can also be taken back. A change that older code can't read raises the number, converts the
    file and keeps the old one beside it. Code that finds another format than its own, or an unreadable file, changes
    nothing and says so.
- **SCHED-20** The scheduler's code is in `scripts/scheduler/`. Limit: an update must be merged alone, without changes
  to `src/`, since every new trial of a running item loads that folder of its checkout again.

### Endpoint

- **SCHED-21** Before and after each EvalHarness item, the endpoint's complete answer to `/v1/model/info`, for all
  models, is saved unchanged as `runs/queue/endpoint/<time>.json`, and the item remembers both files. The files stay out
  of git: the answer holds internal addresses and may hold credentials.
- **SCHED-22** Each answer is compared with the one saved before it. Every difference in the models of the study is
  printed and kept with the item (field, old value, new value), and `list` shows it. A field that may hold a credential
  is named without its values. Of other models only the names are given.
- **SCHED-23** If the item's model has another `model_source` or `quantization` than the expected one (constants per
  model), the queue is paused before the item, since earlier controls no longer hold. Other differences never pause it.
- **SCHED-24** No answer, or the item's model is missing → the item waits and the endpoint is asked again every 5
  minutes. After an item, a missing answer is only noted.

### List and estimates

- **SCHED-25** `list` shows for each item its position, id, name, state, finished of all trials, estimated time left
  and expected end; for a paused or waiting queue also the reason, and whether a worker is running; and the last 5
  finished items with their duration.
- **SCHED-26** Estimate of an EvalHarness item: for each trial left, the mean duration of that task's finished trials
  with the same dataset and model in any run below `runs/`, summed and divided by `concurrency`. A task without any
  counts as the mean of the others.
- **SCHED-27** From 10 finished trials on, the estimate is scaled by how long these took against their own estimate, so
  a feature that makes trials longer shows.
- **SCHED-28** Without data or `--hours` the time is `?`, and so is the expected end of every item after it.

## Non-goals

- Several items at once, or trials of different runs mixed.
- Priorities, dependencies between items, start times.
- Moving finished runs to their folder, regrading, analysis: queue a command for it.
- Updating the code an item itself runs with: that is EvalHarness in the item's checkout.

## Scenarios

- **Two kinds** (SCHED-3, 4, 7): a setup and a grading command are queued → the command starts only after the run ended.
- **Worktree** (SCHED-3, 8): a setup below `.worktrees/<name>/` is added from the main checkout → it runs there, with
  that branch's extension.
- **Typo** (SCHED-3): a setup with an unknown key → `add` fails naming it, the queue is unchanged.
- **Reorder** (SCHED-1, 5): an item runs, two wait → `move` swaps the two; `move` and `remove` of the running one fail.
- **Stop and continue** (SCHED-11, 13, 14): 62 of 120 trials finished, 4 running → `stop` → the item is first, the queue
  paused; after `move <id> 2` and `resume` the next item runs, then the stopped one resumes in the same run dir with 58
  trials.
- **Stop and remove** (SCHED-5, 13): a stopped item is removed → it leaves the queue, its run dir stays.
- **Stop at the start** (SCHED-11): an item is stopped right after its start → it ends within seconds.
- **Stop fails** (SCHED-30, 31): an item doesn't react to `stop` → `kill` → all its processes and its run's containers
  are gone, another run's containers stay, the item is first and the queue paused.
- **Forgotten item** (SCHED-30, 32): `queue.json` is deleted during an item → `list` names it, the next item waits,
  `kill` ends it.
- **Item of an earlier version** (SCHED-17, 19): a new version is merged during an item → `list` shows its progress;
  `stop`, `move` and `resume` work, and it goes on in the same run dir.
- **From a worktree** (SCHED-29): `move` is called in a worktree whose branch has an old scheduler → the main checkout's
  one does it.
- **Stopped command** (SCHED-14): a command is stopped → on `resume` it starts from the beginning.
- **Broken setup** (SCHED-6, 9): an item's image is missing → EvalHarness exits 1 → `failed`, the next item starts. The
  image is built, `requeue` → the item runs next.
- **Everything fails** (SCHED-9): two items fail within seconds → the queue is paused, the others keep their place.
- **Trial errors** (SCHED-9): a run ends with 2 `error` trials → `done`, `list` shows 2 errors, none is run again.
- **Started by hand** (SCHED-8): an EvalHarness run goes on in another terminal → the next item waits for its end.
- **Terminal closed** (SCHED-12, 16): the worker's terminal is closed during an item and `work` started an hour later →
  the item ran on and is shown as running, or as finished with its exit code.
- **Reboot** (SCHED-15): the machine restarts during an item → the next `work` resumes that run.
- **Bug fixed during a run** (SCHED-16 to 18): a merged version crashes in every step → the item runs on, the worker
  prints the error; the fix is merged → the next step works, the queue is as before.
- **Other format** (SCHED-19): the code finds a queue file of a newer format → it changes nothing, naming
  both formats.
- **Outage** (SCHED-24): the endpoint doesn't answer → the item waits, `list` says why; once it answers, it starts.
- **New checkpoint** (SCHED-22, 23): the item's model has another `model_source` → it doesn't start, the queue is paused
  and names the old and new value.
- **Smaller change** (SCHED-21, 22): a model's `max_output_tokens` changed since the last item → the item runs, the
  difference is kept with it, both answers are saved.
- **Slow feature** (SCHED-27): 10 trials took twice their estimate → the time left doubles.
- **No data** (SCHED-28): a command without `--hours` → its time is `?`, and so are the ends after it.
