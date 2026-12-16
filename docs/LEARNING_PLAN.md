# Learning plan (hybrid mode)

The full project already works. In each session, you rebuild or extend one part with Claude Code, so you can explain it in an interview.

| # | Session goal | Try this prompt in Claude Code | Interview question you'll be able to answer |
|---|---|---|---|
| 1 | Understand the pipeline | "Walk me through dqc/run.py step by step; quiz me after" | "Walk me through your data pipeline" |
| 2 | Normalization | "Add normalization for unit of measure (PC = ST = EA) with a test" | "How do you handle format differences between systems?" |
| 3 | SQL with DuckDB | "Add a rule: PO item plant must exist in a plant table; write it as SQL" | "Write an anti-join" |
| 4 | ML: anomalies | "Why does IsolationForest flag 15 rows when only 10 are planted? Help me tune contamination and measure precision/recall" | "How did you evaluate your model?" |
| 5 | ML: duplicates | "Compare token_sort_ratio vs. token_set_ratio on the supplier names" | "How would you de-duplicate Business Partners before CVI?" |
| 6 | LLM | "Add --ai with my API key; compare Claude vs. template explanations for 5 issues" | "How do you get reliable structured output from an LLM?" |
| 7 | Real-world shape | "Add a new object: Customer (KNA1/KNB1), with rules" | "How does this scale to 69 objects?" |
| 8 | Portfolio | "Help me push to GitHub and write a LinkedIn post" (see GITHUB_SETUP.md) | — |

Tip: start each session with plan mode (Shift+Tab) so Claude explains the plan before writing code.
