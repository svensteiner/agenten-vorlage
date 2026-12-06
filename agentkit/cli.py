"""Small explicit CLI: create, inspect, validate, run, resume, and export prompts."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import bmd, coding, finanzanalyse, kanzlei, openworker, plugins, review
from .backends import CodexBackend, DeepSeekBackend, DemoBackend, codex_readiness
from .api_backend import ApiBackend
from .anthropic_backend import AnthropicBackend
from .ollama_backend import OllamaBackend
from .routing import EscalatingBackend
from .catalog import Catalog
from .contracts import ContractError, LIBRARY, read_json
from .engine import Engine
from .integrations import native_prompt
from .scaffold import create, enable_skill, list_skills, remove_skill
from .test_execution import TestExecutionPolicy
from .write_policy import WritePolicy
from .wake_queue import WakeQueue, parse_due

try:
    google_cli = importlib.import_module(".google_cli", __package__)
except ModuleNotFoundError as exc:
    # Google MCP is an optional local integration; do not mask dependency failures.
    if exc.name != f"{__package__}.google_cli":
        raise
    google_cli = None


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="agentkit", description="Skill-based company agents with dynamic workflows"
    )
    commands = root.add_subparsers(dest="command", required=True)
    if google_cli is not None:
        google_cli.register(commands)
    awake = commands.add_parser("awake", help="Durable local wake queue; demo engine only")
    awake.add_argument("--agent", type=Path, required=True)
    ops = awake.add_subparsers(dest="wake_command", required=True)
    enqueue = ops.add_parser("enqueue", help="Save a trusted operator task")
    enqueue.add_argument("key")
    enqueue.add_argument("--task", required=True)
    timer = ops.add_parser("schedule", help="Save a one-shot or fixed-second timer")
    timer.add_argument("key")
    timer.add_argument("--at", required=True)
    timer.add_argument("--every-seconds", type=int, default=0)
    timer.add_argument("--task", required=True)
    cancel = ops.add_parser("cancel", help="Cancel future timer events (not queued events)")
    cancel.add_argument("key")
    ops.add_parser("tick", help="Promote due timers and run at most one event offline")
    ops.add_parser("status", help="Inspect pending work and the local result outbox")
    commands.add_parser("profiles", help="List available specializations")
    commands.add_parser(
        "doctor", help="Check local runtime and Codex availability; no model calls"
    )
    init = commands.add_parser("init", help="Create a self-contained agent pack")
    init.add_argument("target", type=Path)
    init.add_argument("--profile")
    init.add_argument("--role", action="append", dest="roles")
    init.add_argument("--skill", action="append", default=[], metavar="ROLE:SKILL")
    init.add_argument("--name", default="developer")
    init.add_argument("--company", default="AI_Studioxyz")
    for name in ("inspect", "validate"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--agent", type=Path, required=True)
    skills = commands.add_parser("skills", help="List built-in skills and optional pack assignments")
    skills.add_argument("--agent", type=Path)
    skill = commands.add_parser("add-skill", help="Enable a built-in skill or a reviewed local bundle")
    skill.add_argument("--agent", type=Path, required=True)
    choice = skill.add_mutually_exclusive_group(required=True)
    choice.add_argument("--source", type=Path)
    choice.add_argument("--skill", metavar="NAME")
    skill.add_argument("--role")
    remove = commands.add_parser("remove-skill", help="Unassign a skill without deleting its bundle")
    remove.add_argument("--agent", type=Path, required=True)
    remove.add_argument("--skill", required=True, metavar="NAME")
    remove.add_argument("--role")
    prompt = commands.add_parser(
        "native-prompt", help="Print a task prompt for DeepSeek Harness/native hosts"
    )
    prompt.add_argument("--agent", type=Path, required=True)
    prompt.add_argument("--task", required=True)
    commands.add_parser("plugins", help="List plug-and-play activities (built-in, home, AGENTKIT_PLUGIN_PATH)")
    plugin_cmd = commands.add_parser("plugin", help="Create, validate, install or evaluate a plugin")
    plugin_ops = plugin_cmd.add_subparsers(dest="plugin_command", required=True)
    new = plugin_ops.add_parser("new", help="Create a plugin skeleton that validates immediately")
    new.add_argument("name")
    new.add_argument("--dir", type=Path, default=Path.cwd())
    check = plugin_ops.add_parser("validate", help="Check a plugin folder without running it")
    check.add_argument("path", type=Path)
    setup = plugin_ops.add_parser("install", help="Copy a validated local plugin folder into AgentKit home")
    setup.add_argument("path", type=Path)
    setup.add_argument("--replace", action="store_true")
    evaluate = plugin_ops.add_parser("eval", help="Run the plugin's eval cases against a model backend")
    evaluate.add_argument("plugin")
    _add_backend_args(evaluate)
    bmd_cmd = commands.add_parser("bmd", help="Check a BMD NTCS booking import file before importing it")
    bmd_ops = bmd_cmd.add_subparsers(dest="bmd_command", required=True)
    bmd_check = bmd_ops.add_parser("check", help="Report every problem in a semicolon booking CSV")
    bmd_check.add_argument("path", type=Path)
    bmd_check.add_argument("--rates", default="0,10,13,20", help="Allowed tax rates, comma separated")
    office = commands.add_parser("kanzlei", help="Kanzlei-Edition: Belege eines Mandantenordners in eine geprüfte BMD-Importdatei")
    office.add_argument("ordner", type=Path, help="Mandantenordner mit Unterordner Belege")
    office.add_argument("--mandant", help="Name des Mandanten (Standard: Ordnername)")
    office.add_argument("--periode", help="JJJJ-MM (Standard: Vormonat)")
    office.add_argument("--backend", choices=sorted(MODEL_BACKENDS), default="anthropic")
    office.add_argument("--model", help=f"Standard bei anthropic: {kanzlei.DEFAULT_MODEL}")
    office.add_argument("--json", action="store_true", help="Ergebnis als JSON statt als Text")
    code = commands.add_parser("code", help="Coding-Agent: einen Auftrag in einem Git-Repository umsetzen, nur in freigegebenen Dateien")
    code.add_argument("repo", type=Path, help="Wurzelordner des Git-Repositorys, Arbeitsstand sauber")
    code.add_argument("--auftrag", required=True, help="Was geändert werden soll")
    code.add_argument("--dateien", required=True, help="Dateien, die der Agent ändern oder anlegen darf, mit Komma getrennt")
    code.add_argument("--tests", default="tests", help="Testpfad für pytest (Standard: tests)")
    code.add_argument("--backend", choices=sorted(MODEL_BACKENDS), default="anthropic")
    code.add_argument("--model", help=f"Standard bei anthropic: {coding.DEFAULT_MODEL}")
    code.add_argument("--review", action="store_true", help="Danach die Änderung vom Prüfer-Agenten durchsehen lassen")
    code.add_argument("--json", action="store_true", help="Ergebnis als JSON statt als Text")
    check_code = commands.add_parser("review", help="Code-Review: Änderungen prüfen, Befunde mit Datei und Zeile")
    check_code.add_argument("repo", type=Path, help="Wurzelordner des Git-Repositorys")
    check_code.add_argument("--ziel", default="", help="Was die Änderung erreichen soll")
    check_code.add_argument("--basis", default="HEAD", help="Vergleichsstand, z. B. main (Standard: HEAD = ungesicherte Änderungen)")
    check_code.add_argument("--backend", choices=sorted(MODEL_BACKENDS), default="anthropic")
    check_code.add_argument("--model", help=f"Standard bei anthropic: {review.DEFAULT_MODEL}")
    check_code.add_argument("--json", action="store_true", help="Ergebnis als JSON statt als Text")
    ratios = commands.add_parser("kennzahlen", help="Kennzahlen und URG-Prüfung aus zahlen.csv, ohne KI")
    ratios.add_argument("ordner", type=Path, help="Ordner mit zahlen.csv")
    ratios.add_argument("--unternehmen", help="Name (Standard: Ordnername)")
    ratios.add_argument("--jahr", help="Geschäftsjahr JJJJ (Standard: Vorjahr)")
    finance = commands.add_parser("finanzanalyse", help="Memo an die Geschäftsführung aus Bilanz und GuV, jede Zahl geprüft")
    finance.add_argument("ordner", type=Path, help="Ordner mit zahlen.csv und optional hinweise.md")
    finance.add_argument("--unternehmen", help="Name (Standard: Ordnername)")
    finance.add_argument("--jahr", help="Geschäftsjahr JJJJ (Standard: Vorjahr)")
    finance.add_argument("--backend", choices=sorted(MODEL_BACKENDS), default="anthropic")
    finance.add_argument("--model", help=f"Standard bei anthropic: {finanzanalyse.DEFAULT_MODEL}")
    finance.add_argument("--json", action="store_true", help="Ergebnis als JSON statt als Text")
    worker = commands.add_parser("openworker", help="Finanzanalyse als Coworker fuer OpenWorker einrichten")
    worker.add_argument("--ziel", type=Path, default=Path("openworker-persona"),
                        help="Ordner fuer das Persona-Paket (Standard: openworker-persona im aktuellen Ordner)")
    worker.add_argument("--mcp-eintragen", action="store_true",
                        help="MCP-Server in OpenWorkers mcp.json eintragen (sonst nur anzeigen)")
    worker.add_argument("--wurzel", type=Path, help="Nur Mandantenordner unterhalb dieses Ordners erlauben")
    use = commands.add_parser("use", help="Run a plugin in one command; builds its agent pack on demand")
    use.add_argument("plugin", help="Plugin name or folder")
    use.add_argument("--job", help="Job template from plugin.yaml")
    use.add_argument("--param", action="append", default=[], metavar="KEY=VALUE")
    use.add_argument("--task", help="Free-form task instead of a job template")
    use.add_argument("--trust-plugin-writes", action="store_true",
                     help="Grant the plugin's declared permissions.writes=allow file list; otherwise writes need approval")
    _add_run_args(use)
    for name in ("run", "resume"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--agent", type=Path, required=True)
        _add_run_args(cmd)
        if name == "run":
            cmd.add_argument("--task", required=True)
        else:
            cmd.add_argument("--run-dir", type=Path, required=True)
            cmd.add_argument("--feedback", default="")
            cmd.add_argument("--approval-id", default="")
            cmd.add_argument("--approval-decision", choices=("approve", "reject"), default="")
            cmd.add_argument("--acknowledge-interruption", action="store_true")
    return root


BACKENDS = ("demo", "codex", "deepseek", "api", "anthropic", "ollama")
MODEL_BACKENDS = frozenset(BACKENDS) - {"demo"}


def _backend_type(name: str):
    # Looked up per call so tests can patch the backend classes on this module.
    return {"codex": CodexBackend, "deepseek": DeepSeekBackend, "api": ApiBackend,
            "anthropic": AnthropicBackend, "ollama": OllamaBackend}[name]


def _add_backend_args(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument("--backend", choices=BACKENDS, default="demo")
    cmd.add_argument(
        "--model",
        help="Optional model override; Codex defaults to gpt-5.6-luna with low reasoning; DeepSeek uses its provider default",
    )
    cmd.add_argument("--repair-model", help="Explicit model for assignments after repeated needs_revision reports")
    cmd.add_argument("--review-model", help="Explicit model for registered independent reviewer roles")
    cmd.add_argument("--repair-after", type=int, choices=range(1, 11), default=2,
                     help="Revision reports before model escalation (default: 2)")


def _add_run_args(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument(
        "--workspace", type=Path, help="Defaults to the pack's workspace directory"
    )
    cmd.add_argument("--require-approvals", action="store_true", help="Pause before supported write/test actions; default for model backends")
    cmd.add_argument("--allow-write", action="append", metavar="RELATIVE_FILE",
                     help="Exact file the host permits writing; repeat for each file, no globs. Reuse the same list on resume")
    cmd.add_argument("--autonomous-writes", action="store_true",
                     help="Execute permitted writes without individual approval; requires --allow-write. Project execution remains disabled")
    cmd.add_argument("--test-policy", type=Path,
                     help="Operator-owned manifest pinning the complete isolated test suite, image and dependencies; reuse on resume")
    _add_backend_args(cmd)


def _backend(args: argparse.Namespace, catalog: Catalog):
    has_worker = any(
        role["sandbox"] == "workspace-write" and not role["can_review"]
        for role in catalog.roles.values()
    )
    has_reviewer = any(role["can_review"] for role in catalog.roles.values())
    if args.backend == "demo" and not (has_worker and has_reviewer):
        raise ContractError(
            "The demo fixture requires one workspace-writing worker and one read-only reviewer."
        )
    if args.backend == "demo":
        if args.repair_model or args.review_model:
            raise ContractError("Model routing requires a model backend, not the demo fixture.")
        return DemoBackend()
    backend_type = _backend_type(args.backend)
    backend = backend_type(args.model)
    if args.repair_model or args.review_model:
        backend = EscalatingBackend(backend,
            recovery=backend_type(args.repair_model) if args.repair_model else None,
            reviewer=backend_type(args.review_model) if args.review_model else None,
            repair_after=args.repair_after)
    return backend


def _engine(args: argparse.Namespace, agent: Path, workspace: Path | None = None,
            allow_write: list[str] | None = None, autonomous: bool | None = None,
            require_approvals: bool | None = None) -> Engine:
    allow_write = getattr(args, "allow_write", None) if allow_write is None else allow_write
    autonomous = getattr(args, "autonomous_writes", False) if autonomous is None else autonomous
    explicit_approvals = (getattr(args, "require_approvals", False)
                          if require_approvals is None else require_approvals)
    if autonomous and not allow_write:
        raise ContractError("--autonomous-writes requires an explicit --allow-write file list.")
    if autonomous and explicit_approvals:
        raise ContractError("--autonomous-writes cannot be combined with --require-approvals.")
    write_policy = WritePolicy(allow_write) if allow_write is not None else None
    test_policy_path = getattr(args, "test_policy", None)
    test_execution_policy = (
        TestExecutionPolicy.from_file(test_policy_path) if test_policy_path is not None else None
    )
    catalog = Catalog(agent)
    backend = _backend(args, catalog)
    require = not autonomous and (args.backend in MODEL_BACKENDS or explicit_approvals)
    return Engine(agent, workspace or getattr(args, "workspace", None) or agent / "workspace",
                  backend, require_approvals=require, write_policy=write_policy,
                  test_execution_policy=test_execution_policy)


def _params(items: list[str]) -> dict[str, str]:
    params = {}
    for item in items:
        key, separator, value = item.partition("=")
        if not separator or not key:
            raise ContractError("--param must use KEY=VALUE.")
        if key in params:
            raise ContractError(f"Duplicate --param: {key}")
        params[key] = value
    return params


def _use(args: argparse.Namespace) -> dict:
    if (args.job is None) == (args.task is None):
        raise ContractError("Use exactly one of --job (template from plugin.yaml) or --task.")
    plugin = plugins.resolve(args.plugin)
    if args.task is not None:
        if args.param:
            raise ContractError("--param only applies to --job.")
        task = args.task
    else:
        task = plugin.task(args.job, _params(args.param))
    if args.model is None:
        args.model = plugin.model()
    allow_write, autonomous = plugin_write_grant(plugin, args)
    agent = plugins.materialize(plugin)
    engine = _engine(args, agent, allow_write=allow_write, autonomous=autonomous)
    return engine.run(task)


def plugin_write_grant(plugin: plugins.Plugin, args: argparse.Namespace) -> tuple[list[str] | None, bool | None]:
    """A plugin may ask for autonomous writes; only the operator's --trust-plugin-writes grants it."""
    permissions = plugin.permissions
    if (permissions["writes"] == "allow" and args.trust_plugin_writes
            and not args.allow_write and not args.require_approvals):
        return list(permissions["allow_write"]), True
    return None, None


