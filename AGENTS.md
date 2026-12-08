# Working on this repository

AgentKit is a catalog of specialist coworkers for OpenWorker plus the exact tools they need.
OpenWorker is the runtime; do not rebuild an engine, UI or model backend here.

- Skills in `agentkit/skills/`, specialists in `agentkit/spezialisten/<id>/`, see docs/BAUKASTEN.md.
- Anything that must be computed or checked goes into a Python tool module served over MCP, not
  into a prompt. Tool modules stay testable without a model.
- Every specialist has eval cases; change a prompt or skill only together with a passing
  `python -m agentkit pruefen <id> --wiederholungen 3` run (all cases `OK 3/3`; `WACKELIG` is a failure),
  and say which model it ran on. `python -m agentkit pruefen <id> --verlauf` must show no `REGRESSION`.
- An eval case that promises exact tools lists them under `werkzeuge` (checked in OpenWorker's
  trajectory). Judgements a substring cannot make go into `rubrik`; a case with a rubric gets
  `beispiel_gut/` and `beispiel_schlecht/`, which `tests/test_evals.py` and
  `python -m agentkit pruefen <id> --kalibrieren` must tell apart.
- Delete unused skills, specialists and code instead of keeping them around.
- Preserve `LICENSE.txt` and `UPSTREAM.json` on adapted skills.
- Run `python -m ruff check .` and `python -m unittest discover -v` before every push.
