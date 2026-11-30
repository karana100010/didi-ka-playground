# Writer GEPA and Latency Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Better answers from Plan-and-Execute's writer through GEPA, and faster answers through per-call timing and an optional code-worded path, each adopted only behind measured gates.

**Architecture:**
- Every `ctx.llm` call is tagged with a purpose. The flow eval records each call's time and, on request, the writer's exact prompt.
- A pure-Python writer metric scores answers in code. `scripts/dspy_writer.py` (DSPy in `.dspy-venv` only) runs GEPA on the writer's instructions.
- The winning instructions move into a text file, as the projection extractor's did.
- A new pref, `writer='code_when_simple'`, words single-register answers with the existing `plain_answer` instead of calling the LLM.

**Tech Stack:** Python 3.11, FastAPI app (`server/`), pytest; DSPy 3.4.1 with GEPA in `.dspy-venv`; Gemma 4 26B on Bhashini; reflection model `claude-cli/claude-opus-5-5`.

**Spec:** `docs/superpowers/specs/2026-11-09-writer-gepa-and-latency-design.md`

## Global Constraints

- The app never imports DSPy: DSPy code runs only under `.dspy-venv/bin/python`. Anything the app or pytest imports (the metric) is plain Python.
- Scores are computed in code, with no LLM judge. Every lost point has a written reason, and GEPA reads those reasons.
- No few-shot demos: source ids are random per workspace. GEPA optimises instructions only.
- The task model is `bhashini/google/gemma-4-26B-A4B-it`, at temperature 0.2 for the writer, as in production.
- Defaults don't change: `PREF_DEFAULTS['writer']` is `'llm'`, and the production `WRITER` text changes only after the Task 5 gate passes.
- Eval files hold mock-didi data only (`data/mock`), and live under `eval/`.
- **Gates (from the spec):**
  - writer held-out score ≥ baseline + 0.02;
  - `pe_code` paired verified-correct 95% lower bound ≥ −0.02 against the 29 Oct runs;
  - writer p50 ms not higher;
  - `pe_fast` p50 seconds ≥ 0.4 s below `pe_code`.

## Review Focus

1. A didi whose language isn't Hindi (D-008, Tamil) gets her answer in her own script: the metric's language check uses her script, and code-worded answers still pass through `runner.in_her_language`. *Tests: Task 3 `test_language_uses_her_script`, Task 6 `test_code_wording_skipped_when_refused` / the D-008 case in the Task 7 run.*
2. When consent was refused or partial, the answer says what couldn't be read, and the fast path doesn't fire. *Tests: Task 3 `test_missing_mention_loses_content`, Task 6 `test_code_wording_skipped_when_refused`.*
3. Cached or replayed LLM calls (demo cache, run replay) don't count as fast real calls. *Test: Task 1 `test_cached_calls_are_marked`.*
4. A question that needs two registers still goes to the LLM writer. *Test: Task 6 `test_two_registers_use_the_writer`.*
5. A run whose answer was worded by code has no writer prompt and is skipped by the dataset builder, not crashed on. *Test: Task 4 `test_runs_without_writer_prompt_are_skipped`.*

---

### Task 1: Tag every LLM call with a purpose and record per-call timings

**Files:**
- Modify: `server/agents/context.py:108-147` (`RunContext.llm`)
- Modify: `server/agents/plan_execute.py:128` (planner call), `server/agents/writer.py:107`, `server/agents/critic.py:49`, `server/agents/projection.py:249`, `server/agents/earnings.py:123`
- Modify: `scripts/eval_flows.py` (`run_case` return value; new `latency_table(runs)` used by `report()`)
- Test: `tests/test_m19_inference.py`

**Interfaces:**
- Produces: `RunContext.llm(messages, tools=None, max_tokens=900, temperature=0.2, model=None, stop=None, purpose='other')`. The `llm` and `llm_detail` events gain `purpose: str`.
- Produces: each eval run dict gains `calls: list[{'purpose': str, 'ms': int | None, 'cached': bool}]`, in call order.
- Produces: `eval_flows.latency_table(runs: list[dict]) -> str`, a markdown table with one row per (flow, purpose): calls per run, p50 ms and p95 ms over uncached calls.
- Purposes used: `'planner'`, `'writer'`, `'critic'`, `'projection'`, `'earnings'`. Every other caller defaults to `'other'`.

