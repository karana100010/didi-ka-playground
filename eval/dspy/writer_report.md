# DSPy GEPA on the Plan-and-Execute writer (9 Nov 2026)

`scripts/dspy_writer.py` runs GEPA on the writer's instructions (`server/agents/writer_instructions.txt`, used by
`WRITER` in `server/agents/plan_execute.py`). DSPy runs only in `.dspy-venv`. **Result: adopted, on the second run.** GEPA first found nothing (run 1, `writer_program-opus.json`). After a reviewer showed the metric ignored the land checks
(`text_any`), run 2 (`writer_program-opus2.json`) found instructions that score 1.000 held out against 0.846, and passed
the live gates. **Run 2's instructions are adopted** in `server/agents/writer_instructions.txt`.

## Setup

- **Prompts captured from production.** `scripts/eval_flows.py --flows pe_code --repeats 3 --capture-writer
  --tag writer-capture` ran the 80 flow-eval cases 3 times on Gemma 4 26B (Bhashini). It saved each writer call's
  exact messages: the system prompt with her facts, the conversation, and her question.
  - 180 of 240 runs called the writer. The rest were worded by code: decisions, plans, projections and follow-ups.
  - Deduplicated per case, that gives 61 prompts from 60 cases.
- **Split by case, stratified by question type** (`eval/dspy/writer_dataset.json`): 36 train, 12 validation,
  13 held out.
- **Metric** (`scripts/writer_metric.py`, code only, with a reason for every lost point):
  - **0** when the answer is empty, repeats itself, asks her permission, leaks the setup, speaks as her, or states a
    figure of 100 or more that is in neither the prompt nor her question.
  - **Otherwise** 0.5 content (expected figures, and a mention of each register she couldn't open), 0.2 her script,
    and 0.3 brevity (at most 5 sentences and 350 characters, falling to 0 at 700).
- **GEPA:** Gemma at temperature 0 as the task model, Opus 5.5 through the Claude CLI as the reflection model,
  350 metric calls, minibatch 5.

## Results

| Writer instructions | Validation (n = 12) | Held-out (n = 13) |
|---|---|---|
| Production | 0.958 | **0.846** |
| GEPA run 1 (`writer_program-opus.json`) | 0.958 (the production text, unchanged) | — |
| **GEPA run 2** (`writer_program-opus2.json`, after the metric fix) | 0.958 | **1.000** |

- GEPA proposed 4 candidates. None beat production on validation; they only tied, so it kept production.
- In 50 of its rounds it proposed nothing, because every training minibatch already scored 1.0: there was nothing
  to learn from.
- **The held-out misses are 2 of 13.** Both are zeros for asking permission, and both mirror production behaviour:
  - **D-001-refused:** after she refused, the writer asks "shall I look at your registers?" again.
  - **D-006-bank-member:** the answer explains that the group's office bearer must give permission ("अनुमति
    चाहिए"). Production's `writer.usable` rejects that phrase too, which costs a retry call.

  Training has only a few refusal cases, so GEPA never saw this failure often enough to act on it.

## Time per call (the same capture, uncached)

| Call | Calls per run | p50 ms | p95 ms |
|---|---|---|---|
| Planner | 1.01 | 953 | 1,709 |
| Writer | 0.75 | 545 | 970 |
| Projection extractor | 0.10 | 552 | 1,464 |

The planner, not the writer, is the slow call. It is a long prompt with JSON out, including a `steps` list that the
app shows only in the operator view.

## What would move this next

1. **A harder writer set.** Real transcripts, or many more refusal, partial-consent and member-without-group-access
   cases, so failures exist to learn from. The template set is solved.
2. **The planner's speed.** Shortening its output, for example dropping or capping `steps`, is the larger latency
   lever. GEPA's planner work was about accuracy only; a length term could be added to the existing planner metric
   (`scripts/dspy_planner.py`).
3. **A narrow fix without GEPA.** One instruction line on what to say after a refusal, without offering to look
   again. Small enough to hand-write and check with `dspy_writer.py eval`.

## Run 2 and the live gates (adopted)

- **The metric fix:** land cases expect a text answer (`text_any`, such as "0.6"), which the first metric never
  checked. Run 2 scores it, and GEPA's reflection then proposed fuller instructions:
  - a rule for each register (latest cumulative savings with its month, current outstanding loans, last-12-months
    wages and income, with lakh grouping);
  - what to say after a refusal without offering to look again.

  They are about 3,100 characters, against 830.
- **The live gates** compare `eval/flows/writer-gepa.json` with today's production run (`nov9.json`), 240 runs each:

| Gate | Required | Result |
|---|---|---|
| Held-out writer score | ≥ production + 0.02 | 1.000 vs 0.846 |
| `pe_code` verified-correct, paired | 95% lower bound ≥ −0.02 | 0.988 vs 0.975, +0.013 (−0.004 to +0.029) |
| Writer call p50 | not higher | 558 ms vs 565 ms (p95 809 vs 1,109) |

- Answers stay as short: 169 characters on average, against 167. There were no wrong figures and nothing was read
  beyond need.
- The 3 remaining misses are all D-008 answers that code words (the Lakhpati verdict in English, projection
  "no answer"), not the writer.
- **Limits:**
  - The held-out set is 13 cases, so one case is about 8 points.
  - `mentions()`, reused from the flow eval, credits any "could not check" phrase for every refused register.
  - GEPA scores the raw writer output at temperature 0; production cleans the text and uses temperature 0.2.

To roll back, restore the earlier text of `writer_instructions.txt`, which is quoted in `writer_program-opus.json`.
