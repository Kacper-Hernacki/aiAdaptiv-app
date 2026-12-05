"""`aiadaptiv eval`: the one-command accuracy and leak test (PLAN.md step 7).

- `corpus`: the fictional company documents (with canaries) and eval users.
- `questions`: the 20 scored questions, the leak attacks, positive controls.
- `scoring` / `leaks`: pure scoring and leak detection.
- `runner`: isolated database, seeding, asking through `chat.answer`.
- `report`: report.json / report.md and the exit code.
"""