- [ ] **Step 1: Write the failing tests** in `tests/test_m19_inference.py`:
  - `test_llm_events_carry_purpose(client, fake_llm)`: a Plan-and-Execute turn as in `test_m14_flows.py` (the planner JSON, then the writer text) emits `llm` events whose `data['purpose']` are `['planner', 'writer']`.
  - `test_cached_calls_are_marked(client, fake_llm)`: with `demo_cache=True`, running the same question twice gives `cached is True` on the second run's `llm` events.
  - `test_latency_table_skips_cached`: `latency_table([{'flow': 'pe_code', 'calls': [{'purpose': 'writer', 'ms': 700, 'cached': False}, {'purpose': 'writer', 'ms': 5, 'cached': True}]}])` contains `| pe_code | writer | 2.00 | 700 | 700 |`. Import `eval_flows` with `sys.path.insert(0, str(ROOT / 'scripts'))`.
- [ ] **Step 2: Run them to see them fail.** `.venv/bin/python -m pytest tests/test_m19_inference.py -v`. Expected: 3 FAIL (KeyError `'purpose'`, no `latency_table`).
- [ ] **Step 3: Add `purpose`** to `RunContext.llm`.
  - Emit it in `llm` and in `llm_detail`.
  - Leave it out of the replay-step digest, so recorded runs still replay.
  - Pass the purposes listed above at the five call sites.
- [ ] **Step 4: Record the calls in the eval.**
  - In `run_case`, build `calls` from the `llm` events (`purpose`, `ms`, `cached`).
  - Add `latency_table` and print it at the end of `report()`.
  - Append it to the existing report output, under a heading `## Time per LLM call`.
- [ ] **Step 5: Run the tests.** `.venv/bin/python -m pytest -q`. Expected: all pass (237 + 3), 7 skipped.
- [ ] **Step 6: Commit.** `git add server/agents scripts/eval_flows.py tests/test_m19_inference.py && git commit -m "Tag LLM calls with a purpose and record per-call timings in the flow eval"`

### Task 2: Capture the writer's prompt in eval runs

**Files:**
- Modify: `scripts/eval_flows.py` (`run_case`, `main`)
- Test: `tests/test_m19_inference.py`

**Interfaces:**
- Consumes: the `llm_detail` event with `purpose` (Task 1). Its `request.messages` is the exact list sent to the model.
- Produces: the CLI flag `--capture-writer`. With it, each run dict gains `writer_messages: list[dict] | None`: the `messages` of the run's first `writer` call, or `None` when no writer ran.
- Produces: `eval_flows.writer_messages(events: list[dict]) -> list[dict] | None`, a pure function over a run's events.

- [ ] **Step 1: Write the failing tests:**
  - `test_writer_messages_picks_first_writer_call`: given events `[{'type':'llm_detail','data':{'purpose':'planner','request':{'messages':[1]}}}, {'type':'llm_detail','data':{'purpose':'writer','request':{'messages':[2]}}}, {'type':'llm_detail','data':{'purpose':'writer','request':{'messages':[3]}}}]`, the result is `[2]`.
  - `test_writer_messages_none_without_writer`: events with only a planner call give `None`.
- [ ] **Step 2: Run them to see them fail.** `.venv/bin/python -m pytest tests/test_m19_inference.py -k writer_messages -v`. Expected: FAIL, no attribute `writer_messages`.
- [ ] **Step 3: Implement `writer_messages`** and the flag. `run_case(flow, case, model=GEMMA, timeout=240, capture=False)` stores `writer_messages` only when `capture` is set; `main` passes `args.capture_writer`.
- [ ] **Step 4: Confirm transient events reach the eval.** With the playground running locally (`.venv/bin/python -m uvicorn main:app --app-dir server --port 8800`), run `.venv/bin/python scripts/eval_flows.py --flows pe_code --cases D-001-savings --capture-writer --tag probe`. Expected: `eval/flows/probe.json` has a non-null `writer_messages` whose first message's `content` contains `Facts:`. If it's null, transient events aren't streamed to this client: emit a non-transient `writer_prompt` event from `writer.write` only when the session pref `capture_writer` is set, and use that instead. Delete `eval/flows/probe.json` afterwards.
- [ ] **Step 5: Run the tests.** `.venv/bin/python -m pytest -q`. Expected: all pass.
- [ ] **Step 6: Commit.** `git commit -am "Let the flow eval capture the writer's prompt"`

### Task 3: The writer metric, in plain Python

