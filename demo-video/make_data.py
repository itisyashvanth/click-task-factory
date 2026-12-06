"""Collect the numbers the demo video shows from the factory's own evidence files.

Run before rendering: python3 demo-video/make_data.py
Every figure on screen comes from validation/summary.json, validation/grader_audit.json
or the latest extend run's built.json, never typed by hand.
"""
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
s = json.loads((ROOT / "validation/summary.json").read_text())
tasks = s["tasks"]

labels = {}
for t in tasks:
    lab = t.get("difficulty_label") or (t.get("difficulty_measured") or "").split(" ")[0]
    if lab:
        labels[t["task"]] = lab
# Tasks built by `extend` but not validated yet still count with their measured label.
EXTEND = ROOT / "work/runs/run7/built.json"
built = json.loads(EXTEND.read_text()) if EXTEND.exists() else []
for b in built:
    labels.setdefault(b["name"], b["difficulty"])

kill = [t["mutation"]["kill_rate"] for t in tasks if t.get("mutation")]
audit = json.loads((ROOT / "validation/grader_audit.json").read_text())
hard = [n for n, l in labels.items() if l == "hard"]

data = {
    "repo": "pallets/click",
    "release": s.get("base_tag", "8.5.1"),
    "commit": s["base_commit"][:7],
    "existing_tests": tasks[0]["pass_to_pass"],
    "tasks_total": len(labels),
    "ladder": {k: Counter(labels.values()).get(k, 0) for k in ("easy", "medium", "hard")},
    "mutation_min": round(min(kill) * 100),
    "mutation_max": round(max(kill) * 100),
    "audit_checks": next(iter(audit.values())).split("/")[1],
    "audit_all_pass": all(v.split("/")[0] == v.split("/")[1] for v in audit.values()),
    "example_task": hard[0] if hard else tasks[0]["task"],
    "example_f2p": next((b["f2p"] for b in built if hard and b["name"] == hard[0]),
                        tasks[0]["fail_to_pass"]),
    "rejected_example": "command-aliases",
    "github": "github.com/itisyashvanth/click-task-factory",
}
# The task shown up close: its real instruction and hidden test names.
name = data["example_task"]
pkg = ROOT / "tasks/click-8.5.1" / name
bld = ROOT / "work/runs/run7/builds" / name
if (pkg / "instruction.md").exists():
    instr, tests = (pkg / "instruction.md").read_text(), (pkg / "tests/test_feature.py").read_text()
else:
    instr = json.loads((bld / "spec.json").read_text())["instruction_markdown"]
    tests = (bld / "test_feature.py").read_text()
lines = instr.splitlines()
title = next(l[2:] for l in lines if l.startswith("# "))
paras = [p.strip() for p in "\n".join(lines).split("\n\n") if p.strip() and not p.startswith("#")]
data["example_title"] = title
data["example_excerpt"] = paras[:2]
data["example_tests"] = [l[4:l.index("(")] for l in tests.splitlines() if l.startswith("def test_")]
label = labels.get(name, "")
data["example_label"] = label
data["label_line"] = {
    "hard": "In blind attempts, even the strong model couldn't solve it reliably. So it's measured as hard.",
    "medium": "Only the strong model solved it in blind attempts, so it's measured as medium.",
    "easy": "Both models solved it in blind attempts, so it's measured as easy.",
}.get(label, "Its difficulty is measured by blind attempts.")
validated_all = all(n in {t["task"] for t in tasks} for n in labels)
data["tasks_phrase"] = f"{len(labels)} tasks" + ("" if validated_all else " so far")
lb = json.loads((ROOT / "validation/leaderboard.json").read_text())
base = {r["baseline"]: r for r in lb["rows"] if r.get("baseline")}
data["board"] = {
    "ceiling": {"agent": base["ceiling"]["agent"], "mean": base["ceiling"]["mean_reward"], "ci": base["ceiling"]["mean_reward_ci95"]},
    "floor": {"agent": base["floor"]["agent"], "mean": base["floor"]["mean_reward"], "ci": base["floor"]["mean_reward_ci95"]},
    "real_agents": sum(1 for r in lb["rows"] if not r.get("baseline")),
}
out = Path(__file__).parent / "src/data.json"
out.parent.mkdir(exist_ok=True)
out.write_text(json.dumps(data, indent=2) + "\n")
print(json.dumps(data, indent=2))
