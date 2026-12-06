"""The frozen engine leaves modules out (apps/engine/youpdated-engine.spec). Dev venvs have them,
so nothing else would notice the package starting to need one: it would fail only in the apps."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "apps" / "engine" / "youpdated-engine.spec"

# Rich features that import an excluded module only when called: pygments for tracebacks, syntax; markdown_it for markdown
LAZY = re.compile(
    r"print_exception|RichHandler|rich\.(?:traceback|syntax|markdown|logging)|\bSyntax\(|\bMarkdown\(|Traceback\("
)


def excluded() -> list[str]:
    for node in ast.walk(ast.parse(SPEC.read_text())):
        if isinstance(node, ast.keyword) and node.arg == "excludes":
            return [ast.literal_eval(item) for item in node.value.elts]
    raise AssertionError(f"{SPEC} has no excludes=[...]")


def test_the_package_imports_without_the_modules_the_engine_leaves_out():
    code = f"""
import importlib, importlib.abc, pkgutil, sys
blocked = {excluded()!r}

class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] in blocked:
            raise ImportError(f"the engine leaves out {{name}}")

for name in [m for m in sys.modules if m.split(".")[0] in blocked]:
    del sys.modules[name]
sys.meta_path.insert(0, Block())
import youpdated
for info in pkgutil.walk_packages(youpdated.__path__, "youpdated."):
    importlib.import_module(info.name)
from youpdated.__main__ import main
"""
    subprocess.run([sys.executable, "-c", code], check=True, cwd=ROOT)


def test_nothing_calls_rich_features_that_need_a_left_out_module():
    found = [
        f"{path.relative_to(ROOT)}:{number}: {line.strip()}"
        for path in sorted((ROOT / "youpdated").rglob("*.py"))
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if LAZY.search(line)
    ]
    assert not found, "needs a module the frozen engine excludes:\n" + "\n".join(found)