**Files:**
- Create: `scripts/writer_metric.py`
- Test: `tests/test_writer_metric.py`

**Interfaces:**
- Consumes: `eval_flows.figures_in(text) -> list[float]`, `eval_flows.near(a, b) -> bool`, `eval_flows.mentions(answer, table) -> bool`, and `writer.degenerate`, `writer.asks_permission`, `writer.leaks_setup`, `writer.speaks_as_her` (all `text -> bool`).
- Produces: `score(expect: dict, prompt_text: str, question: str, answer: str, language: str) -> tuple[float, list[str]]`. It returns a value in [0, 1] and the reasons for every lost point. `expect` is an `eval_flows` case's `expect`.
- Produces: the weight constants `CONTENT, LANGUAGE, BREVITY = 0.5, 0.2, 0.3`.
- Scoring:
  - **Zero, with its reason**, when the answer is empty or degenerate, asks permission, leaks setup, speaks as her, or has a figure of 100 or more that isn't near any figure in `prompt_text` or `question`.
  - **Content:** the share of `expect['figures']` groups found, plus the `expect['mention']` tables mentioned.
  - **Language:** 1 if at least 80% of letters are in her script (`hi` Devanagari U+0900–097F, `ta` Tamil U+0B80–0BFF, `en` Latin); otherwise that share.
  - **Brevity:** 1 at 5 sentences or fewer and 350 characters or fewer, falling linearly to 0 at 700 characters. More than 5 sentences costs 0.5 of it.

- [ ] **Step 1: Write the failing tests** in `tests/test_writer_metric.py`:
  - `test_perfect_answer_scores_one`: expect `{'figures': [[12000]]}`, prompt `'Facts: {"cumulative": 12000}'`, answer `'सुनीता जी, आपकी कुल बचत ₹12,000 है।'`, language `'hi'` → `(1.0, [])`.
  - `test_foreign_figure_scores_zero`: the same, but the answer says ₹13,000 → score `0.0`, and a reason containing `13000`.
  - `test_missing_mention_loses_content`: expect `{'figures': [[12000]], 'mention': ['loans']}`, an answer without a loans mention → score `0.75`, a reason containing `loans`.
  - `test_language_uses_her_script`: the Hindi answer scored with `language='ta'` → score `0.8` (content and brevity kept, language 0).
  - `test_long_answer_loses_brevity`: an 8-sentence, 700-character answer with the figure → score `0.7`.
- [ ] **Step 2: Run them to see them fail.** `.venv/bin/python -m pytest tests/test_writer_metric.py -v`. Expected: FAIL, no module `writer_metric`.
- [ ] **Step 3: Implement `score`** in `scripts/writer_metric.py`. It puts `server/` and `scripts/` on `sys.path` and imports the functions above.
- [ ] **Step 4: Run the tests.** `.venv/bin/python -m pytest tests/test_writer_metric.py -v`. Expected: 5 PASS.
- [ ] **Step 5: Commit.** `git add scripts/writer_metric.py tests/test_writer_metric.py && git commit -m "Add a code metric for the writer's answers"`

### Task 4: GEPA on the writer (`scripts/dspy_writer.py`)

**Files:**
- Create: `scripts/dspy_writer.py`
- Test: `tests/test_writer_metric.py` (dataset and render helpers, which import no DSPy)

**Interfaces:**
- Consumes: `writer_metric.score` (Task 3); `writer_messages` in eval runs (Task 2); `dspy_planner.bhashini_class()` and `dspy_planner.make_lm(model, max_tokens)` for the Gemma LM and the reflection LM.
- Produces:
  - `build_dataset(run_files: list[Path], seed=13) -> dict`, `{'train': [...], 'val': [...], 'test': [...]}`. Each item is `{'case', 'topic', 'language', 'expect', 'messages', 'question'}`. It deduplicates on (case, messages), skips runs whose `writer_messages` is `None`, and splits 60/20/20 by case id (never by run), stratified by topic (the case id after the didi). It is written to `eval/dspy/writer_dataset.json`.
  - `render(messages: list[dict], instructions: str) -> list[dict]`: a copy where the production instruction block in the system message (the `WRITER` text before `Facts:`) is replaced by `instructions`. It raises `ValueError` when the block isn't found exactly once.
  - CLI subcommands:
    - `dataset`;
    - `eval [--program PATH]`, which appends `{program, model, n, score, parts}` to `eval/dspy/results.json`;
    - `optimize --reflection MODEL --name NAME`, which writes `eval/dspy/writer_program-NAME.json`.
  - GEPA settings, as in the projection runs: `max_metric_calls=350`, `reflection_minibatch_size=5`.

