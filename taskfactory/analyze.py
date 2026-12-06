"""Stage 1: static analysis of the repository (no AI).

Produces a map of the public API: modules, classes, functions, signatures,
docstring summaries and existing test files. The map grounds the ideation
prompt in what actually exists at the base commit.
"""

from __future__ import annotations

import ast
from pathlib import Path

from .config import Config
from .util import write_json


def _sig(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    try:
        args = ast.unparse(fn.args)
    except Exception:  # pragma: no cover
        args = "..."
    ret = f" -> {ast.unparse(fn.returns)}" if fn.returns else ""
    return f"{fn.name}({args}){ret}"


def _doc1(node) -> str:
    doc = ast.get_docstring(node) or ""
    return doc.strip().split("\n\n")[0].replace("\n", " ")[:220]


def analyze_module(path: Path, rel: str) -> dict:
    tree = ast.parse(path.read_text())
    mod = {"module": rel, "doc": _doc1(tree), "classes": [], "functions": [], "lines": len(path.read_text().splitlines())}
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            methods = []
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if not sub.name.startswith("_") or sub.name == "__init__":
                        methods.append({"sig": _sig(sub), "doc": _doc1(sub)})
            mod["classes"].append({
                "name": node.name,
                "bases": [ast.unparse(b) for b in node.bases],
                "doc": _doc1(node),
                "methods": methods,
                "lineno": node.lineno,
            })
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            mod["functions"].append({"sig": _sig(node), "doc": _doc1(node), "lineno": node.lineno})
    return mod


def analyze(cfg: Config, out: Path | None = None) -> dict:
    repo = cfg.repo_dir
    src = repo / cfg.source_dir
    modules = [analyze_module(p, str(p.relative_to(repo))) for p in sorted(src.glob("*.py"))]
    exports: list[str] = []
    init = src / "__init__.py"
    if init.exists():
        for node in ast.parse(init.read_text()).body:
            if isinstance(node, ast.ImportFrom):
                exports += [a.asname or a.name for a in node.names]
    tests = sorted(str(p.relative_to(repo)) for p in (repo / cfg.tests_dir).rglob("test_*.py"))
    changes = (repo / "CHANGES.md").read_text() if (repo / "CHANGES.md").exists() else ""
    result = {
        "repo": cfg.repo_name,
        "base_commit": cfg.base_commit,
        "base_tag": cfg.base_tag,
        "public_exports": exports,
        "modules": modules,
        "test_files": tests,
        "recent_changes": changes[:6000],
        "stats": {
            "modules": len(modules),
            "classes": sum(len(m["classes"]) for m in modules),
            "functions": sum(len(m["functions"]) for m in modules),
            "source_lines": sum(m["lines"] for m in modules),
            "test_files": len(tests),
        },
    }
    if out:
        write_json(out, result)
    return result


def api_summary(analysis: dict, max_chars: int = 60000) -> str:
    """Compact text rendering of the API map for prompts."""
    lines = [f"Repository {analysis['repo']} at {analysis['base_tag']} ({analysis['base_commit']})",
             f"Public exports: {', '.join(analysis['public_exports'])}", ""]
    for m in analysis["modules"]:
        lines.append(f"## {m['module']} ({m['lines']} lines): {m['doc']}")
        for c in m["classes"]:
            lines.append(f"class {c['name']}({', '.join(c['bases'])}): {c['doc']}")
            for meth in c["methods"]:
                lines.append(f"    def {meth['sig']}")
        for f in m["functions"]:
            lines.append(f"def {f['sig']}: {f['doc']}")
        lines.append("")
    lines.append("Existing test files: " + ", ".join(analysis["test_files"]))
    text = "\n".join(lines)
    return text[:max_chars]


def read_source(cfg: Config, rel_paths: list[str], max_chars: int = 120000) -> str:
    """Concatenate source files (with headers) for implementation prompts."""
    parts, total = [], 0
    for rel in rel_paths:
        p = cfg.repo_dir / rel
        if not p.is_file():
            continue
        body = p.read_text()
        chunk = f"===== FILE: {rel} =====\n{body}\n"
        if total + len(chunk) > max_chars:
            break
        parts.append(chunk)
        total += len(chunk)
    return "".join(parts)
