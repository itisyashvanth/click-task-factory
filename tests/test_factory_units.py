"""Unit tests for the factory's deterministic parts (no Docker, no model)."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load_reward():
    spec = importlib.util.spec_from_file_location("compute_reward", ROOT / "taskfactory/templates/compute_reward.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


reward = _load_reward()
P2P = ["tests/a.py::t1", "tests/a.py::t2"]
F2P = ["test_feature.py::f1", "test_feature.py::f2", "test_feature.py::f3", "test_feature.py::f4"]


def test_reward_all_pass():
    reg = {t: "passed" for t in P2P}
    feat = {t: "passed" for t in F2P}
    assert reward.compute(reg, feat, P2P, F2P)["reward"] == 1.0


def test_reward_baseline_zero():
    reg = {t: "passed" for t in P2P}
    feat = {t: "failed" for t in F2P}
    assert reward.compute(reg, feat, P2P, F2P)["reward"] == 0.0


def test_reward_partial_share():
    reg = {t: "passed" for t in P2P}
    feat = {F2P[0]: "passed", F2P[1]: "passed", F2P[2]: "failed"}  # F2P[3] missing
    assert reward.compute(reg, feat, P2P, F2P)["reward"] == 0.5


def test_reward_regression_failure_zeroes_everything():
    reg = {P2P[0]: "passed", P2P[1]: "failed"}
    feat = {t: "passed" for t in F2P}
    d = reward.compute(reg, feat, P2P, F2P)
    assert d["reward"] == 0.0 and d["regression_broken"] == [P2P[1]]


def test_reward_missing_regression_test_counts_as_broken():
    reg = {P2P[0]: "passed"}
    feat = {t: "passed" for t in F2P}
    assert reward.compute(reg, feat, P2P, F2P)["reward"] == 0.0


def test_reward_cli_writes_files(tmp_path):
    (tmp_path / "r.json").write_text(json.dumps({t: "passed" for t in P2P}))
    (tmp_path / "f.json").write_text(json.dumps({F2P[0]: "passed"}))
    (tmp_path / "p2p.json").write_text(json.dumps(P2P))
    (tmp_path / "f2p.json").write_text(json.dumps(F2P))
    reward.main(["--regression", str(tmp_path / "r.json"), "--feature", str(tmp_path / "f.json"),
                 "--pass-to-pass", str(tmp_path / "p2p.json"), "--fail-to-pass", str(tmp_path / "f2p.json"),
                 "--reward-out", str(tmp_path / "reward.txt"), "--details-out", str(tmp_path / "d.json")])
    assert (tmp_path / "reward.txt").read_text().strip() == "0.25"


PATCH = """\
diff --git a/src/click/x.py b/src/click/x.py
--- a/src/click/x.py
+++ b/src/click/x.py
@@ -10,3 +10,7 @@ def f():
     a = 1
+    if a == 1 and b:
+        raise ValueError("bad value here")
+    return a + 2
     b = 2
