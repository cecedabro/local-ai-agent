"""Checks the rule that keeps the parts of this repo apart: Dewdrop (chat/) and the homelab assistant (assistant/) never import
each other's code, Dewdrop's browser (browser/) is only reached over HTTP, and the shared tools (tools/) and
the image rules and storage (imagegen/) import none of them. Run: python tools/check_boundaries.py
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEWDROP = {"coder"}
BROWSER = {"browserd"}
STUDIO = {"studio"}
ASSISTANT = {"agent", "hands", "helper", "reader", "terminal"}
# folder -> the packages that its code may not import
FORBIDDEN = {"chat": ASSISTANT | BROWSER, "assistant": DEWDROP | BROWSER | STUDIO, "tools": DEWDROP | ASSISTANT | BROWSER | STUDIO,
             "browser": DEWDROP | ASSISTANT | STUDIO, "imagegen": DEWDROP | ASSISTANT | BROWSER}
NOT_OURS = {".venv", "node_modules", "__pycache__"}


def imports(source: str) -> list[tuple[int, str]]:
    """(line number, top package) of every absolute import, also inside a function."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [(node.lineno, name.name.split(".")[0]) for name in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.append((node.lineno, node.module.split(".")[0]))
    return found


def problems(root: Path = ROOT) -> list[str]:
    """One line for every import that crosses a boundary."""
    out = []
    for folder, forbidden in FORBIDDEN.items():
        for path in sorted((root / folder).rglob("*.py")):
            relative = path.relative_to(root)
            if NOT_OURS & set(relative.parts):
                continue
            out += [f"{relative}:{line}: {folder}/ may not import {package}; put shared code in tools/webtools"
                    for line, package in imports(path.read_text()) if package in forbidden]
    return out


if __name__ == "__main__":
    found = problems()
    print("\n".join(found) or "boundaries: ok")
    sys.exit(bool(found))
