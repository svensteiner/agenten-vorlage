# Working on this repository

AgentKit is a catalog of specialist coworkers for OpenWorker plus the exact tools they need.
OpenWorker is the runtime; do not rebuild an engine, UI or model backend here.

- Skills in `agentkit/skills/`, specialists in `agentkit/spezialisten/<id>/`, see docs/BAUKASTEN.md.
- Anything that must be computed or checked goes into a Python tool module served over MCP, not
  into a prompt. Tool modules stay testable without a model.
- Every specialist has eval cases; change a prompt or skill only together with a passing
  `agentkit pruefen <id>` run, and say which model it ran on.
- Delete unused skills, specialists and code instead of keeping them around.
- Preserve `LICENSE.txt` and `UPSTREAM.json` on adapted skills.
- Run `python -m ruff check .` and `python -m unittest discover -v` before every push.
