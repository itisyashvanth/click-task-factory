"""Structured output schemas for every model call."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal[
    "command_dispatch",      # how commands/groups are resolved and invoked
    "parameter_validation",  # rules across or within parameters
    "type_conversion",       # new or extended value types
    "help_output",           # help pages, usage text, formatting
    "interactive_io",        # prompts, confirmations, terminal interaction
    "context_config",        # context settings, defaults, environment variables
    "testing_utilities",     # CliRunner / testing helpers
    "other",
]


class Idea(BaseModel):
    id: str = Field(description="short kebab-case identifier, e.g. 'group-command-aliases'")
    title: str
    kind: Kind
    summary: str = Field(description="2-4 sentences: what the user can do after this feature exists")
    motivation: str = Field(description="why a real click user would want this")
    api_sketch: str = Field(description="the public API: new parameters, functions, classes, with example usage")
    primary_module: str = Field(description="main source file to change, e.g. src/click/core.py")
    new_public_names: list[str] = Field(description="new identifiers/keyword names this introduces (used for novelty checks)")
    is_bug_fix: bool = Field(description="true if this fixes incorrect existing behaviour rather than adding behaviour")
    complexity: int = Field(description="1 (trivial) to 5 (very large); target 2-4")


class IdeaList(BaseModel):
    ideas: list[Idea]


class Behaviour(BaseModel):
    id: str = Field(description="B1, B2, ...")
    description: str


class Spec(BaseModel):
    title: str
    instruction_markdown: str = Field(description="complete instruction.md for the implementer")
    behaviours: list[Behaviour]
    edge_cases: list[str]
    files_to_modify: list[str] = Field(description="repository-relative source files that must change")


class Critique(BaseModel):
    ok: bool
    is_bug_fix: bool
    issues: list[str] = Field(description="concrete ambiguities or problems; empty if none")


class Edit(BaseModel):
    path: str = Field(description="repository-relative path")
    search: str = Field(description="exact existing text to replace (must occur exactly once); empty string to create a new file")
    replace: str = Field(description="replacement text (or full content of a new file)")


class Implementation(BaseModel):
    explanation: str
    edits: list[Edit]


class TestCase(BaseModel):
    name: str
    behaviour_ids: list[str]


class TestMap(BaseModel):
    tests: list[TestCase]


class FeatureTests(BaseModel):
    test_code: str = Field(description="complete contents of test_feature.py")
    tests: list[TestCase]


class RepairDecision(BaseModel):
    diagnosis: str
    fix: Literal["patch", "tests", "both"]
    edits: list[Edit] = Field(description="new edits to apply on top of the CURRENT implementation; empty if fix == 'tests'")
    test_code: str = Field(description="full replacement test_feature.py; empty string if fix == 'patch'")
    instruction_markdown: str = Field(description="full corrected instruction, ONLY if the instruction contradicts the base code or the frozen existing tests; otherwise empty string")


class FairnessReview(BaseModel):
    fair: bool
    unjustified_assertions: list[str] = Field(description="assertions that the instruction does not clearly justify")
    missing_from_instruction: list[str] = Field(description="details the instruction must state so the tests are fair")
