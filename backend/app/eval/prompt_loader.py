"""Runtime loader for immutable versioned system prompt Markdown files."""

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

MAX_PROMPT_BYTES = 32_000
SAFE_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]+$")
DEFAULT_PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"


@dataclass(frozen=True)
class PromptFile:
    version: str
    path: Path
    content: str
    content_hash: str
    byte_size: int


def resolve_prompts_dir(prompts_dir: Path | None = None) -> Path:
    if prompts_dir is not None:
        return prompts_dir
    env_dir = os.getenv("PROMPTS_DIR")
    return Path(env_dir) if env_dir else DEFAULT_PROMPTS_DIR


def load_prompt_metadata(version: str, prompts_dir: Path | None = None) -> PromptFile:
    cleaned = version.strip()
    if not cleaned or ".." in cleaned or not SAFE_VERSION_RE.match(cleaned):
        raise ValueError(f"Invalid prompt version identifier: {version!r}")

    base = resolve_prompts_dir(prompts_dir).resolve()
    target = (base / f"system_{cleaned}.md").resolve()
    if target.parent != base:
        raise ValueError(f"Prompt path escapes prompts directory: {version!r}")
    if not target.is_file():
        raise FileNotFoundError(f"System prompt file not found for version {cleaned!r}: {target}")

    raw = target.read_bytes()
    if len(raw) > MAX_PROMPT_BYTES:
        raise ValueError(f"Prompt file exceeds {MAX_PROMPT_BYTES} byte limit: {target.name}")

    content = raw.decode("utf-8", errors="strict")
    if not content.strip():
        raise ValueError(f"Prompt file is empty: {target.name}")

    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    return PromptFile(
        version=cleaned,
        path=target,
        content=content,
        content_hash=digest,
        byte_size=len(raw),
    )


def load_prompt_file(version: str, prompts_dir: Path | None = None) -> str:
    """Load system prompt text from prompts/system_<version>.md at runtime."""
    return load_prompt_metadata(version, prompts_dir=prompts_dir).content


def list_prompt_versions(prompts_dir: Path | None = None) -> list[str]:
    base = resolve_prompts_dir(prompts_dir)
    if not base.is_dir():
        return []
    versions: list[str] = []
    for path in sorted(base.glob("system_*.md")):
        name = path.stem.removeprefix("system_")
        if name and SAFE_VERSION_RE.match(name):
            versions.append(name)
    return versions
