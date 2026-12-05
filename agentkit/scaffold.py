"""Generate independent agent packs without forking the shared runtime."""

from __future__ import annotations

import os
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Callable

from .catalog import Catalog, skill_metadata
from .contracts import ContractError, LIBRARY, read_json, slug, validate
from .storage import lock, save


def create(
    target: Path,
    profile: str,
    agent_id: str,
    company: str,
    *,
    roles: list[str] | None = None,
    extra_skills: list[tuple[str, str]] | None = None,
    require_review: bool | None = None,
    storage_writer: Callable[[Path, bytes], None] | None = None,
) -> Path:
    if require_review is not None and not isinstance(require_review, bool):
        raise ContractError("require_review must be a boolean.")
    if not isinstance(profile, str):
        raise ContractError("profile must be a profile name.")
    slug(agent_id)
    profiles = read_json(LIBRARY / "profiles.json")
    all_roles = read_json(LIBRARY / "roles.json")
    if roles is not None:
        if not isinstance(roles, list) or any(not isinstance(role, str) for role in roles):
            raise ContractError("roles must be a list of role names.")
        if not roles:
            raise ContractError("A composition must include at least one role.")
        for role in roles:
            slug(role)
        if len(roles) != len(set(roles)):
            raise ContractError("Duplicate role names are not allowed.")
        for role in roles:
            if role not in all_roles:
                raise ContractError(f"Unknown role: {role}")
        template_roles = roles
        template_review = (
            any(all_roles[r]["can_review"] for r in roles)
            if require_review is None
            else require_review
        )
        profile = "custom"
    else:
        if profile not in profiles:
            raise ContractError(f"Unknown profile: {profile}")
        template = profiles[profile]
        template_roles = template["roles"]
        template_review = (
            template["require_review"] if require_review is None else require_review
        )
    has_write_role = any(
        all_roles[role]["sandbox"] == "workspace-write" for role in template_roles
    )
    has_reviewer = any(all_roles[role]["can_review"] for role in template_roles)
    if has_write_role and not has_reviewer:
        raise ContractError("A writable composition requires a reviewing role.")
    if has_write_role and not template_review:
        raise ContractError("A writable composition cannot disable review.")
    if extra_skills is not None and not isinstance(extra_skills, list):
        raise ContractError("extra_skills must be a list of role/skill pairs.")
    extras = extra_skills or []
    seen_extras: set[tuple[str, str]] = set()
    for assignment in extras:
        if (
            not isinstance(assignment, (tuple, list))
            or len(assignment) != 2
            or any(not isinstance(value, str) for value in assignment)
        ):
            raise ContractError("Each extra skill must be a ROLE, SKILL pair.")
        role, skill = assignment
        slug(role)
        slug(skill)
        if role not in template_roles:
            raise ContractError(f"Skill assigned to missing role: {role}")
        if role not in all_roles:
            raise ContractError(f"Unknown role: {role}")
        if (role, skill) in seen_extras:
            raise ContractError(f"Duplicate skill assignment: {role}:{skill}")
        seen_extras.add((role, skill))
        skill_source = LIBRARY / "skills" / skill
        if not skill_source.is_dir():
            raise ContractError(f"Unknown built-in skill: {skill}")
        skill_metadata(skill_source / "SKILL.md")
    for role in template_roles:
        role_path = LIBRARY / "roles" / f"{role}.md"
        if not role_path.is_file():
            raise ContractError(f"Missing built-in role instructions: {role}")
    all_selected_skills = {"dynamic-workflow"}
    all_selected_skills.update(
        skill for role in template_roles for skill in all_roles[role]["skills"]
    )
    all_selected_skills.update(skill for _, skill in extras)
    for skill in all_selected_skills:
        skill_source = LIBRARY / "skills" / skill
        if not skill_source.is_dir():
            raise ContractError(f"Unknown built-in skill: {skill}")
        skill_metadata(skill_source / "SKILL.md")
    if template_review and not any(
        all_roles[r]["can_review"] and all_roles[r]["sandbox"] == "read-only"
        for r in template_roles
    ):
        raise ContractError(
            "A review-gated composition requires a read-only reviewing role."
        )
    if not company.strip() or len(company) > 100 or any(ch in company for ch in "\r\n"):
        raise ContractError(
            "Company must be a single nonempty line of at most 100 characters."
        )
    target = target.absolute()
    if target.exists():
        raise ContractError(f"Target already exists; choose a new directory: {target}")
    selected_roles = {name: dict(all_roles[name]) for name in template_roles}
    for name, data in selected_roles.items():
        data["skills"] = list(data["skills"])
    for role, skill in extras:
        if skill not in selected_roles[role]["skills"]:
            selected_roles[role]["skills"].append(skill)
    config = {
        "version": 1,
        "id": agent_id,
        "company": company,
        "profile": profile,
        "require_review": template_review,
        "limits": {
            "max_steps": 12,
            "max_failures": 3,
            "max_seconds": 1800,
            "call_timeout": 300,
            "max_context_chars": 100000,
        },
        "roles": selected_roles,
    }
    skills = {"dynamic-workflow"} | {
        name for role in selected_roles.values() for name in role["skills"]
    }
    return write_pack(
        target,
        config,
        role_texts={role: (LIBRARY / "roles" / f"{role}.md").read_bytes() for role in selected_roles},
        skill_files={name: read_bundle(LIBRARY / "skills" / name) for name in skills},
        storage_writer=storage_writer,
    )


