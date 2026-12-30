import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_repo_root
from app.core.enums import ErrorCode
from app.core.errors import AppError
from app.db.models import SkillRegistry
from app.harness.kb_service import parse_markdown_frontmatter

_REPO_ROOT = get_repo_root()
_SKILLS_DIR = _REPO_ROOT / "skills"


@dataclass(slots=True)
class LoadedSkill:
    skill_key: str
    name: str
    version: str
    owner_agent: str
    content_sha256: str
    metadata: dict[str, Any]
    body_md: str


def sync_skills_registry(db: Session, skills_dir: Path = _SKILLS_DIR) -> dict[str, int]:
    """Scan skills/*/SKILL.md, compute SHA-256, and idempotently sync to skills_registry."""
    if not skills_dir.exists():
        return {"synced": 0, "created": 0, "updated": 0}

    created = 0
    updated = 0
    synced = 0

    for skill_file in sorted(skills_dir.glob("*/SKILL.md")):
        raw_bytes = skill_file.read_bytes()
        sha256 = hashlib.sha256(raw_bytes).hexdigest()
        raw_text = raw_bytes.decode("utf-8")
        meta, _ = parse_markdown_frontmatter(raw_text)

        skill_key = str(meta.get("skill_key") or skill_file.parent.name).strip()
        name = str(meta.get("name") or skill_key).strip()
        version = str(meta.get("version") or "1.0.0").strip()
        owner_agent = str(meta.get("owner_agent") or skill_key).strip()
        rel_path = skill_file.relative_to(_REPO_ROOT).as_posix()

        existing = db.scalar(select(SkillRegistry).where(SkillRegistry.skill_key == skill_key))
        if existing is None:
            db.add(
                SkillRegistry(
                    skill_key=skill_key,
                    name=name,
                    version=version,
                    owner_agent=owner_agent,
                    file_path=rel_path,
                    content_sha256=sha256,
                    metadata_json=meta,
                    is_enabled=bool(meta.get("enabled", True)),
                    synced_at=datetime.now(UTC),
                )
            )
            created += 1
        else:
            changed = (
                existing.content_sha256 != sha256
                or existing.version != version
                or existing.name != name
                or existing.owner_agent != owner_agent
            )
            existing.name = name
            existing.version = version
            existing.owner_agent = owner_agent
            existing.file_path = rel_path
            existing.content_sha256 = sha256
            existing.metadata_json = meta
            existing.synced_at = datetime.now(UTC)
            if changed:
                updated += 1
        synced += 1

    db.commit()
    return {"synced": synced, "created": created, "updated": updated}


def load_skill(db: Session, skill_key: str) -> LoadedSkill:
    record = db.scalar(select(SkillRegistry).where(SkillRegistry.skill_key == skill_key))
    if record is None:
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Skill '{skill_key}' is not registered",
            status_code=404,
        )
    if not record.is_enabled:
        raise AppError(
            error_code=ErrorCode.INVALID_STATE_TRANSITION,
            message=f"Skill '{skill_key}' is currently disabled",
            status_code=409,
        )

    skill_path = _REPO_ROOT / record.file_path
    if not skill_path.exists():
        raise AppError(
            error_code=ErrorCode.RESOURCE_NOT_FOUND,
            message=f"Skill file missing on disk: {record.file_path}",
            status_code=404,
        )

    raw_bytes = skill_path.read_bytes()
    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    meta, body = parse_markdown_frontmatter(raw_bytes.decode("utf-8"))
    return LoadedSkill(
        skill_key=record.skill_key,
        name=record.name,
        version=record.version,
        owner_agent=record.owner_agent,
        content_sha256=sha256,
        metadata=meta,
        body_md=body,
    )


def get_enabled_skill_versions(db: Session) -> dict[str, str]:
    rows = db.scalars(
        select(SkillRegistry)
        .where(SkillRegistry.is_enabled.is_(True))
        .order_by(SkillRegistry.skill_key.asc())
    ).all()
    return {row.skill_key: row.version for row in rows}