def _plugin_command(args: argparse.Namespace) -> dict:
    if args.plugin_command == "new":
        return {"created": str(plugins.new_skeleton(args.name, args.dir))}
    if args.plugin_command == "validate":
        plugin = plugins.load(args.path)
        return {"valid": True, "plugin": plugin.name, **plugin.summary()}
    if args.plugin_command == "install":
        return {"installed": str(plugins.install(args.path, replace=args.replace))}
    plugin = plugins.resolve(args.plugin)
    if args.model is None:
        args.model = plugin.model()
    agent = plugins.materialize(plugin)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    base = plugins.home() / "evals" / plugin.name / stamp

    def run_case(task: str, workspace: Path, case: dict) -> dict:
        # Throwaway eval workspace: only the result file and declared side outputs may be written.
        engine = _engine(args, agent, workspace, allow_write=plugins.eval_writes(case),
                         autonomous=True, require_approvals=False)
        return engine.run(task)

    return {**plugins.evaluate(plugin, run_case, base), "workspace": str(base)}


def _awake(args: argparse.Namespace) -> dict:
    queue = WakeQueue(args.agent)
    if args.wake_command == "enqueue":
        return queue.enqueue(args.key, args.task)
    if args.wake_command == "schedule":
        return queue.schedule(args.key, parse_due(args.at), args.task, args.every_seconds)
    if args.wake_command == "cancel":
        return queue.cancel(args.key)
    if args.wake_command == "status":
        return queue.status()

    def dispatch(task: str, run_id: str) -> str:
        # No model client, plugin, workspace override or autonomous grant can be supplied.
        engine = Engine(queue.pack, queue.pack / "workspace", DemoBackend())
        return engine.run(task, new_run_id=run_id)["status"]

    return queue.tick(dispatch)


