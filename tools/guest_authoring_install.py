"""Read the current frontend descriptor and verify the toolkit that owns this recipe."""
from __future__ import annotations

from pathlib import Path
import platform
import sys

from tools import guest_dependency_inputs
from tools.dev_workflow import tool_inventory
from tools.dev_workflow.common import decode, require


def verified_project(project: Path, language: str, *, exclude_when_captured=()):
    recipe = Path(__file__).resolve().parents[1]
    require(sys.platform == "linux" and platform.machine() == "x86_64" and recipe.name == "recipe",
            "use-the-installed-linux-x86-64-recipe-on-linux-or-wsl")
    payload = recipe.parent
    inputs = guest_dependency_inputs.capture_source(project, language, exclude_when_captured=exclude_when_captured)
    require(inputs.descriptor is not None, "installed-command-requires-a-frontend-project")
    descriptor = decode(inputs.descriptor)
    require(tool_inventory.check(payload, descriptor, "linux-x86_64"), "installed-tool-inventory-required")
    return payload, inputs, descriptor
