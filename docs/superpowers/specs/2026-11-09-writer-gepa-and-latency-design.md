# Better and faster inference: GEPA on the writer, and fewer slow calls (design)

Date: 9 Nov 2026. Builds on `eval/dspy/planner_optimized.md` (25 Oct), `eval/dspy/projection_report.md` (27 Oct)
and `eval/flows_report.md` (29 Oct).

## Why

Plan-and-Execute on Gemma 4 26B (Bhashini) is the default flow: 97.5% verified-correct, p50 1.6 s, p95 2.8 s,
1.85 LLM calls per question. Accuracy on the flow eval is near its ceiling, but the eval checks only figures,
privacy and completion, and the older Ragas run scored answer accuracy 0.68 and faithfulness 0.81
(`eval/results/direct_vs_pivot_2026-10-29.md`). Speed is set by the number of LLM calls: runs with one call take
1.0 s, runs with two take 1.7 s.

## What the history says

- **The planner is done.** GEPA run 1 is already in `PLANNER` (`server/agents/plan_execute.py`). On Gemma the
  baseline was already 0.988 held-out, so another planner round would gain nothing.
- **The projection extractor is done.** GEPA reached 1.000 held-out, and its instructions ship in
  `server/agents/projection_instructions.txt`.
- **The writer has never been optimised.** It is the second call in every answer built from her registers
  (`WRITER` in `plan_execute.py`, called through `writer.write`). It retries at temperature 0.5 when its first
  answer is unusable, which is a third call.
- **What worked before:** code metrics with a written reason for every lost point, no LLM judge, no few-shot demos
  (source ids differ per workspace), Opus 5.5 or Nemotron Ultra as the reflection model (similar results), DSPy only
  in `.dspy-venv`. Most of GEPA's gain came in the first accepted rewrite (about 50 rollouts).
- **No per-call timings are recorded.** Eval runs store the call count and total seconds, but not which call took how
  long. Every speed decision below needs that first.

## Goals

1. Record each LLM call's purpose and time in eval runs, so latency can be split into planner, writer and critic.
2. Optimise the writer's instructions with GEPA on Gemma, against a code metric covering the expected content, no
   foreign figures, her language, no setup leaks, and brevity (shorter spoken answers are also faster).
3. Offer a faster path: when the answer is one register's figures and nothing was refused, word it in code (the
   existing `plain_answer`) and skip the writer call, behind a pref that is off by default.
4. Re-run the flow eval and adopt each change only if it passes the gates below.

## Non-goals

- Another planner GEPA round, or GEPA for ReAct or ReWOO (they are off the default path).
- Changing models or providers, or Bhashini's retry back-off (the slow tail): separate work once the timings exist.
- Making the Laya planner the default (it is a local-only sidecar).

## Gates for adopting a change

- **Writer GEPA:** the held-out writer score is at least 0.02 above the production `WRITER`. On the flow eval,
  `pe_code`'s paired verified-correct difference has a 95% lower bound of at least −0.02 against the 29 Oct
  baseline, and the writer call's p50 ms is no higher.
- **Code-worded simple answers (`pe_fast`):** the same verified-correct gate, and p50 seconds at least 0.4 s lower
  than `pe_code`. Even if it passes, turning it on by default is the owner's decision; the pref stays off.

## Approaches considered

- **GEPA on the writer (chosen):** it is the only LLM step left unoptimised, and the same harness worked twice.
- **GEPA on the critic's rewrite:** it runs only when figures are missing, so it is too rare to matter.
- **Lower `max_tokens`:** it only caps runaway answers. The brevity term in the metric shortens normal answers.
- **Code wording for simple answers (chosen, behind a pref):** this is the largest speed lever, because it removes a
  whole call.
- **Laya instead of the LLM planner:** it would remove a call, but it is not deployable on Vercel, so it is out of scope.
