"""Agent types. Each module has NAME and run(ctx) -> answer text. See docs/design.html §5.

The default is Plan-and-Execute: one consent card per question and exact figures from code. ReAct is the
fallback for models without native tool calling. Direct is the no-records baseline for the compare view.
"""
from . import direct, hybrid, native_tools, plan_execute, plan_review, react, rewoo, self_review

AGENTS = {'plan_execute': plan_execute, 'native_tools': native_tools, 'react': react, 'rewoo': rewoo, 'direct': direct,
          'self_review': self_review, 'plan_review': plan_review, 'hybrid': hybrid}  # the last three: for the flow comparison

# What the app's agent picker offers: the top three flows by verified-correct, then p95 speed (eval/flows_report.md).
# The rest stay in AGENTS, so evals, tests and saved prefs can still run them.
OFFERED = ('plan_execute', 'hybrid', 'self_review')
