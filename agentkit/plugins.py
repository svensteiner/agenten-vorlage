"""Plug-and-play activities: one folder of Markdown plus ``plugin.yaml`` per job.

A plugin never contains code. It declares roles (own Markdown or a reference to a
built-in role), skills (own ``SKILL.md`` bundles or built-in ones), job templates
and eval cases. ``materialize`` turns it into an ordinary agent pack, so every
existing guarantee of the engine (review gate, sandboxes, approvals) applies
unchanged. See docs/PLUGINS.md and docs/STRATEGIE-PLUG-AND-PLAY.md.

Plugins are untrusted text. Every file is read exactly once into memory; the
same bytes are checked, fingerprinted and written, so nothing can be swapped
between check and use.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import string
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

import yaml

from . import bmd, memo_check
from .catalog import skill_metadata_text
from .contracts import LIBRARY, ContractError, inside, read_json, slug, validate
from .scaffold import read_bundle, write_pack
from .write_policy import WritePolicy

BUILTIN_PLUGINS = LIBRARY / "plugins"
DEFAULT_COMPANY = "Unternehmen"  # neutral: a plugin is not tied to one firm unless it says so
MANIFEST = "plugin.yaml"
FINGERPRINT_FILE = ".plugin.json"
TEXT_SUFFIXES = frozenset({".md", ".yaml", ".yml", ".json", ".txt", ".csv"})
MAX_FILES = 200
MAX_FILE_BYTES = 256_000
# Characters that render as nothing (or as blank) and can smuggle instructions,
# beyond the format/private/unassigned categories rejected wholesale below.
_HIDDEN = frozenset({0x034F, 0x115F, 0x1160, 0x180E, 0x3164, 0xFFA0}) | set(range(0xFE00, 0xFE10)) \
    | set(range(0xE0100, 0xE01F0))
DEFAULT_LIMITS = {"max_steps": 12, "max_failures": 3, "max_seconds": 1800,
                  "call_timeout": 300, "max_context_chars": 100000}
LOAD_ERRORS = (ContractError, OSError, UnicodeError, yaml.YAMLError)


def home() -> Path:
    return Path(os.environ.get("AGENTKIT_HOME") or Path.home() / ".agentkit")


def search_paths() -> list[tuple[str, Path]]:
    """Plugin roots in precedence order: user path, AgentKit home, built-in."""
    paths = [("user", Path(p)) for p in os.environ.get("AGENTKIT_PLUGIN_PATH", "").split(os.pathsep) if p]
    return paths + [("home", home() / "plugins"), ("builtin", BUILTIN_PLUGINS)]


class _StrictLoader(yaml.SafeLoader):
    """SafeLoader without aliases (no billion-laughs) and without duplicate keys."""

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise ContractError("YAML aliases are not allowed in plugin.yaml.")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
        duplicate = next((k for k in keys if keys.count(k) > 1), None)
        if duplicate is not None:
            raise ContractError(f"Duplicate key in plugin.yaml: {duplicate}")
        return super().construct_mapping(node, deep=deep)


@dataclass(frozen=True)
class Plugin:
    root: Path
    data: dict
    files: dict[str, bytes]
    fingerprint: str
    source: str = "path"
    roles: dict[str, dict] = field(default_factory=dict)
    role_texts: dict[str, bytes] = field(default_factory=dict)
    skill_files: dict[str, dict[str, bytes]] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.data["name"]

    @property
    def description(self) -> str:
        return self.data["description"]

    @property
    def jobs(self) -> dict:
        return self.data["jobs"]

    @property
    def evals(self) -> list:
        return self.data["evals"]

    @property
    def permissions(self) -> dict:
        return {"writes": "ask", "allow_write": [], **self.data.get("permissions", {})}

    def model(self) -> str | None:
        model_class = self.data.get("model_class")
        if model_class is None:
            return None
        return os.environ.get(f"AGENTKIT_MODEL_{model_class.upper()}") or None

    def task(self, job: str, params: dict[str, object]) -> str:
        return _render(self.jobs, job, params)

    def summary(self) -> dict:
        return {"source": self.source, "version": self.data["version"],
                "description": self.description, "path": str(self.root),
                "jobs": {name: spec["description"] for name, spec in self.jobs.items()}}


def _render(jobs: dict, job: str, params: dict[str, object]) -> str:
    if job not in jobs:
        raise ContractError(f"Unknown job '{job}'. Available: {', '.join(sorted(jobs))}")
    declared = jobs[job].get("params", [])
    unknown = sorted(set(params) - set(declared))
    if unknown:
        raise ContractError(f"Unknown parameter for job {job}: {', '.join(unknown)}")
    missing = [name for name in declared if name not in params]
    if missing:
        raise ContractError(f"Job {job} needs --param for: {', '.join(missing)}")
    values = {key: str(value) for key, value in params.items()}
    return "".join(literal + (values[name] if name is not None else "")
                   for literal, name, _, _ in string.Formatter().parse(jobs[job]["task"]))


def _check_text(text: str, label: str) -> None:
    for char in text:
        category = unicodedata.category(char)
        if (category in {"Cf", "Co", "Cn", "Cs", "Zl", "Zp"} or ord(char) in _HIDDEN
                or (category == "Cc" and char not in "\t\n\r")):
            name = unicodedata.name(char, "unnamed")
            raise ContractError(
                f"Plugin file contains invisible control character U+{ord(char):04X} {name}: {label}")


def _is_link(path: Path) -> bool:
    isjunction = getattr(os.path, "isjunction", None)
    return path.is_symlink() or bool(isjunction and isjunction(path))


def _read_files(root: Path) -> dict[str, bytes]:
    """Read every plugin file once; reject what a reviewer cannot read as plain text."""
    if _is_link(root):
        raise ContractError(f"Plugin folder may not be a symlink: {root}")
    files: dict[str, bytes] = {}
    for path in sorted(root.rglob("*")):
        if _is_link(path):
            raise ContractError(f"Plugins may not contain symlinks or junctions: {path}")
        if path.is_dir():
            continue
        if path.suffix.lower() not in TEXT_SUFFIXES:
            raise ContractError(f"Plugin file type not allowed (text only): {path.name}")
        if len(files) >= MAX_FILES:
            raise ContractError("Plugin has too many files.")
        data = path.read_bytes()
        if len(data) > MAX_FILE_BYTES:
            raise ContractError(f"Plugin file too large: {path.name}")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ContractError(f"Plugin file is not valid UTF-8: {path.name}") from exc
        _check_text(text, path.name)
        files[path.relative_to(root).as_posix()] = data
    return files


def _parse_manifest(files: dict[str, bytes]) -> dict:
    try:
        loader = _StrictLoader(files[MANIFEST].decode("utf-8-sig"))
        try:
            data = loader.get_single_data()
        finally:
            loader.dispose()
    except yaml.YAMLError as exc:
        raise ContractError(f"Invalid {MANIFEST}: {exc}") from exc
    if not isinstance(data, dict):
        raise ContractError(f"{MANIFEST} must be a mapping.")
    validate(data, "plugin")
    return data


def _relative(root: Path, value: str) -> str:
    """Return the plugin-relative POSIX key for ``value`` or reject escapes."""
    return inside(root, value).relative_to(root).as_posix()


def _resolve_roles(root: Path, data: dict, files: dict[str, bytes]) -> tuple[dict, dict[str, bytes]]:
    library_roles = read_json(LIBRARY / "roles.json")
    roles, texts = {}, {}
    for name, spec in data["roles"].items():
        if "builtin" in spec:
            base = library_roles.get(spec["builtin"])
            if base is None:
                raise ContractError(f"Unknown built-in role: {spec['builtin']}")
            skills = list(base["skills"]) + [s for s in spec.get("skills", []) if s not in base["skills"]]
            role = {**base, "skills": skills}
            texts[name] = (LIBRARY / base["instructions"]).read_bytes()
        else:
            key = _relative(root, spec["instructions"])
            if key not in files:
                raise ContractError(f"Missing role instructions: {spec['instructions']}")
            role = {"description": spec["description"], "skills": list(spec["skills"]),
                    "sandbox": spec["sandbox"], "can_review": spec.get("can_review", False)}
            texts[name] = files[key]
        role["instructions"] = f"roles/{name}.md"
        roles[name] = role
    return roles, texts


def _resolve_skills(roles: dict, files: dict[str, bytes]) -> dict[str, dict[str, bytes]]:
    own: dict[str, dict[str, bytes]] = {}
    for key, data in files.items():
        parts = PurePosixPath(key).parts
        if len(parts) >= 3 and parts[0] == "skills":
            own.setdefault(parts[1], {})["/".join(parts[2:])] = data
    for name in own:
        if (LIBRARY / "skills" / name).is_dir():
            raise ContractError(f"Plugin skill '{name}' would shadow a built-in skill; rename it.")
    bundles = {}
    for name in sorted({"dynamic-workflow"} | {s for role in roles.values() for s in role["skills"]}):
        if name in own:
            bundle = own[name]
        elif (LIBRARY / "skills" / name / "SKILL.md").is_file():
            bundle = read_bundle(LIBRARY / "skills" / name)
        else:
            raise ContractError(f"Unknown skill: {name} (neither in plugin skills/ nor built-in)")
        if "SKILL.md" not in bundle:
            raise ContractError(f"Skill {name} has no SKILL.md")
        skill_metadata_text(bundle["SKILL.md"].decode("utf-8-sig"), name, f"skills/{name}/SKILL.md")
        bundles[name] = bundle
    return bundles


def _check_policy(data: dict, roles: dict) -> None:
    writer = any(r["sandbox"] == "workspace-write" for r in roles.values())
    reviewer = any(r["can_review"] and r["sandbox"] == "read-only" for r in roles.values())
    if any(r["can_review"] and r["sandbox"] != "read-only" for r in roles.values()):
        raise ContractError("Review roles must use the read-only sandbox.")
    if writer and (not reviewer or data.get("require_review") is False):
        raise ContractError("A writing role requires an independent read-only review role.")
    permissions = data.get("permissions", {})
    if permissions.get("writes") == "allow" and not permissions.get("allow_write"):
        raise ContractError("permissions.writes=allow requires an explicit allow_write file list.")
    if permissions.get("allow_write"):
        WritePolicy(permissions["allow_write"])
    for job, spec in data["jobs"].items():
        declared = set(spec.get("params", []))
        for _, name, spec_format, conversion in string.Formatter().parse(spec["task"]):
            if name is None:
                continue
            if name not in declared or spec_format or conversion:
                raise ContractError(
                    f"Job {job} task may only use plain {{param}} fields of declared params, got {{{name}}}.")
    for case in data["evals"]:
        if case["job"] not in data["jobs"]:
            raise ContractError(f"Eval {case['name']} uses unknown job: {case['job']}")
        _render(data["jobs"], case["job"], case.get("params", {}))
        if case["expect_file"] in case.get("also_writes", []):
            raise ContractError(f"Eval {case['name']} lists its expect_file again in also_writes.")
        WritePolicy(eval_writes(case))


def _fingerprint(files: dict[str, bytes], role_texts: dict[str, bytes],
                 skill_files: dict[str, dict[str, bytes]]) -> str:
    """Hash everything that ends up in the pack, so library updates rebuild too."""
    digest = hashlib.sha256()

    def add(label: str, data: bytes) -> None:
        digest.update(label.encode() + b"\0" + hashlib.sha256(data).digest())

    for key in sorted(files):
        add(f"plugin/{key}", files[key])
    for role in sorted(role_texts):
        add(f"role/{role}", role_texts[role])
    for skill in sorted(skill_files):
        for key in sorted(skill_files[skill]):
            add(f"skill/{skill}/{key}", skill_files[skill][key])
    add("library/roles.json", (LIBRARY / "roles.json").read_bytes())
    for path in sorted((LIBRARY / "base").iterdir()):
        add(f"base/{path.name}", path.read_bytes())
    return digest.hexdigest()


def eval_writes(case: dict) -> list[str]:
    """Files an unattended eval run may write: the checked result plus declared side outputs."""
    return [case["expect_file"], *case.get("also_writes", [])]


def fixture_files(case: dict, files: dict[str, bytes]) -> dict[str, bytes]:
    """Input files of one eval case: everything below its fixtures folder, keyed relative to it."""
    folder = case.get("fixtures")
    if not folder:
        return {}
    prefix = str(PurePosixPath(folder)).strip("/") + "/"
    WritePolicy([prefix + "x"])  # same portable, in-plugin path rules as write targets
    selected = {key[len(prefix):]: data for key, data in files.items() if key.startswith(prefix)}
    if not selected:
        raise ContractError(f"Eval {case['name']} fixtures folder is empty or missing: {folder}")
    if case["expect_file"] in selected:
        raise ContractError(f"Eval {case['name']} fixtures must not contain the expected result file.")
    return selected


def load(root: Path, source: str = "path") -> Plugin:
    root = Path(root).absolute()
    if not (root / MANIFEST).is_file():
        raise ContractError(f"Not a plugin (missing {MANIFEST}): {root}")
    files = _read_files(root)  # before resolve(): a symlinked plugin folder must be rejected
    root = root.resolve()  # Windows 8.3 short names must compare equal to inside() results
    data = _parse_manifest(files)
    if data["name"] != root.name:
        raise ContractError(f"Plugin name '{data['name']}' must equal its folder name '{root.name}'.")
    roles, role_texts = _resolve_roles(root, data, files)
    _check_policy(data, roles)
    for case in data["evals"]:
        fixture_files(case, files)  # fail at load, not in the middle of an eval
    skill_files = _resolve_skills(roles, files)
    return Plugin(root, data, files, _fingerprint(files, role_texts, skill_files),
                  source, roles, role_texts, skill_files)


def discover(problems: list[dict] | None = None) -> dict[str, Plugin]:
    """All valid plugins by name; broken ones are skipped and reported in ``problems``."""
    found: dict[str, Plugin] = {}
    for source, base in search_paths():
        if not base.is_dir():
            continue
        for candidate in sorted(base.iterdir()):
            if candidate.name in found or not (candidate / MANIFEST).is_file():
                continue
            try:
                found[candidate.name] = load(candidate, source)
            except LOAD_ERRORS as exc:
                if problems is not None:
                    problems.append({"path": str(candidate), "error": str(exc)})
    return found


def resolve(name_or_path: str) -> Plugin:
    """Load one plugin by folder or by name, without loading any other plugin."""
    path = Path(name_or_path)
    if (path / MANIFEST).is_file():
        return load(path)
    slug(name_or_path)
    for source, base in search_paths():
        if (base / name_or_path / MANIFEST).is_file():
            return load(base / name_or_path, source)
    raise ContractError(f"Unknown plugin '{name_or_path}'. Available: {', '.join(sorted(discover()))}")


def _config(plugin: Plugin) -> dict:
    return {"version": 1, "id": plugin.name, "company": plugin.data.get("company", DEFAULT_COMPANY),
            "profile": f"plugin:{plugin.name}", "require_review": True,
            "limits": dict(DEFAULT_LIMITS), "roles": {n: dict(r) for n, r in plugin.roles.items()}}


def _stamp(target: Path) -> str | None:
    try:
        return json.loads((target / FINGERPRINT_FILE).read_text("utf-8")).get("fingerprint")
    except (OSError, ValueError, AttributeError):
        return None


def _swap(staging: Path, target: Path, keep: tuple[str, ...] = ()) -> None:
    """Replace ``target`` by ``staging``; kept folders move over, nothing is lost on failure."""
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(target)
        return
    backup = target.with_name(f".{target.name}.old-{uuid.uuid4().hex[:8]}")
    target.rename(backup)
    try:
        staging.rename(target)
    except OSError:
        backup.rename(target)
        raise
    for name in keep:
        if (backup / name).exists():
            shutil.rmtree(target / name, ignore_errors=True)
            shutil.move(str(backup / name), str(target / name))
    shutil.rmtree(backup, ignore_errors=True)


def materialize(plugin: Plugin, target: Path | None = None) -> Path:
    """Build (or rebuild after a change) the agent pack, keeping run history and workspace."""
    target = Path(target or home() / "agents" / plugin.name).absolute()
    config = _config(plugin)
    # The generated agent.json depends on code defaults too, so it is part of the build identity.
    build = hashlib.sha256((plugin.fingerprint + json.dumps(config, sort_keys=True)).encode("utf-8")).hexdigest()
    if _stamp(target) == build:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    staging = target.with_name(f".{target.name}.building-{uuid.uuid4().hex[:8]}")
    write_pack(staging, config, role_texts=plugin.role_texts, skill_files=plugin.skill_files)
    (staging / FINGERPRINT_FILE).write_text(json.dumps(
        {"plugin": plugin.name, "version": plugin.data["version"], "fingerprint": build}),
        encoding="utf-8")
    try:
        _swap(staging, target, keep=(".runs", "workspace"))
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return target


def install(source: Path, replace: bool = False) -> Path:
    """Copy a validated plugin into AgentKit home from its checked bytes, then re-check the copy."""
    plugin = load(Path(source))
    target = home() / "plugins" / plugin.name
    if target.exists() and not replace:
        raise ContractError(f"Plugin already installed: {target} (use --replace)")
    stage_root = home() / "plugins" / f".staging-{uuid.uuid4().hex[:8]}"
    staging = stage_root / plugin.name
    try:
        for key, data in plugin.files.items():
            path = staging / key
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        load(staging)
        _swap(staging, target)
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
    return target


_SKELETON = {
    MANIFEST: """\