- [ ] **Step 1: Write the failing tests:**
  - `test_render_swaps_only_the_instructions`: messages with system `'PERSONA\n' + WRITER_INSTR + '\n\nFacts:\n{"a": 1}'` and a user turn → `render(..., 'NEW')` gives system `'PERSONA\nNEW\n\nFacts:\n{"a": 1}'`, and the user turn is unchanged.
  - `test_render_refuses_unknown_prompt`: a system message without the block → `ValueError`.
  - `test_runs_without_writer_prompt_are_skipped`: two run files, one run with `writer_messages: None` → that run isn't in any split.
  - `test_split_keeps_a_case_in_one_split`: the same case in 3 runs with identical messages → one item; with different messages, all of them land in one split.
- [ ] **Step 2: Run them to see them fail.** `.venv/bin/python -m pytest tests/test_writer_metric.py -k "render or split or skipped" -v`. Expected: FAIL, no module `dspy_writer`.
- [ ] **Step 3: Implement the helpers and the CLI.** DSPy is imported only inside the `eval`/`optimize` functions, so the app venv can import the helpers. The DSPy program sends `render(messages, instructions)` to Gemma at temperature 0.2 and max_tokens 450. Its metric is `writer_metric.score`, with the reasons joined as GEPA feedback.
- [ ] **Step 4: Run the tests.** `.venv/bin/python -m pytest tests/test_writer_metric.py -v`. Expected: all PASS.
- [ ] **Step 5: Capture the data.** With the playground on `:8800`, run `.venv/bin/python scripts/eval_flows.py --flows pe_code --repeats 3 --capture-writer --tag writer-capture`, then `.venv/bin/python scripts/dspy_writer.py dataset`. Expected: `eval/dspy/writer_dataset.json` with 40 or more items and a test split of 8 or more cases. If there are fewer, add `--flows pe_code self_review` to the capture, since their writer prompts are the same.
- [ ] **Step 6: Run the baseline and GEPA.**
  - `.dspy-venv/bin/python scripts/dspy_writer.py eval` gives the production `WRITER` score.
  - Then `.dspy-venv/bin/python scripts/dspy_writer.py optimize --reflection claude-cli/claude-opus-5-5 --name opus`.
  - Then `.dspy-venv/bin/python scripts/dspy_writer.py eval --program eval/dspy/writer_program-opus.json`.
  - Expected: two new rows in `eval/dspy/results.json`.
- [ ] **Step 7: Write `eval/dspy/writer_report.md`**, in the shape of `projection_report.md`: dataset, metric, baseline against GEPA held-out with its parts, score by GEPA round, teacher cost, and the proposed instruction text. State the held-out n and that one case moves the score by about 1/n.
- [ ] **Step 8: Commit.** `git add scripts/dspy_writer.py tests/test_writer_metric.py eval/dspy/writer_* eval/dspy/results.json && git commit -m "GEPA on the writer: dataset, harness and first results"`

### Task 5: Writer instructions from a file, and the adoption gate

**Files:**
- Create: `server/agents/writer_instructions.txt`, holding the current `WRITER` text before `Facts:`, verbatim
- Modify: `server/agents/plan_execute.py:94-105` (`WRITER` built from the file)
- Modify: `scripts/dspy_writer.py` (`render` reads the production block from the file)
- Test: `tests/test_m19_inference.py`

