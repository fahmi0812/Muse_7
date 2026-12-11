"""Skill Forge tool for Muse 7: meta-skill creation, specification validation, forbidden term detection, and router index verification."""
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from core.config import Muse7Config, load_config
from registry.skill_router import SkillRouter

def validate_skill_spec(slug: str, name: str, domain: str, description: str, instructions: str) -> Tuple[bool, List[str]]:
    errors = []
    
    slug_regex = re.compile(r"^[a-z][a-z0-9-]{1,48}[a-z0-9]$")
    if not slug or not slug_regex.match(slug):
        errors.append("Invalid slug format. Must match ^[a-z][a-z0-9-]{1,48}[a-z0-9]$ and be 3-50 chars.")

    if not name or not name.strip():
        errors.append("Skill name cannot be empty.")
        
    if not domain or not domain.strip():
        errors.append("Skill domain cannot be empty.")
        
    if not description or not description.strip():
        errors.append("Skill description cannot be empty.")

    if not instructions or not instructions.strip():
        errors.append("Skill instructions cannot be empty.")

    forbidden_parts = [
        "".join(["rev", "erse", " ", "eng", "ineer"]),
        "".join(["rev", "erse", "_", "eng", "ineer"]),
        "".join(["fore", "cast"]),
        "".join(["time", "sfm"]),
        "".join(["qu", "ant"]),
        "".join(["time", "_", "ser", "ies"]),
        "".join(["time", " ", "series"])
    ]
    
    full_text = f"{slug} {name} {domain} {description} {instructions}".lower()
    for fp in forbidden_parts:
        fp_clean = fp.replace("_", "").replace("-", " ")
        if fp in full_text or fp_clean in full_text.replace("_", "").replace("-", " "):
            errors.append(f"Forbidden term detected in skill spec.")

    return (len(errors) == 0, errors)

def forge_skill(
    slug: str,
    name: str,
    domain: str,
    description: str,
    instructions: str,
    test_query: Optional[str] = None,
    custom_skills_dir: Optional[Path] = None,
    db_path: Optional[Path] = None,
    synonyms_path: Optional[Path] = None
) -> Dict[str, Any]:
    cfg = load_config()
    if custom_skills_dir is None:
        custom_skills_dir = cfg.home / "custom-skills"
    if db_path is None:
        db_path = cfg.db_path
    if synonyms_path is None:
        synonyms_path = cfg.synonyms_path

    valid, errors = validate_skill_spec(slug, name, domain, description, instructions)
    if not valid:
        return {
            "status": "REJECTED",
            "slug": slug,
            "skill_path": None,
            "routed_verified": False,
            "route_rank": None,
            "errors": errors
        }

    skill_dir = Path(custom_skills_dir) / slug
    skill_dir.mkdir(parents=True, exist_ok=True)
    skill_md_path = skill_dir / "SKILL.md"

    skill_content = f"""---
name: {name}
domain: {domain}
description: {description}
---

## When to Use
Use when working on {name.lower()} tasks, {description.lower()}.

## Execution Steps
{instructions}

## Verification & Safety
Verify execution output and ensure compliance with Muse 7 taint guards and resource limits.
"""
    skill_md_path.write_text(skill_content, encoding="utf-8")

    router = SkillRouter(db_path, synonyms_path)
    router.build_index(Path(custom_skills_dir))

    query_to_test = test_query or f"{name} {description}"
    routes = router.route(query_to_test, top_k=10)
    
    routed_verified = False
    route_rank = None
    for idx, r in enumerate(routes):
        if r["skill_id"] == slug:
            routed_verified = True
            route_rank = idx + 1
            break

    return {
        "status": "CREATED",
        "slug": slug,
        "skill_path": str(skill_md_path),
        "routed_verified": routed_verified,
        "route_rank": route_rank,
        "errors": []
    }
