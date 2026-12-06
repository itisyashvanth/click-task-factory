"""Stages 2-3: generate feature ideas, then filter them deterministically.

Gates (no AI involved):
  * bug-fix gate      - reject ideas flagged as fixes, or worded like fixes
  * novelty gate      - reject ideas whose new names already exist at the base
                        commit or on the newest upstream branch, in code or docs
  * diversity gate    - greedy selection: distinct `kind`, prefer distinct modules,
                        reject near-duplicate summaries (token Jaccard)
"""

from __future__ import annotations

import re

from . import prompts
from .analyze import api_summary
from .config import Config
from .llm import LLM
from .repo import git_grep_count, upstream_ref
from .schemas import Idea, IdeaList
from .util import log

BUGFIX_WORDS = re.compile(r"\b(fix(es|ed)?|bug|incorrect(ly)?|crash(es)?|regression|broken|wrongly)\b", re.I)
GENERIC_NAMES = {"name", "value", "default", "type", "help", "ctx", "context", "param", "option",
                 "args", "kwargs", "command", "group", "callback", "required", "hidden"}


def generate_ideas(cfg: Config, llm: LLM, analysis: dict) -> list[Idea]:
    user = prompts.IDEATE.format(
        base_commit=cfg.base_commit,
        base_tag=cfg.base_tag,
        n=cfg.num_ideas,
        api=api_summary(analysis),
        changes=analysis["recent_changes"],
    )
    res = llm.structured(
        stage="ideate", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
        user=user, output=IdeaList, effort=cfg.main_effort, max_tokens=16000,
    )
    return res.ideas


def generate_hard_ideas(cfg: Config, llm: LLM, analysis: dict, avoid: str) -> list[Idea]:
    """Demanding ideas (complexity 4-5, cross-cutting) away from already covered areas."""
    user = prompts.IDEATE_HARD.format(
        base_commit=cfg.base_commit, base_tag=cfg.base_tag, n=cfg.num_ideas,
        api=api_summary(analysis), changes=analysis["recent_changes"], avoid=avoid,
    )
    res = llm.structured(
        stage="ideate-hard", model=cfg.main_model, system=prompts.SYSTEM_ENGINEER,
        user=user, output=IdeaList, effort=cfg.main_effort, max_tokens=16000,
    )
    return res.ideas


def _tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z_]{4,}", text.lower())}


def jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / max(1, len(ta | tb))


def novelty_check(cfg: Config, idea: Idea) -> dict:
    """Search the base commit and newest upstream for the idea's new names."""
    upstream = upstream_ref(cfg)
    hits = {}
    for raw in idea.new_public_names:
        name = raw.strip().split("(")[0].split(".")[-1].strip("`'\" ")
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{2,}", name) or name.lower() in GENERIC_NAMES:
            continue
        # Match as keyword argument, attribute, def/class, or documented name.
        pattern = rf"(\b{name}\s*=|def {name}\b|class {name}\b|\.{name}\b|`{name}`)"
        for ref in ("HEAD", upstream):
            n = git_grep_count(cfg, pattern, ref, ["src", "docs", "CHANGES.md"])
            if n:
                hits[f"{name}@{ref}"] = n
    return {"upstream_ref": upstream, "hits": hits, "novel": not hits}


def select_ideas(cfg: Config, ideas: list[Idea], k: int) -> tuple[list[Idea], list[dict]]:
    """Return (ordered candidates, decision log). Candidates beyond k are backups."""
    decisions: list[dict] = []
    passed: list[tuple[Idea, dict]] = []
    for idea in ideas:
        d = {"id": idea.id, "title": idea.title, "kind": idea.kind, "module": idea.primary_module}
        text = f"{idea.title} {idea.summary}"
        if idea.is_bug_fix or BUGFIX_WORDS.search(text):
            d["decision"] = "rejected: bug-fix"
        elif not 1 <= idea.complexity <= 5 or idea.complexity == 1:
            d["decision"] = f"rejected: complexity {idea.complexity}"
        else:
            nov = novelty_check(cfg, idea)
            d["novelty"] = nov
            if not nov["novel"]:
                d["decision"] = "rejected: already exists upstream"
            else:
                d["decision"] = "eligible"
                passed.append((idea, d))
        decisions.append(d)

    # Greedy diverse ordering: new kind first, then new module, then complexity closest to 3.
    ordered: list[Idea] = []
    remaining = [i for i, _ in passed]
    while remaining:
        used_kinds = {i.kind for i in ordered}
        used_mods = {i.primary_module for i in ordered}

        def score(i: Idea):
            dup = max((jaccard(i.summary, j.summary) for j in ordered), default=0.0)
            return (
                i.kind in used_kinds,          # prefer unseen kind
                dup > 0.45,                     # avoid near duplicates
                i.primary_module in used_mods,  # prefer unseen module
                abs(i.complexity - 3),
            )

        best = min(remaining, key=score)
        remaining.remove(best)
        dup = max((jaccard(best.summary, j.summary) for j in ordered), default=0.0)
        if dup > 0.6:
            for d in decisions:
                if d["id"] == best.id:
                    d["decision"] = f"rejected: near-duplicate (jaccard {dup:.2f})"
            continue
        ordered.append(best)

    for rank, i in enumerate(ordered, 1):
        for d in decisions:
            if d["id"] == i.id:
                d["rank"] = rank
                d["decision"] = "selected" if rank <= k else "backup"
    log.info("ideas: %d generated, %d eligible, %d selected", len(ideas), len(ordered), min(k, len(ordered)))
    return ordered, decisions