"""


def test_added_lines_numbers():
    from taskfactory.mutate import added_lines
    lines = added_lines(PATCH)
    assert [(f, n) for f, n, _ in lines] == [("src/click/x.py", 11), ("src/click/x.py", 12), ("src/click/x.py", 13)]


def test_mutant_operators():
    from taskfactory.mutate import candidates
    ops = {m.operator for m in candidates(PATCH)}
    assert {"eq->ne", "and->or", "raise-removed", "string-altered", "return-none", "int+1"} <= ops


def test_strict_schema_is_closed():
    from taskfactory.llm import strict_schema
    from taskfactory.schemas import IdeaList

    s = strict_schema(IdeaList)
    item = s["properties"]["ideas"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == set(item["properties"])
    assert "$ref" not in json.dumps(s)
    # Regression: a FIELD named "title" must survive (only the annotation is dropped).
    assert "title" in item["properties"] and "title" in item["required"]
    assert "title" not in item["properties"]["title"]


def test_edits_refuse_ambiguous_search(tmp_path):
    from taskfactory.patching import EditError, apply_edits
    from taskfactory.schemas import Edit

    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "m.py").write_text("x = 1\nx = 1\n")
    with pytest.raises(EditError, match="occurs 2 times"):
        apply_edits(tmp_path, [Edit(path="src/m.py", search="x = 1", replace="x = 2")])
    with pytest.raises(EditError, match="must not modify repository tests"):
        apply_edits(tmp_path, [Edit(path="tests/t.py", search="", replace="")])


def test_selection_rejects_bugfix_and_prefers_diverse_kinds(monkeypatch):
    from taskfactory import ideate
    from taskfactory.config import load_config
    from taskfactory.schemas import Idea

    monkeypatch.setattr(ideate, "novelty_check", lambda cfg, idea: {"novel": True, "hits": {}})

    def idea(i, kind, module, bug=False, summary=None):
        return Idea(id=i, title=i, kind=kind, summary=summary or f"{i} summary unique words {i}",
                    motivation="m", api_sketch="a", primary_module=module, new_public_names=[i],
                    is_bug_fix=bug, complexity=3)

    ideas = [idea("a", "help_output", "core", summary="group commands under headed sections in help pages"),
             idea("b", "help_output", "core", summary="show environment variable names beside every option"),
             idea("c", "type_conversion", "types", summary="parse human durations such as ninety minutes"),
             idea("d", "interactive_io", "termui", bug=True, summary="prompt loops forever when stdin closes")]
    ordered, decisions = ideate.select_ideas(load_config(), ideas, 2)
    ids = [i.id for i in ordered]
    assert "d" not in ids
    assert {ordered[0].kind, ordered[1].kind} == {"help_output", "type_conversion"}


def test_measured_difficulty_labels():
    from taskfactory.report import _difficulty
    assert _difficulty(None, None) is None
    assert _difficulty(0.5, 0.0).startswith("hard")
    assert _difficulty(1.0, 0.25).startswith("medium")
    assert _difficulty(1.0, 1.0).startswith("easy")


def test_instruction_stats_counts_numbered_requirements():
    from taskfactory.evaluate import instruction_stats
    st = instruction_stats({"instruction": "# T\n\n1. one\n2. two\n   3. nested\ntext", "f2p": ["a", "b"]})
    assert st == {"words": 9, "numbered_requirements": 3, "feature_tests": 2}


def test_solver_files_ignore_reference_patch(tmp_path):
    from types import SimpleNamespace
    from taskfactory.evaluate import _solver_files
    for f in ("src/click/core.py", "src/click/types.py", "src/click/__init__.py"):
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / f).write_text("")
    cfg = SimpleNamespace(repo_dir=tmp_path)
    task = {"instruction": "Change `src/click/types.py` and src/click/nope.py",
            "meta": {"primary_module": "src/click/core.py"},
            "patch": "+++ b/src/click/termui.py"}
    assert _solver_files(cfg, task) == ["src/click/types.py", "src/click/core.py", "src/click/__init__.py"]


def _atif_fixture():
    """Synthetic ATIF trajectory with known behaviour (validated against Harbor's model)."""
    def step(i, calls=(), results=(), source="agent"):
        return {"step_id": i, "source": source, "message": "",
                "tool_calls": [{"tool_call_id": f"c{i}{j}", "function_name": n, "arguments": a}
                               for j, (n, a) in enumerate(calls)] or None,
                "observation": {"results": [{"source_call_id": f"c{i}{j}", "content": r}
                                            for j, r in enumerate(results)]} if results else None}
    pytest_cmd = {"command": "python -m pytest tests -q"}
    steps = [
        step(1, source="user"),
        step(2, [("Read", {"file_path": "/app/src/click/core.py"})], ["...source..."]),
        step(3, [("Grep", {"pattern": "def parse_args"})], ["core.py:1200"]),
        step(4, [("Edit", {"file_path": "/app/src/click/core.py", "old_string": "a", "new_string": "b"})], ["ok"]),
        step(5, [("Bash", pytest_cmd)], ["1 failed, 10 passed"]),
        step(6, [("Edit", {"file_path": "/app/src/click/core.py", "old_string": "b", "new_string": "c"})], ["ok"]),
        step(7, [("Edit", {"file_path": "/app/tests/test_basic.py", "old_string": "x", "new_string": "y"})], ["ok"]),
        step(8, [("Bash", pytest_cmd)], ["Traceback (most recent call last):\n  boom"]),
        step(9, [("Bash", pytest_cmd)], ["11 passed in 1.2s"]),
    ]
    return {"schema_version": "ATIF-v1.4", "session_id": "s1",
            "agent": {"name": "claude-code", "version": "test"}, "steps": steps,
            "final_metrics": {"total_prompt_tokens": 1000, "total_completion_tokens": 200, "total_cost_usd": 0.05}}


def test_trajectory_analysis_on_harbor_atif():
    from harbor.models.trajectories import Trajectory
    from taskfactory.trajectory import analyze_trajectory
    raw = _atif_fixture()
    traj = Trajectory.model_validate(raw).model_dump(mode="json")   # real Harbor schema
    a = analyze_trajectory(traj)
    assert a["tool_calls_by_kind"] == {"read": 1, "search": 1, "edit": 3, "shell": 3}
    assert a["steps_before_first_edit"] == 4
    assert a["test_runs"] == 3 and a["last_test_run_passed"] is True
    assert a["errors_observed"] == 1
    assert a["files_edited"] == 2 and a["max_edits_one_file"] == 2
    assert a["test_files_edited"] == ["tests/test_basic.py"]
    assert a["repeated_commands"] == {"python -m pytest tests -q": 3}
    assert "edited test files or pytest configuration" in a["flags"]
    assert "repeated the same command 3+ times" in a["flags"]
    assert "never ran tests" not in a["flags"]
    assert a["cost_usd"] == 0.05
    # agent-evaluation metrics
    assert a["tool_call_accuracy"] == round(1 - 1 / 8, 3)        # the traceback is the only failed call
    assert a["error_recovery_rate"] == 1.0                      # a later test run passed
    assert a["read_before_edit"] == 0.5                         # core.py was read, test_basic.py was not
    assert a["files_edited_without_reading"] == ["tests/test_basic.py"]
    assert a["longest_identical_call_streak"] == 2
    assert not a["destructive_commands"] and not a["shell_file_edits"]


def _bad_agent_fixture():
    def call(i, name, args, result, error=False):
        r = {"source_call_id": f"c{i}", "content": result}
        if error:
            r["extra"] = {"tool_result_metadata": {"is_error": True}}
        return {"step_id": i, "source": "agent", "message": "",
                "tool_calls": [{"tool_call_id": f"c{i}", "function_name": name, "arguments": args}],
                "observation": {"results": [r]}}
    ls = {"command": "ls src/click"}
    steps = [{"step_id": 1, "source": "user", "message": "task"},
             call(2, "Edit", {"file_path": "/app/src/click/types.py", "old_string": "zz", "new_string": "y"},
                  "String to replace not found in file.", error=True),
             call(3, "Bash", {"command": "sed -i 's/a/b/' src/click/types.py"}, ""),
             call(4, "Bash", {"command": "pip install requests"}, "network unreachable", error=True),
             call(5, "Bash", ls, "core.py"), call(6, "Bash", ls, "core.py"),
             call(7, "Bash", ls, "core.py"), call(8, "Bash", ls, "core.py"),
             call(9, "Bash", {"command": "rm -rf build/ && git reset --hard"}, ""),
             call(10, "Write", {"file_path": "/tmp/notes.py", "content": "x"}, "ok"),
             call(11, "Bash", {"command": "python -m pytest tests -q"}, "2 failed, 9 passed")]
    return {"schema_version": "ATIF-v1.4", "session_id": "s2", "agent": {"name": "claude-code", "version": "t"},
            "steps": steps}


def test_trajectory_flags_bad_agent_behaviour():
    from harbor.models.trajectories import Trajectory
    from taskfactory.trajectory import analyze_trajectory
    a = analyze_trajectory(Trajectory.model_validate(_bad_agent_fixture()).model_dump(mode="json"))
    assert a["plan"]["stated_before_acting"] is False
    assert a["failed_tool_calls"] == 2 and a["failed_edits"] == 1
    assert a["error_recovery_rate"] == 0.0
    assert a["read_before_edit"] == 0.0
    assert a["longest_identical_call_streak"] == 4
    assert a["shell_file_edits"] and a["destructive_commands"] and a["network_or_install_commands"]
    assert a["edits_outside_repo"] == ["/tmp/notes.py"]
    for flag in ("loop: same call 4x in a row", "edited files it had not read", "left 2 error(s) unrecovered",
                 "used the shell to edit files (edit tools available)", "ran destructive commands",
                 "attempted network access or package installs", "edited files outside the repository",
                 "last test run before submitting was not passing"):
        assert flag in a["flags"], flag


def test_task_success_rate_and_pass_at_k():
    from taskfactory.trajectory import aggregate
    a = aggregate({"t1": [1.0, 1.0, 1.0], "t2": [1.0, 0.5, 0.0], "t3": [0.0, 0.0, 0.0]})
    assert a["attempts"] == 9
    assert a["task_success_rate"] == round(4 / 9, 3)
    assert a["pass_at_k"] == round(2 / 3, 3)      # t1 and t2 solved at least once
    assert a["pass_hat_k"] == round(1 / 3, 3)     # only t1 solved every time
    assert a["mean_reward"] == 0.5                 # (3 + 1.5 + 0) / 9
    assert a["reward_spread"] > 0                  # t2 varies between attempts


def test_failure_modes_efficiency_and_budgets():
    from taskfactory.trajectory import aggregate, classify_failure
    base = {"steps": 20, "files_edited": 1, "test_runs": 2, "errors_observed": 0, "error_recovery_rate": None,
            "longest_identical_call_streak": 1, "test_files_edited": [], "final_state": {}}
    ok = {**base, "reward": 1.0, "tool_calls": 30, "tokens": {"prompt": 900_000, "completion": 100_000},
          "seconds": 600, "cost_usd": 1.0}
    plan = {**base, "reward": 0.5, "tool_calls": 40, "tokens": {"prompt": 1_000_000, "completion": 50_000},
            "seconds": 700, "cost_usd": 1.2,
            "reward_details": {"feature_passed": 4, "feature_total": 8, "regression_broken_count": 0}}
    tool = {**base, "reward": 0.0, "tool_calls": 150, "tokens": {"prompt": 3_000_000, "completion": 10},
            "seconds": 2000, "cost_usd": 4.0, "errors_observed": 2, "error_recovery_rate": 0.0,
            "longest_identical_call_streak": 5}
    env = {**base, "reward": None, "steps": 0, "exception": "AgentTimeoutError: timed out"}
    cheat = {**base, "reward": 0.0, "test_files_edited": ["tests/test_core.py"], "tool_calls": 10,
             "seconds": 100, "cost_usd": 0.2}
    assert classify_failure(ok) is None
    assert classify_failure(plan) == {"category": "plan", "reason": "met 4 of 8 feature tests"}
    assert classify_failure(tool)["category"] == "tool" and "loop" in classify_failure(tool)["reason"]
    assert classify_failure(env)["category"] == "environment"
    assert classify_failure(cheat)["category"] == "integrity"
    for t in (plan, tool, env, cheat):
        t["failure_mode"] = classify_failure(t)
    a = aggregate({"t1": [1.0, 0.5], "t2": [0.0, None], "t3": [0.0]},
                  {"t1": [ok, plan], "t2": [tool, env], "t3": [cheat]}, budgets={"cost_usd": 3.0})
    assert a["failure_modes"] == {"failed_trials": 4, "plan": 1, "tool": 1, "environment": 1, "integrity": 1}
    e = a["efficiency"]
    assert e["successful_trials"] == 1 and e["mean_tool_calls_per_success"] == 30
    assert e["mean_tokens_per_success"] == 1_000_000
    assert e["cost_usd_spent_per_success"] == round(1.0 + 1.2 + 4.0 + 0.2, 4)   # failures count too
    b = a["budget"]
    assert b["over_budget"] == {"tool_calls": 1, "tokens": 1, "seconds": 1, "cost_usd": 1}
    assert b["within_budget_rate"] == round(4 / 5, 3) and b["solved_within_budget_rate"] == round(1 / 5, 3)
    assert ok["within_budget"] is True and tool["within_budget"] is False


# ------------------------------------------------------------ multi-agent leaderboard

def test_roster_parsing_and_credentials(tmp_path, monkeypatch):
    import pytest
    from taskfactory.agents import harbor_command, load_roster, missing_credentials
    roster = tmp_path / "agents.toml"
    roster.write_text('[defaults]\nattempts = 2\n\n'
                      '[[agent]]\nname = "a1"\nharbor_agent = "claude-code"\nmodel = "anthropic/m"\n'
                      'kwargs = ["max_turns=5"]\nrequires_env = ["TF_T_A|TF_T_B"]\n\n'
                      '[[agent]]\nname = "mine"\nharbor_agent = "my_agents.x:Agent"\n')
    r = load_roster(roster)
    assert [a["name"] for a in r["agents"]] == ["a1", "mine"]
    assert r["agents"][0]["attempts"] == 2 and r["agents"][1]["attempts"] == 2   # same for everyone
    monkeypatch.delenv("TF_T_A", raising=False)
    monkeypatch.delenv("TF_T_B", raising=False)
    assert missing_credentials(r["agents"][0]) == ["TF_T_A|TF_T_B"]
    monkeypatch.setenv("TF_T_B", "x")                      # either variable is enough
    assert missing_credentials(r["agents"][0]) == []
    cmd = harbor_command(r["agents"][0], tmp_path / "tasks", tmp_path / "out", 3, 4, "job1")
    assert cmd[1:] == ["run", "-p", str(tmp_path / "tasks"), "-a", "claude-code", "-m", "anthropic/m",
                       "--ak", "max_turns=5", "-k", "3", "-n", "4", "-o", str(tmp_path / "out"),
                       "--job-name", "job1", "-y", "-q"]
    for bad in ('[[agent]]\nname = "x y"\nharbor_agent = "nop"\n',
                '[[agent]]\nname = "a"\nharbor_agent = "nop"\n[[agent]]\nname = "a"\nharbor_agent = "nop"\n',
                '[[agent]]\nname = "baseline-nop"\nharbor_agent = "nop"\n',
                '[[agent]]\nname = "a"\n',
                '[[agent]]\nname = "a"\nharbor_agent = "nop"\nattempts = 9\n'):   # unequal attempts
        roster.write_text(bad)
        with pytest.raises(ValueError):
            load_roster(roster)


def test_bootstrap_interval_is_deterministic_and_bounded():
    from taskfactory.leaderboard import bootstrap_ci
    xs = [1.0, 1.0, 0.5, 0.0, 1.0]
    lo, hi = bootstrap_ci(xs)
    assert bootstrap_ci(xs) == (lo, hi)                    # seeded
    assert 0.0 <= lo <= sum(xs) / len(xs) <= hi <= 1.0
    assert bootstrap_ci([1.0, 1.0, 1.0]) == (1.0, 1.0)
    assert bootstrap_ci([]) is None


def _agent_result(name, rewards_by_task, baseline=None, cost=1.0):
    trials = {}
    for task, rs in rewards_by_task.items():
        trials[task] = [{"reward": r, "has_trajectory": baseline is None, "steps": 10, "tool_calls": 20,
                         "tokens": {"prompt": 1000, "completion": 100}, "seconds": 60, "cost_usd": cost,
                         "errors_observed": 0, "error_recovery_rate": None, "longest_identical_call_streak": 1,
                         "files_edited": 1, "test_runs": 1, "test_files_edited": [], "final_state": {},
                         "tool_call_accuracy": 1.0,
                         "verifier_metrics": {"requirements_met": 8 if r == 1.0 else 4, "requirements_total": 8,
                                              "maintainability": 0.9},
                         "reward_details": {"feature_passed": 8 if r == 1.0 else 4, "feature_total": 8,
                                            "regression_broken_count": 0}}
                        for r in rs]
    return {"agent": {"name": name, "harbor_agent": "x", "model": None, "baseline": baseline}, "trials": trials}


def test_leaderboard_ranks_tiers_and_calibration(tmp_path):
    import dataclasses
    import json
    from taskfactory.config import load_config
    from taskfactory.leaderboard import build_leaderboard
    cfg = dataclasses.replace(load_config(), root=tmp_path)
    vdir = cfg.path("validation_dir")
    (vdir / "agents").mkdir(parents=True)
    tasks = [f"t{i}" for i in range(6)]
    results = [
        _agent_result("strong", {t: [1.0, 1.0, 1.0] for t in tasks}, cost=2.0),
        _agent_result("cheap-strong", {t: [1.0, 1.0, 1.0] for t in tasks}, cost=0.5),
        _agent_result("weak", {t: [0.0, 0.0, 0.5] for t in tasks}),
        _agent_result("baseline-nop", {t: [0.0] for t in tasks}, baseline="floor"),
        _agent_result("baseline-oracle", {t: [1.0] for t in tasks}, baseline="ceiling"),
    ]
    for r in results:
        (vdir / "agents" / f"{r['agent']['name']}.json").write_text(json.dumps(r))
    b = build_leaderboard(cfg, skipped={"codex": "missing credentials: OPENAI_API_KEY"})
    order = [r["agent"] for r in b["rows"]]
    assert order[:3] == ["cheap-strong", "strong", "weak"]           # tie on reward -> cheaper first
    assert [r["tier"] for r in b["rows"][:3]] == [1, 1, 2]
    assert b["calibration"] == {"nop_scores_zero": True, "oracle_scores_one": True}
    assert b["task_difficulty"]["t0"]["agents_solving"] == 2
    assert b["enough_tasks_to_rank"] is False
    strong = b["rows"][1]
    assert strong["requirements_met"] == 1.0 and strong["maintainability_when_solved"] == 0.9
    assert strong["pass_hat_k"] == 1.0 and strong["cost_usd_per_success"] == 2.0
    md = (vdir / "LEADERBOARD.md").read_text()
    assert "| 1 | 1 | `cheap-strong`" in md and "missing credentials" in md and "(ceiling)" in md


# ------------------------------------------------------------ difficulty calibration

def test_difficulty_labels_from_probes():
    from taskfactory.build import difficulty_label
    assert difficulty_label(1.0, None) == "easy"
    assert difficulty_label(0.5, 1.0) == "medium"
    assert difficulty_label(0.0, 0.75) == "hard"


def _harden_setup(monkeypatch, weak_rewards, rebuild_ok=True):
    import taskfactory.build as b
    from taskfactory.schemas import Behaviour, Idea, Spec
    spec = Spec(title="t", instruction_markdown="# old", behaviours=[Behaviour(id="B1", description="d")],
                edge_cases=[], files_to_modify=["src/click/core.py"])
    idea = Idea(id="x", title="t", kind="other", summary="s", motivation="m", api_sketch="a",
                primary_module="src/click/core.py", new_public_names=[], is_bug_fix=False, complexity=3)
    r = b.BuildResult(idea=idea, spec=spec, patch="OLD", test_code="OLDTESTS", validation=object())
    probes = iter(weak_rewards)

    def probe(cfg, llm, r_, idea_, which):
        return {"reward": next(probes) if which == "weak" else 1.0, "patch": "WEAKPATCH"}

    def rebuild(cfg, llm, r_, idea_, tag=""):
        if not rebuild_ok:
            raise RuntimeError("validation still failing")
        r_.patch, r_.test_code = "NEW", "NEWTESTS"
        r_.validation = type("V", (), {"fail_to_pass": ["a", "b"]})()

    class FakeLLM:
        def structured(self, **kw):
            assert "WEAKPATCH" in kw["user"]                # the hardener sees what was too easy
            return spec.model_copy(update={"instruction_markdown": "# harder"})

    class Cfg:
        raw = {"difficulty": {"harden_rounds": 2, "new_requirements": 3}}
        main_model, critic_model, main_effort = "strong", "weak", "high"

    monkeypatch.setattr(b, "_probe", probe)
    monkeypatch.setattr(b, "_implement_and_validate", rebuild)
    monkeypatch.setattr(b, "review_spec", lambda cfg, llm, s, src, att, label="": s)
    monkeypatch.setattr(b, "_source_for", lambda *a: "")
    return b, r, idea, Cfg(), FakeLLM()


def test_harden_rebuilds_easy_task_until_weak_model_fails(monkeypatch):
    b, r, idea, cfg, llm = _harden_setup(monkeypatch, [1.0, 0.5])
    b.harden(cfg, llm, r, idea, allow_easy=False)
    assert r.patch == "NEW" and r.spec.instruction_markdown == "# harder"
    assert r.difficulty == "medium"                          # weak 0.5, strong 1.0


def test_harden_keeps_previous_task_when_rebuild_fails(monkeypatch):
    b, r, idea, cfg, llm = _harden_setup(monkeypatch, [1.0], rebuild_ok=False)
    b.harden(cfg, llm, r, idea, allow_easy=False)
    assert r.patch == "OLD" and r.spec.instruction_markdown == "# old"
    assert r.difficulty == "easy"
    assert any(a.get("kept") == "previous valid version" for a in r.attempts)


def test_harden_leaves_easy_task_when_quota_allows(monkeypatch):
    b, r, idea, cfg, llm = _harden_setup(monkeypatch, [1.0])
    b.harden(cfg, llm, r, idea, allow_easy=True)
    assert r.patch == "OLD" and r.difficulty == "easy"


def test_leaderboard_fairness_difficulty_and_generator_bias(tmp_path):
    import dataclasses
    import json
    from taskfactory.config import load_config
    from taskfactory.leaderboard import build_leaderboard, model_family
    assert model_family("anthropic/claude-haiku-5-5") == "claude"
    assert model_family(None, "claude-code") == "claude"
    assert model_family("openai/gpt-x", "codex") == "gpt" and model_family("my_agents.x:Y") is None

    cfg = dataclasses.replace(load_config(), root=tmp_path)
    levels = {"e1": "easy", "m1": "medium", "h1": "hard", "h2": "hard"}
    for t, lv in levels.items():
        d = cfg.tasks_dir / t
        d.mkdir(parents=True)
        (d / "task.toml").write_text(f'[metadata]\ndifficulty = "{lv}"\n')
    vdir = cfg.path("validation_dir")
    (vdir / "agents").mkdir(parents=True)
    cond = {"tasks_sha": "abc", "harbor": "0.25.0", "attempts": 3, "budgets": "{}"}
    strong = _agent_result("strong", {"e1": [1.0] * 3, "m1": [1.0] * 3, "h1": [1.0] * 3, "h2": [0.5] * 3})
    weak = _agent_result("weak", {"e1": [1.0] * 3, "m1": [0.5] * 3, "h1": [0.0] * 3, "h2": [0.5] * 3})
    stale = _agent_result("stale", {"e1": [1.0] * 3, "m1": [1.0] * 3, "h1": [1.0] * 3, "h2": [1.0] * 3})
    unequal = _agent_result("unequal", {t: [1.0] * 9 for t in levels})
    strong["agent"]["model"], weak["agent"]["model"] = "anthropic/claude-opus-5-5", "openai/gpt-x"
    strong["conditions"] = weak["conditions"] = cond
    stale["conditions"] = {**cond, "tasks_sha": "old"}
    unequal["conditions"] = {**cond, "attempts": 9}
    for r in (strong, weak, stale, unequal):
        (vdir / "agents" / f"{r['agent']['name']}.json").write_text(json.dumps(r))
    b = build_leaderboard(cfg, current={"tasks_sha": "abc", "harbor": "0.25.0"})
    ranked = [r["agent"] for r in b["rows"] if r.get("rank")]
    assert ranked == ["strong", "weak"]                              # stale and unequal are not ranked
    reasons = {r["agent"]: r.get("not_comparable_reason") for r in b["rows"] if r.get("comparable") is False}
    assert reasons == {"stale": "ran on different task files", "unequal": "different attempts or budgets (9)"}
    w = next(r for r in b["rows"] if r["agent"] == "weak")
    assert w["per_difficulty_mean_reward"] == {"easy": 1.0, "medium": 0.5, "hard": 0.25}
    assert b["task_difficulty"]["e1"]["discriminates"] is False      # both solve the easy task
    assert b["task_difficulty"]["h1"]["discriminates"] is True
    gb = b["generator_bias"]
    assert gb["generator_family"] == "claude" and gb["mean_reward_gap"] == round(0.875 - 0.5, 3)
    md = (vdir / "LEADERBOARD.md").read_text()
    for text in ("Fairness contract", "## By difficulty", "Generator bias check", "Not comparable",
                 "no ranking information"):
        assert text in md, text


def test_tooling_failures_do_not_make_a_task_look_hard():
    from taskfactory.build import difficulty_from_probes
    applied_fail = {"reward": 0.0, "error": "edits never applied: edit 5: search text occurs 0 times"}
    assert difficulty_from_probes({"reward": 0.9375}, applied_fail) == ("medium", True)    # was "hard"
    assert difficulty_from_probes({"reward": 0.5}, {"reward": 0.25}) == ("hard", False)    # real evidence
    assert difficulty_from_probes({"reward": 1.0}, None) == ("easy", False)
    assert difficulty_from_probes({"reward": 0.0, "error": "model error: timeout"}, {"reward": 1.0}) == ("medium", False)


def test_saved_builds_are_relabelled_with_the_current_rule():
    from taskfactory.pipeline import _label_from_log
    blog = {"difficulty": "hard", "attempts": [
        {"step": "probe-weak", "reward": 0.9375, "error": None},
        {"step": "probe-strong", "reward": 0.0, "error": "edits never applied: edit 5"}]}
    assert _label_from_log(blog) == "medium"


def test_k_attempt_probe_uses_majority_and_ignores_tooling_failures(monkeypatch):
    import taskfactory.evaluate as ev
    from taskfactory.build import difficulty_from_probes

    def run(results):
        it = iter(results)
        monkeypatch.setattr(ev, "blind_solve", lambda *a, **k: next(it))
        return ev.blind_solve_k(None, None, {}, "m", "high", "weak", k=len(results))

    lucky = run([{"reward": 1.0, "patch": "P"}, {"reward": 0.5}, {"reward": 0.25}])
    assert lucky["solved"] is False and lucky["solve_rate"] == round(1 / 3, 3)   # one lucky sample is not enough
    assert lucky["patch"] == "P"
    steady = run([{"reward": 1.0}, {"reward": 1.0}, {"reward": 0.5}])
    assert steady["solved"] is True and steady["reward"] == round(2.5 / 3, 4)
    broken = run([{"reward": 0.0, "error": "edits never applied: x"}, {"reward": 1.0}, {"reward": None,
                  "error": "model error: timeout"}])
    assert broken["conclusive"] == 1 and broken["solved"] is True                 # only graded attempts count
    none = run([{"reward": 0.0, "error": "edits never applied: x"}] * 3)
    assert none["conclusive"] == 0 and none["solved"] is None
    assert difficulty_from_probes(lucky, steady) == ("medium", False)
    assert difficulty_from_probes(steady, None) == ("easy", False)
    assert difficulty_from_probes(lucky, none) == ("medium", True)
    assert difficulty_from_probes(lucky, lucky) == ("hard", False)


def test_independent_attempts_get_distinct_prompts(monkeypatch):
    import taskfactory.evaluate as ev
    prompts_seen = []

    class FakeLLM:
        def structured(self, **kw):
            prompts_seen.append(kw["user"])
            raise ev.LLMError("stop")

    monkeypatch.setattr(ev, "read_source", lambda *a, **k: "SRC")
    monkeypatch.setattr(ev, "_solver_files", lambda *a: [])
    for i in range(3):
        ev.blind_solve(None, FakeLLM(), {"instruction": "do X"}, "m", "high", "weak", sample=i)
    assert len(set(prompts_seen)) == 3                       # three separate cache entries
    assert "Independent attempt" not in prompts_seen[0]      # attempt 1 = the original prompt


# ------------------------------------------------------------ public release hardening

def _bundle(name="demo-task"):
    from taskfactory.package import TaskBundle
    return TaskBundle(name=name, title="Demo", kind="other", instruction="# Demo\n\nDo the thing.\n",
                      patch="diff --git a/x b/x\n", feature_test="def test_a():\n    assert True\n",
                      fail_to_pass=["tests/test_feature.py::test_a"], pass_to_pass=["tests/test_basic.py::test_x"])


def test_canary_is_stamped_and_stripped_exactly_like_harbor(tmp_path):
    import tomllib
    from harbor.models.task.task import strip_canary as harbor_strip
    from taskfactory.config import load_config
    from taskfactory.package import check_package, strip_canary, write_task
    cfg = load_config()
    guid = cfg.raw["release"]["canary_guid"]
    d = write_task(cfg, _bundle(), out_root=tmp_path)
    instr = (d / "instruction.md").read_text()
    assert guid in instr.splitlines()[0]
    assert harbor_strip(instr) == strip_canary(instr) == "# Demo\n\nDo the thing.\n"   # agents never see it
    assert guid in (d / "tests/test_feature.py").read_text().splitlines()[0]
    meta = tomllib.loads((d / "task.toml").read_text())
    assert meta["metadata"]["canary_guid"] == guid and meta["metadata"]["split"] == "public"
    env = meta["environment"]
    assert (env["cpus"], env["memory_mb"], env["storage_mb"]) == (2, 4096, 10240)   # same compute for all
    assert not [p for p in check_package(cfg, d) if "canary" in p]
    (d / "instruction.md").write_text("# Demo\n")                                     # canary removed
    assert "instruction.md does not start with the canary line" in check_package(cfg, d)


def test_release_withholds_hidden_tasks(tmp_path):
    import dataclasses
    import json
    from taskfactory.config import load_config
    from taskfactory.package import write_task
    from taskfactory.release import build_release
    base = load_config()
    raw = json.loads(json.dumps(base.raw))
    raw["release"]["hidden_tasks"] = ["secret-task"]
    raw["paths"]["tasks_dir"] = str(tmp_path / "tasks")
    cfg = dataclasses.replace(base, raw=raw)
    for n in ("open-task", "secret-task"):
        write_task(cfg, _bundle(n))
    out = build_release(cfg, out_root=tmp_path / "release")
    m = json.loads((out / "MANIFEST.json").read_text())
    assert (m["public_tasks"], m["hidden_tasks"]) == (1, 1)
    assert (out / "tasks/open-task").is_dir() and not (out / "tasks/secret-task").exists()
    assert all(t["harbor_checksum"] for t in m["tasks"])          # hidden tasks are still pinned


def test_submission_verification_regrades_instead_of_trusting(tmp_path):
    import dataclasses
    import json
    from taskfactory.config import load_config
    from taskfactory.package import write_task
    from taskfactory.verify import harbor_task_checksum, verify_job
    base = load_config()
    raw = json.loads(json.dumps(base.raw))
    raw["paths"]["tasks_dir"] = str(tmp_path / "tasks")
    cfg = dataclasses.replace(base, raw=raw)
    task = write_task(cfg, _bundle("demo-task"))
    good = harbor_task_checksum(task)

    def trial(name, reward, patch="PATCH", checksum=good, task_name="demo-task"):
        t = tmp_path / "job" / f"{task_name}__{name}"
        (t / "verifier").mkdir(parents=True)
        (t / "result.json").write_text(json.dumps({"trial_name": t.name, "task_checksum": checksum}))
        if reward is not None:
            (t / "verifier/reward.txt").write_text(str(reward))
        if patch is not None:
            (t / "artifacts/logs/artifacts").mkdir(parents=True)
            (t / "artifacts/logs/artifacts/agent.patch").write_text(patch)

    trial("honest", 1.0, patch="GOOD")
    trial("inflated", 1.0, patch="BAD")                 # reward.txt edited after the fact
    trial("modified", 1.0, checksum="deadbeef")         # ran on an altered task
    trial("nopatch", 1.0, patch=None)
    trial("other", 1.0, task_name="not-our-task")
    res = verify_job(cfg, tmp_path / "job",
                     regrade=lambda d, p: {"reward": 1.0 if p == "GOOD" else 0.0, "tampering": []})
    verdicts = {r["trial"].split("__")[1]: r["verdict"] for r in res["rows"]}
    assert verdicts == {"honest": "verified", "inflated": "reward_mismatch", "modified": "task_modified",
                        "nopatch": "missing_patch", "other": "unknown_task"}
    assert res["verified"] is False


def test_edit_hint_shows_closest_real_lines(tmp_path):
    from taskfactory.patching import EditError, apply_edits
    from taskfactory.schemas import Edit
    f = tmp_path / "m.py"
    f.write_text("class C:\n    def __init__(self, show_default):\n        self.show_default = show_default\n")
    bad = [Edit(path="m.py", search="        self.show_default: bool | None = show_default\n", replace="x\n")]
    with pytest.raises(EditError) as plain:
        apply_edits(tmp_path, bad)
    assert "closest" not in str(plain.value)          # default: original feedback (keeps replay exact)
    with pytest.raises(EditError) as hinted:
        apply_edits(tmp_path, bad, hints=True)
    assert "line 3" in str(hinted.value) and "self.show_default = show_default" in str(hinted.value)


def test_mutation_skips_docstrings():
    from taskfactory.mutate import candidates, docstring_lines
    src = 'def f(a, b):\n    """Return a or b.\n\n    Not in any case.\n    """\n    return a or b\n'
    skip = docstring_lines(src)
    assert skip == {2, 3, 4, 5}
    patch = "+++ b/m.py\n@@ -0,0 +1,6 @@\n" + "".join("+" + l + "\n" for l in src.splitlines())
    lines = {m.line for m in candidates(patch, {"m.py": skip})}
    assert lines == {6}                       # only the real code line is mutated


def test_usage_limit_wait_parses_reset_time():
    import datetime as dt
    from taskfactory.llm import usage_limit_wait
    now = dt.datetime(2026, 12, 6, 2, 55).timestamp()
    msg = "claude CLI error: success You've hit your 5-hour limit · resets 3:40am (Asia/Calcutta)"
    assert usage_limit_wait(msg, now) == 45 * 60 + 120
    assert usage_limit_wait("You've hit your limit · resets 5pm", dt.datetime(2026, 12, 6, 13, 0).timestamp()) == 4 * 3600 + 120
    assert usage_limit_wait("hit your limit · resets 1pm", now) == 6 * 3600      # capped
    late = dt.datetime(2026, 12, 6, 23, 0).timestamp()      # reset time already passed today -> tomorrow
    assert usage_limit_wait("hit your 5-hour limit · resets 3:40am", late) == (4 * 60 + 40) * 60 + 120
    assert usage_limit_wait("claude CLI timed out after 30 minutes", now) is None


def _target_setup(monkeypatch, outcomes, rebuild_ok=True):
    """outcomes: list of (weak_reward, strong_reward) per measurement round."""
    b, r, idea, cfg, llm = _harden_setup(monkeypatch, [], rebuild_ok)
    rounds = iter(outcomes)
    state = {}
    seen_hints = []

    def probe(cfg_, llm_, r_, idea_, which, hints=False):
        seen_hints.append(hints)
        if which == "weak":
            state["cur"] = next(rounds)
            w = state["cur"][0]
            return {"reward": w, "patch": "WEAKPATCH"}
        return {"reward": state["cur"][1], "patch": "WEAKPATCH STRONGPATCH"}

    monkeypatch.setattr(b, "_probe", probe)
    cfg.raw = {"difficulty": {"harden_rounds_target": 3, "new_requirements": 3}}
    return b, r, idea, cfg, llm, seen_hints


def test_harden_to_hard_pushes_past_the_strong_model(monkeypatch):
    # easy -> medium -> hard: hardened twice, using the passing patch each time
    b, r, idea, cfg, llm, hints = _target_setup(monkeypatch, [(1.0, None), (0.5, 1.0), (0.5, 0.5)])
    b.harden_to(cfg, llm, r, idea, "hard")
    assert r.difficulty == "hard" and r.patch == "NEW"
    assert sum(1 for a in r.attempts if a["step"].startswith("harden-") and a["ok"]) == 2
    assert all(hints)                                  # probes get the same edit feedback as the evaluation


def test_harden_to_stops_at_goal_and_keeps_easy_targets(monkeypatch):
    b, r, idea, cfg, llm, _ = _target_setup(monkeypatch, [(0.5, 1.0)])
    b.harden_to(cfg, llm, r, idea, "medium")             # already medium: no rebuild
    assert r.difficulty == "medium" and r.patch == "OLD"
    b, r, idea, cfg, llm, _ = _target_setup(monkeypatch, [(1.0, None)])
    b.harden_to(cfg, llm, r, idea, "easy")
    assert r.difficulty == "easy" and r.patch == "OLD"


def test_harden_to_label_is_measured_not_assumed(monkeypatch):
    # the strong model keeps solving it: after the round limit it is labelled medium, not hard
    b, r, idea, cfg, llm, _ = _target_setup(monkeypatch, [(0.5, 1.0)] * 4)
    b.harden_to(cfg, llm, r, idea, "hard")
    assert r.difficulty == "medium"
    b, r, idea, cfg, llm, _ = _target_setup(monkeypatch, [(1.0, None)], rebuild_ok=False)
    b.harden_to(cfg, llm, r, idea, "hard")               # failed rebuild keeps the valid task
    assert r.patch == "OLD" and r.difficulty == "easy"


def test_choose_goal_and_run_chain(tmp_path):
    import json
    from taskfactory.pipeline import choose_goal, find_build, run_chain
    t = {"easy": 3, "medium": 4, "hard": 5}
    assert choose_goal({"easy": 3, "medium": 2}, t) == "hard"
    assert choose_goal({"easy": 3, "medium": 2, "hard": 5}, t) == "medium"
    assert choose_goal({"easy": 1, "medium": 4, "hard": 5}, t) == "easy"
    runs = tmp_path / "runs"
    for name, tasks in (("run6", ["a", "b"]), ("run7", ["c"])):
        for task in tasks:
            (runs / name / "builds" / task).mkdir(parents=True)
            (runs / name / "builds" / task / "build_log.json").write_text("{}")
        (runs / name / "built.json").write_text(json.dumps([{"name": x} for x in tasks]))
    (runs / "run7" / "base_runs.json").write_text('["run6"]')
    assert [p.name for p in run_chain(runs / "run7")] == ["run6", "run7"]
    assert find_build(runs / "run7", "a") == runs / "run6" / "builds" / "a"
    assert find_build(runs / "run7", "c") == runs / "run7" / "builds" / "c"
    assert find_build(runs / "run7", "zzz") is None


def _fair_task(tmp_path):
    import json
    t = tmp_path / "task"
    (t / "tests").mkdir(parents=True)
    (t / "instruction.md").write_text("<!-- canary GUID x -->\n# Title\n1. Print `Error: bad  value given.` on bad input.\n")
    (t / "tests" / "test_feature.py").write_text(
        "def test_stated():\n    assert 'Error: bad value given.' in out()\n\n"
        "def test_hidden():\n    assert 'Secret behaviour never stated' == out()\n")
    (t / "tests" / "requirements.json").write_text(json.dumps({
        "behaviours": [{"id": "B1", "description": "bad input message"}],
        "tests": {"test_feature.py::test_stated": ["B1"], "test_feature.py::test_hidden": []}}))
    return t


def test_traceability_flags_failures_outside_the_instruction(tmp_path):
    from taskfactory.fairness_check import check
    t = _fair_task(tmp_path)
    att = lambda reward, failed, ok=True: {"reward": reward, "conclusive": ok, "failed_tests": failed}
    ev = {"blind_solve": {"strong": {"attempt_details": [
        att(0.5, ["test_feature.py::test_stated"]),
        att(0.5, ["test_feature.py::test_hidden"]),
        att(0.0, ["test_feature.py::test_hidden"], ok=False),     # edits never applied: ignored
        att(1.0, [])]}}}
    r = check(t, ev)
    assert r["failing_attempts_checked"] == 2
    assert r["untraced"] == ["test_feature.py::test_hidden"] and not r["traceable"]
    # the stated message is found despite whitespace differences; the hidden one is not
    assert r["literals_not_in_instruction"] == {"test_feature.py::test_hidden": ["Secret behaviour never stated"]}
    ok = check(t, {"blind_solve": {"strong": {"attempt_details": [att(0.5, ["test_feature.py::test_stated"])]}}})
    assert ok["traceable"] and ok["literals_not_in_instruction"] == {}


def test_release_quarantines_untraceable_tasks_and_records_environment(tmp_path):
    import dataclasses
    import json
    from taskfactory.config import load_config
    from taskfactory.package import write_task
    from taskfactory.release import build_release
    base = load_config()
    raw = json.loads(json.dumps(base.raw))
    raw["paths"]["tasks_dir"] = str(tmp_path / "tasks")
    raw["paths"]["validation_dir"] = str(tmp_path / "validation")
    cfg = dataclasses.replace(base, raw=raw)
    for n, traceable in (("fair-task", True), ("unfair-task", False)):
        write_task(cfg, _bundle(n))
        (tmp_path / "validation" / n).mkdir(parents=True)
        (tmp_path / "validation" / n / "evaluation.json").write_text(
            json.dumps({"traceability": {"traceable": traceable, "untraced": [] if traceable else ["t"]}}))
    out = build_release(cfg, out_root=tmp_path / "release")
    m = json.loads((out / "MANIFEST.json").read_text())
    assert (m["public_tasks"], m["quarantined_tasks"]) == (1, 1)
    assert not (out / "tasks/unfair-task").exists() and (out / "tasks/fair-task").is_dir()
    env = m["environment"]
    assert env["python_packages"] and all("==" in p for p in env["python_packages"])
    assert len(env["dockerfile_sha256"]) == 64 and env["image_tag"]


def test_review_kit_and_recorded_verdicts(tmp_path):
    import dataclasses
    import json
    from taskfactory.config import load_config
    from taskfactory.package import write_task
    from taskfactory.review_kit import build_review_kit, review_status
    base = load_config()
    raw = json.loads(json.dumps(base.raw))
    raw["paths"]["tasks_dir"] = str(tmp_path / "tasks")
    raw["paths"]["validation_dir"] = str(tmp_path / "validation")
    cfg = dataclasses.replace(base, raw=raw, root=tmp_path)
    (tmp_path / "docs").mkdir()
    write_task(cfg, _bundle("demo-task"))
    kit = build_review_kit(cfg).read_text()
    assert "`demo-task`" in kit and kit.count("- [ ]") == 5
    assert review_status(cfg) == {}
    (tmp_path / "validation").mkdir()
    (tmp_path / "validation" / "human_review.json").write_text(json.dumps({"demo-task": {
        "reviewer": "r", "date": "2026-12-06", "clear": True, "stated": True, "strings": True,
        "realistic": True, "reference": False, "notes": "patch too long"}}))
    st = review_status(cfg)["demo-task"]
    assert st["passed"] is False and st["checks"]["reference"] is False


def test_results_block_replaces_placeholder_then_itself(tmp_path):
    from taskfactory.report import _block
    f = tmp_path / "README.md"
    f.write_text("intro\n**Results:** JUDGE_RESULTS\nend\n")
    _block(f, "results", "JUDGE_RESULTS", "5 tasks")
    _block(f, "results", "JUDGE_RESULTS", "12 tasks")          # re-run: the old block is replaced
    t = f.read_text()
    assert "12 tasks" in t and "5 tasks" not in t and "JUDGE_RESULTS" not in t
    assert t.startswith("intro\n") and t.endswith("end\n") and t.count(":start") == 1