name: "{name}"
version: "0.1.0"
description: "{title} - beschreibe hier in einem Satz, was diese Taetigkeit liefert."
model_class: strong
permissions:
  writes: ask
roles:
  bearbeiter:
    description: Erledigt die Taetigkeit und schreibt das Ergebnis in den Workspace
    instructions: roles/bearbeiter.md
    skills: ["{name}", verification-before-completion]
    sandbox: workspace-write
  pruefer:
    builtin: reviewer
jobs:
  standard:
    description: Standardauftrag
    task: "Erledige {{auftrag}}. Schreibe das Ergebnis nach ergebnis.md."
    params: [auftrag]
evals:
  - name: grundfall
    job: standard
    params: {{auftrag: einen kurzen Probeauftrag}}
    expect_file: ergebnis.md
    must_contain: ["#"]
""",
    "roles/bearbeiter.md": """\
# Bearbeiter

Du erledigst die Taetigkeit "{title}". Arbeite nur mit den Unterlagen im Workspace und
den Angaben im Auftrag. Erfinde keine Zahlen, Quellen oder Zusagen. Liefere das Ergebnis
als Datei im Workspace und nenne, was du geprueft hast und was offen bleibt.
""",
    "skills/{name}/SKILL.md": """\
---
name: "{name}"
description: Vorgehen fuer die Taetigkeit {title}.
---

