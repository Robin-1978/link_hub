"""Provider registry for development session projections."""

from .codex_adapter import Codex
from .opencode_adapter import OpenCode
from .project_adapters import ACPProject


PROVIDERS = {
    "codex": Codex,
    "opencode": OpenCode,
    "claude": ACPProject,
    "pi": ACPProject,
    "cursor": ACPProject,
    "grok-build": ACPProject,
}