def main(argv: list[str] | None = None) -> int:
    # Windows can inherit a legacy console code page even when the CLI is
    # launched with redirected pipes.  JSON results may contain Unicode from
    # workflow instructions (for example, the ``→`` arrow), so make the
    # process streams explicitly UTF-8 before argparse or any output runs.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser().parse_args(argv)
    try:
        if args.command == "google":
            result = google_cli.command(args)
        elif args.command == "awake":
            result = _awake(args)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            attention = result.get("attention") or result.get("state") in {
                "blocked", "awaiting_approval", "needs_attention",
            }
            return 2 if attention else 0
        elif args.command == "profiles":
            result = read_json(LIBRARY / "profiles.json")
        elif args.command == "doctor":
            result = {
                "python": sys.version.split()[0],
                "codex": codex_readiness(),
                "deepseek": {
                    "api_key_configured": bool(os.environ.get("DEEPSEEK_API_KEY")),
                    "model": os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"),
                    "native_harness": "see docs/DEEPSEEK.md",
                },
            }
        elif args.command == "init":
            if args.roles and args.profile is not None:
                raise ContractError("--profile cannot be combined with --role.")
            assignments = []
            for item in args.skill:
                role, separator, skill_name = item.partition(":")
                if not separator or not role or not skill_name:
                    raise ContractError("--skill must use ROLE:SKILL.")
                assignments.append((role, skill_name))
            result = {
                "created": str(
                    create(
                        args.target,
                        args.profile if args.profile is not None else "developer",
                        args.name,
                        args.company,
                        roles=args.roles,
                        extra_skills=assignments,
                    )
                )
            }
        elif args.command in {"validate", "inspect"}:
            catalog = Catalog(args.agent)
            result = {"valid": True, "agent": catalog.config["id"]}
            if args.command == "inspect":
                result.update(catalog.summary())
        elif args.command == "skills":
            result = list_skills(args.agent)
        elif args.command == "add-skill":
            name, role = enable_skill(args.agent, args.role, name=args.skill, source=args.source)
            result = {"installed": name, "role": role}
        elif args.command == "remove-skill":
            role, disabled = remove_skill(args.agent, args.skill, args.role)
            result = {"removed": args.skill, "role": role, "disabled": disabled}
        elif args.command == "native-prompt":
            print(native_prompt(args.agent, args.task))
            return 0
        elif args.command == "plugins":
            problems: list[dict] = []
            result = {name: p.summary() for name, p in sorted(plugins.discover(problems).items())}
            if problems:
                result["_invalid"] = problems
        elif args.command == "plugin":
            result = _plugin_command(args)
            if args.plugin_command == "eval":
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 0 if result["passed"] else 2
        elif args.command == "bmd":
            rates = tuple(int(r) for r in args.rates.split(",") if r.strip())
            result = bmd.check_import(args.path.read_text("utf-8-sig"), rates=rates)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2 if result["problems"] else 0
        elif args.command == "kanzlei":
            model = args.model or (kanzlei.DEFAULT_MODEL if args.backend == "anthropic" else None)
            report = kanzlei.run(args.ordner, args.mandant or args.ordner.resolve().name,
                                 args.periode or kanzlei.last_month(), _backend_type(args.backend)(model))
            print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else kanzlei.summary(report))
            return 0 if report["status"] == "completed" and report["importdatei"]["bestanden"] else 2
        elif args.command == "code":
            model = args.model or (coding.DEFAULT_MODEL if args.backend == "anthropic" else None)
            backend = _backend_type(args.backend)(model)
            report = coding.run(args.repo, args.auftrag, coding.parse_files(args.dateien), args.tests, backend)
            text = coding.summary(report)
            if args.review and report["geaendert"] and not report["ausserhalb"]:
                checked = review.run(args.repo, args.auftrag, backend)
                report = {**report, "review": checked, "bereit": report["bereit"] and checked["sauber"]}
                text += "\n\n--- Review ---\n" + review.summary(checked)
            print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else text)
            return 0 if report["bereit"] else 2
        elif args.command == "review":
            model = args.model or (review.DEFAULT_MODEL if args.backend == "anthropic" else None)
            report = review.run(args.repo, args.ziel, _backend_type(args.backend)(model), args.basis)
            print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else review.summary(report))
            return 0 if report["sauber"] else 2
        elif args.command in {"kennzahlen", "finanzanalyse"}:
            name = args.unternehmen or args.ordner.resolve().name
            jahr = args.jahr or finanzanalyse.last_year()
            if args.command == "kennzahlen":
                print(finanzanalyse.compute(args.ordner.resolve(), name, jahr)[1])
                return 0
            model = args.model or (finanzanalyse.DEFAULT_MODEL if args.backend == "anthropic" else None)
            report = finanzanalyse.run(args.ordner, name, jahr, _backend_type(args.backend)(model))
            print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else finanzanalyse.summary(report))
            return 0 if report["status"] == "completed" and report["memo"]["bestanden"] else 2
        elif args.command == "openworker":
            bundle = openworker.export(args.ziel)
            config = openworker.register(root=args.wurzel) if args.mcp_eintragen else None
            print(openworker.summary(bundle, config))
            return 0
        elif args.command == "use":
            result = _use(args)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["status"] == "completed" else 2
        else:
            engine = _engine(args, args.agent)
            if args.command == "run":
                result = engine.run(args.task)
            else:
                result = engine.run(
                    "",
                    run_dir=args.run_dir,
                    feedback=args.feedback,
                    acknowledge_interruption=args.acknowledge_interruption,
                    approval_id=args.approval_id,
                    approval_decision=args.approval_decision,
                )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["status"] == "completed" else 2
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ValueError, OSError, RuntimeError) as exc:
        print(
            json.dumps({"status": "error", "summary": str(exc)}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 1