# {title}

1. Auftrag und Unterlagen lesen; fehlende Pflichtangaben benennen statt raten.
2. Ergebnis erstellen.
3. Selbstpruefung: Jede Aussage ist durch Auftrag oder Unterlagen gedeckt.
""",
}


def new_skeleton(name: str, parent: Path) -> Path:
    slug(name)
    if (LIBRARY / "skills" / name).is_dir():
        raise ContractError(f"'{name}' is the name of a built-in skill; choose another plugin name.")
    root = Path(parent).absolute() / name
    if root.exists():
        raise ContractError(f"Target already exists: {root}")
    title = name.replace("-", " ").title()
    try:
        for relative, text in _SKELETON.items():
            path = root / relative.format(name=name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text.format(name=name, title=title), encoding="utf-8")
        load(root)
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise
    return root


def _run_checks(names: list[str], text: str, exists: bool, workspace: Path) -> list[str]:
    """Deterministic checks an eval case may demand on its result file."""
    problems: list[str] = []
    for name in names:
        if not exists:
            problems.append("Ergebnisdatei fehlt")
        elif name == "bmd-import":
            problems += bmd.check_import(text)["problems"]
        elif name == "finanz-memo":
            problems += [f"Zahl nicht belegt: {n}" for n in memo_check.check_files(
                text, workspace / "zahlen.csv", workspace / "hinweise.md")]
    return problems


def evaluate(plugin: Plugin, run: Callable[[str, Path, dict], dict], base: Path) -> dict:
    """Run every eval case in a fresh workspace and check the expected text."""
    cases = []
    for case in plugin.evals:
        workspace = Path(base) / case["name"]
        workspace.mkdir(parents=True, exist_ok=True)
        for key, data in fixture_files(case, plugin.files).items():
            target = inside(workspace, key)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)  # the checked bytes, not a re-read of the plugin folder
        outcome = run(plugin.task(case["job"], case.get("params", {})), workspace, case)
        status = outcome.get("status", "failed")
        result = inside(workspace, case["expect_file"])
        text = result.read_text("utf-8", errors="replace") if result.is_file() else ""
        missing = [needle for needle in case["must_contain"] if needle not in text]
        forbidden = [needle for needle in case.get("must_not_contain", []) if needle in text]
        words = len(text.split())
        too_long = words > case.get("max_words", words)
        check_problems = _run_checks(case.get("checks", []), text, result.is_file(), workspace)
        # Without the run's own reason a blocked case cannot be diagnosed.
        cases.append({"name": case["name"], "status": status, "missing": missing, "forbidden": forbidden,
                      "words": words, "too_long": too_long, "check_problems": check_problems,
                      "summary": str(outcome.get("summary", ""))[:500], "run_id": outcome.get("run_id"),
                      "passed": status == "completed" and not missing and not forbidden and not too_long
                      and not check_problems})
    return {"plugin": plugin.name, "passed": all(c["passed"] for c in cases), "cases": cases}