def read_bundle(root: Path) -> dict[str, bytes]:
    """Read a trusted built-in skill bundle into memory (relative POSIX path -> bytes)."""
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def write_pack(
    target: Path,
    config: dict,
    *,
    role_texts: dict[str, bytes],
    skill_files: dict[str, dict[str, bytes]],
    storage_writer: Callable[[Path, bytes], None] | None = None,
) -> Path:
    """Write a self-contained agent pack from in-memory content and validate it.

    Content is passed as bytes, never as source paths, so what was checked is
    exactly what gets written. ``role_texts`` become ``roles/<role>.md``;
    ``skill_files`` map skill name to ``{relative path: bytes}`` under
    ``.agents/skills/<name>``. The target is removed again on any failure.
    """
    def write_bytes(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        if storage_writer is None:
            path.write_bytes(data)
        else:
            storage_writer(path, data)

    target.mkdir(parents=True)
    try:
        (target / "roles").mkdir()
        (target / "workspace").mkdir()
        for path in (LIBRARY / "base").iterdir():
            text = path.read_text(encoding="utf-8")
            for key, value in {
                "AGENT_ID": config["id"],
                "COMPANY": config["company"],
                "PROFILE": config["profile"],
            }.items():
                text = text.replace("{{" + key + "}}", value)
            write_bytes(target / path.name, text.encode("utf-8"))
        for role, data in role_texts.items():
            write_bytes(target / "roles" / f"{role}.md", data)
        for name in sorted(skill_files):
            for relative, data in skill_files[name].items():
                write_bytes(target / ".agents" / "skills" / name / relative, data)
        write_bytes(
            target / ".gitignore",
            b".runs/\n.agentkit-awake/\n.agentkit.lock\nworkspace/.agentkit.lock\n.env\n.env.*\n",
        )
        save(target / "agent.json", config, writer=storage_writer)
        Catalog(target)
        return target
    except Exception:
        shutil.rmtree(target, ignore_errors=True)
        raise


def _linked(path: Path) -> bool:
    """Reject symlinks and Windows reparse points, including junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _skill_path(catalog: Catalog, location: str, name: str) -> Path:
    directory = catalog.root / ".agents" / location
    target = directory / name
    if any(_linked(p) for p in (directory.parent, directory, target)):
        raise ContractError("Skill storage may not use links or junctions.")
    return target


def _checked_skill(source: Path) -> dict:
    if _linked(source) or not source.is_dir():
        raise ContractError(f"Expected a local skill folder (no links): {source}")
    for directory, folders, files in os.walk(source, followlinks=False):
        for name in folders + files:
            path = Path(directory) / name
            if _linked(path) or not (path.is_dir() or path.is_file()):
                raise ContractError(f"Skill bundles must contain ordinary files and directories: {path}")
    if not (source / "SKILL.md").is_file():
        raise ContractError(f"Missing SKILL.md: {source}")
    return skill_metadata(source / "SKILL.md")


def _role(catalog: Catalog, role: str | None) -> str:
    if role is None:
        writable = [r for r, d in catalog.roles.items() if d["sandbox"] == "workspace-write"]
        candidates = writable or [r for r, d in catalog.roles.items() if not d["can_review"]]
        candidates = candidates or list(catalog.roles)
        if len(candidates) != 1:
            raise ContractError(f"Specify --role: {', '.join(catalog.roles)}")
        return candidates[0]
    if role not in catalog.roles:
        raise ContractError(f"Unknown role: {role}")
    return role


def list_skills(agent_dir: Path | None = None) -> dict:
    available = [
        skill_metadata(path) for path in sorted((LIBRARY / "skills").glob("*/SKILL.md"))
        if path.parent.name != "dynamic-workflow"
    ]
    if agent_dir is None:
        return {"available": available}
    catalog = Catalog(agent_dir)
    disabled = _skill_path(catalog, "disabled-skills", "_").parent
    return {
        "agent": catalog.config["id"],
        "assigned": {r: d["skills"] for r, d in catalog.roles.items()},
        "disabled": sorted(p.parent.name for p in disabled.glob("*/SKILL.md")),
        "available": available,
    }


def _attach_skill(
    agent_dir: Path, role: str | None, *, name: str, source: Path | None
) -> tuple[str, str]:
    slug(name)
    if name == "dynamic-workflow":
        raise ContractError("dynamic-workflow is part of the agent core.")
    root = agent_dir.resolve()
    if not (root / "agent.json").is_file():
        raise ContractError(f"Missing agent.json: {root}")
    with lock(root / ".skill-config.lock"):
        catalog = Catalog(root)
        assigned_role = _role(catalog, role)
        assignment = catalog.roles[assigned_role]["skills"]
        target = _skill_path(catalog, "skills", name)
        disabled = _skill_path(catalog, "disabled-skills", name)
        if source is not None and (target.exists() or disabled.exists()):
            raise ContractError(f"{name} already exists in this pack. Use --skill {name} to reassign it.")
        if name in assignment:
            return name, assigned_role
        assignment.append(name)
        validate(catalog.config, "agent")
        if target.exists():
            _checked_skill(target)
            save(root / "agent.json", catalog.config)
        elif disabled.exists():
            _checked_skill(disabled)
            target.parent.mkdir(parents=True, exist_ok=True)
            disabled.rename(target)
            try:
                save(root / "agent.json", catalog.config)
            except Exception:
                target.rename(disabled)
                raise
        else:
            source = source if source is not None else LIBRARY / "skills" / name
            if not source.is_dir():
                raise ContractError(f"Unknown skill: {name}. Run agentkit skills or provide --source.")
            _checked_skill(source)
            if target.is_relative_to(source.resolve()):
                raise ContractError("Cannot install a skill inside its source folder.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".skill-", dir=target.parent.parent) as temp:
                staging = Path(temp) / name
                shutil.copytree(source, staging, symlinks=True)
                _checked_skill(staging)
                staging.rename(target)
                try:
                    save(root / "agent.json", catalog.config)
                except Exception:
                    target.rename(staging)
                    raise
        return name, assigned_role


def enable_skill(
    agent_dir: Path, role: str | None = None, *, name: str | None = None, source: Path | None = None
) -> tuple[str, str]:
    if source is not None:
        return _attach_skill(agent_dir, role, name=slug(source.name), source=source)
    return _attach_skill(agent_dir, role, name=slug(name), source=None)


def add_skill(agent_dir: Path, source: Path, role: str) -> str:
    """Backward-compatible entry point for installing reviewed local bundles."""
    return enable_skill(agent_dir, role, source=source)[0]


def remove_skill(agent_dir: Path, name: str, role: str | None = None) -> tuple[str, bool]:
    slug(name)
    if name == "dynamic-workflow":
        raise ContractError("dynamic-workflow is part of the agent core.")
    root = agent_dir.resolve()
    if not (root / "agent.json").is_file():
        raise ContractError(f"Missing agent.json: {root}")
    with lock(root / ".skill-config.lock"):
        catalog = Catalog(root)
        holders = [r for r, data in catalog.roles.items() if name in data["skills"]]
        if role is None and not holders:
            raise ContractError(f"Skill {name} is not assigned to any role.")
        if role is None and len(holders) > 1:
            raise ContractError(f"Specify --role: {', '.join(holders)}")
        assigned_role = holders[0] if role is None else _role(catalog, role)
        skills = catalog.roles[assigned_role]["skills"]
        if name not in skills:
            raise ContractError(f"Skill {name} is not assigned to {assigned_role}.")
        skills.remove(name)
        validate(catalog.config, "agent")
        still_used = any(name in data["skills"] for data in catalog.roles.values())
        if still_used:
            save(root / "agent.json", catalog.config)
        else:
            target = _skill_path(catalog, "skills", name)
            disabled = _skill_path(catalog, "disabled-skills", name)
            if disabled.exists():
                raise ContractError(f"Disabled skill folder already exists: {name}")
            disabled.parent.mkdir(parents=True, exist_ok=True)
            target.rename(disabled)
            try:
                save(root / "agent.json", catalog.config)
            except Exception:
                disabled.rename(target)
                raise
        return assigned_role, not still_used
