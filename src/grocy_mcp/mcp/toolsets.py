"""Which tools the MCP server offers.

Every tool definition is sent to the model with each conversation, so the server offers the
everyday tools by default and the specialised ones on request.
"""

from __future__ import annotations

import os
from collections.abc import Iterable

from grocy_mcp.exceptions import GrocyValidationError

TOOLSETS_ENV = "GROCY_MCP_TOOLSETS"

DEFAULT_TOOLSETS = (
    "stock",
    "shopping",
    "recipes",
    "meal_plan",
    "chores",
    "tasks",
    "catalog",
    "workflow",
    "system",
)

OPTIONAL_TOOLSETS = (
    "batteries",
    "equipment",
    "calendar",
    "files",
    "print",
    "admin",  # raw access to any Grocy entity, including delete
    "extras",  # narrower variants of tools that are in the default sets
)

TOOLSETS = DEFAULT_TOOLSETS + OPTIONAL_TOOLSETS


def parse_toolsets(value: str | Iterable[str] | None = None) -> frozenset[str]:
    """Resolve a selection such as ``"default,batteries"`` to toolset names.

    ``default`` and ``all`` stand for groups. Without a value the ``GROCY_MCP_TOOLSETS``
    environment variable is used, then the default sets.
    """
    if value is None:
        value = os.environ.get(TOOLSETS_ENV) or "default"
    names = value.split(",") if isinstance(value, str) else value
    selected: set[str] = set()
    for name in (n.strip().lower() for n in names):
        if not name:
            continue
        if name == "all":
            selected.update(TOOLSETS)
        elif name == "default":
            selected.update(DEFAULT_TOOLSETS)
        elif name in TOOLSETS:
            selected.add(name)
        else:
            raise GrocyValidationError(
                f"Unknown toolset '{name}'. Available: default, all, {', '.join(TOOLSETS)}."
            )
    if not selected:
        raise GrocyValidationError("No toolset selected.")
    return frozenset(selected)
