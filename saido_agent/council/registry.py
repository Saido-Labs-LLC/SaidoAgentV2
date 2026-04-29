"""Council module — persona registry.

Loads `PersonaConfig` objects from a directory of markdown files with YAML
frontmatter. Each file is `<name>.md`, where the frontmatter holds the config
fields (name, display_name, description, role_tags, model_tier, project_scope,
excluded, knowledge_dir) and the body holds the system prompt.

Copyright (c) 2026 Saido Labs LLC. All rights reserved.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import yaml

from .schemas import PersonaConfig

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n(.*)$", re.DOTALL)


class PersonaRegistry:
    """Loads and serves :class:`PersonaConfig` objects from disk.

    The registry is read-eagerly on first access and cached. Reload by calling
    :meth:`load_all` again.
    """

    def __init__(self, persona_dir: Path | str):
        self.persona_dir = Path(persona_dir)
        self._cache: dict[str, PersonaConfig] = {}
        self._loaded = False

    def load_all(self) -> dict[str, PersonaConfig]:
        """Re-read all persona files. Returns the populated cache."""
        self._cache = {}
        if not self.persona_dir.exists():
            self._loaded = True
            return self._cache
        for path in sorted(self.persona_dir.glob("*.md")):
            cfg = self._load_one(path)
            if cfg is not None:
                self._cache[cfg.name] = cfg
        self._loaded = True
        return self._cache

    def get(self, name: str) -> Optional[PersonaConfig]:
        if not self._loaded:
            self.load_all()
        return self._cache.get(name)

    def list_for_project(
        self, project: str, include_excluded: bool = False
    ) -> list[PersonaConfig]:
        """All personas in scope for ``project``.

        A persona with empty ``project_scope`` is visible to every project;
        non-empty scopes are hard-restricted (project = tenant boundary).
        Recency-bound personas (``excluded=True``) are filtered by default.
        """
        if not self._loaded:
            self.load_all()
        result: list[PersonaConfig] = []
        for cfg in self._cache.values():
            if cfg.excluded and not include_excluded:
                continue
            if cfg.project_scope and project not in cfg.project_scope:
                continue
            result.append(cfg)
        return result

    def _load_one(self, path: Path) -> Optional[PersonaConfig]:
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        match = _FRONTMATTER_RE.match(text)
        if match is None:
            return None
        frontmatter_raw, body = match.group(1), match.group(2)
        meta = yaml.safe_load(frontmatter_raw) or {}
        if not isinstance(meta, dict):
            return None
        meta.setdefault("name", path.stem)
        meta["system_prompt"] = body.strip()
        return PersonaConfig.model_validate(meta)