**Interfaces:**
- Produces: `plan_execute.WRITER_INSTRUCTIONS: str` (the file's text, stripped) and `WRITER = WRITER_INSTRUCTIONS + '\n\nFacts:\n%s'`.

- [ ] **Step 1: Write the failing test.** `test_writer_template_has_one_slot`: `WRITER.count('%s') == 1`, `WRITER.endswith('Facts:\n%s')`, and `WRITER_INSTRUCTIONS` equals the file's stripped text.
- [ ] **Step 2: Run it to see it fail.** `.venv/bin/python -m pytest tests/test_m19_inference.py -k writer_template -v`. Expected: FAIL, no `WRITER_INSTRUCTIONS`.
- [ ] **Step 3: Move the text into the file** without changing it, and build `WRITER` from it.
- [ ] **Step 4: Run the full suite.** `.venv/bin/python -m pytest -q`. Expected: all pass, so the behaviour is unchanged. Commit: `git commit -am "Load the writer's instructions from a file"`.
- [ ] **Step 5: Apply the gate.**
  - Copy the GEPA instructions into `writer_instructions.txt`.
  - Run `.venv/bin/python scripts/eval_flows.py --flows pe_code --repeats 3 --tag writer-gepa`, then `--report`.
  - Adopt only if every writer gate in Global Constraints holds: the held-out score from Task 4, the paired verified-correct lower bound against the 29 Oct `pe_code` runs, and the writer p50 ms from `latency_table`.
  - Otherwise, restore the file with `git checkout server/agents/writer_instructions.txt`, and record the numbers and the reason in `writer_report.md`.
- [ ] **Step 6: Commit** the outcome: `git commit -am "Adopt the GEPA writer instructions"`, or `"Record why the GEPA writer was not adopted"`.

### Task 6: Code-worded answers for simple questions (pref, off by default)

**Files:**
- Modify: `server/runner.py:20-60` (`PREF_DEFAULTS['writer'] = 'llm'`; `clean_prefs` allows `'llm'` and `'code_when_simple'`)
- Modify: `server/agents/plan_execute.py` (just before the `write(...)` call at the end of `run`)
- Modify: `scripts/eval_flows.py` (`FLOWS` entries take an optional 4th element of extra prefs; add `'pe_fast': ('plan_execute', 'code', 'F1 + code wording for one-register answers', {'writer': 'code_when_simple'})`; `run_case` sends the extra prefs)
- Test: `tests/test_m19_inference.py`

**Interfaces:**
- Produces: `plan_execute.simple(found: dict) -> bool`. It is true when `found['registers']` has exactly one table, `found['could_not_read']` is empty, and `found` has no `scheme_topics` entries, `decision` or `business_plan`.
- Behaviour: when `ctx.prefs['writer'] == 'code_when_simple'` and `simple(found)`, set `ctx.worded_by_code = True` and return `plain_answer(ctx, found['registers'])` with no writer call. The runner's `in_her_language` still runs on the result.

- [ ] **Step 1: Write the failing tests:**
  - `test_simple_savings_question_skips_the_writer(client, fake_llm)`: D-001 with prefs `writer='code_when_simple'`, `verify='off'`; script only the planner JSON for savings. Expected: one LLM call in total, and the answer contains `12,000`.
  - `test_two_registers_use_the_writer`: a plan for savings and loans → two LLM calls.
  - `test_code_wording_skipped_when_refused`: consent answered with the loans table refused, in a savings+loans plan → the writer is called.
  - `test_writer_pref_is_validated`: `clean_prefs({'writer': 'fast'})['writer'] == 'llm'`.
- [ ] **Step 2: Run them to see them fail.** `.venv/bin/python -m pytest tests/test_m19_inference.py -k "writer or registers or refused" -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the pref, `simple(found)`, the early return and the `pe_fast` flow.
- [ ] **Step 4: Run the full suite.** `.venv/bin/python -m pytest -q`. Expected: all pass.
- [ ] **Step 5: Commit.** `git commit -am "Add an optional code-worded path for one-register answers"`

### Task 7: Measure, compare, report

**Files:**
- Modify: `eval/flows_report.md` (a new section, `## 9 Nov: writer GEPA and the fast path`)

- [ ] **Step 1: Run the comparison.** With the playground on `:8800`, run `.venv/bin/python scripts/eval_flows.py --flows pe_code pe_fast --repeats 3 --tag nov9`, then `.venv/bin/python scripts/eval_flows.py --report`. Expected: rows for `pe_code` and `pe_fast`, the paired differences against `pe_code`, and the `## Time per LLM call` table.
- [ ] **Step 2: Check the D-008 cases by hand.** In `eval/flows/nov9.json`, every `pe_fast` answer to a `D-008-*` case is in Tamil script with no "जी". This is Review Focus 1.
- [ ] **Step 3: Write the section.**
  - The table rows for `pe_code` (before and after the writer change) and `pe_fast`.
  - Time per call by purpose.
  - Whether each gate passed.
  - A recommendation on `pe_fast`, which stays off by default either way: the owner decides.
- [ ] **Step 4: Commit.** `git add eval/flows/nov9.json eval/flows_report.md eval/flows_misses.json && git commit -m "Report writer GEPA and fast-path results"`
