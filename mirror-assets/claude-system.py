#!/usr/bin/env python3
"""Redo the Claude-System fork edits on a fresh upstream base.

Each sync branches from an upstream commit and runs this script. It makes the
edits below, checks the result, and with --commit makes one commit per edit.

1. Remove `disable-model-invocation: true` from every SKILL.md, so Claude can
   start every skill (Claude-System record 0020).
2. Run codex-policy.py, which then deletes every agents/openai.yaml it wrote,
   so Codex can also start every skill.
3. Write .claude-plugin/plugin.json listing every skill.
4. Delete the root plugin.json, so APM reads the Claude manifest.
5. Replace each link that leaves a skill folder: a link to another skill
   becomes its text, any other file becomes an upstream URL at BASE. APM then
   installs every file unchanged.
6. Remove the PR, question and "stop only for" lines from poteto-mode's
   worker.md, so the user's own rules for those hold. Also remove the
   evidence line, which links "from the body" of the PR the removed lines
   described.
7. Make poteto-mode pause for outbound sends, so the user's confirm rule
   holds. Make poteto-agent inherit its model and find poteto-mode where APM
   installs it, instead of naming a Cursor model and folder.

Usage, from the repo root, on a branch made from the upstream commit:
    git show <previous fork tag>:mirror-assets/claude-system.py > /tmp/cs.py
    python3 /tmp/cs.py <upstream sha> --commit
Without --commit it edits the tree and commits nothing.
"""

import json
import os
import pathlib
import re
import subprocess
import sys

FLAG = "disable-model-invocation: true"
UPSTREAM = "https://github.com/backnotprop/pstack/blob"
LINK = re.compile(r"\[([^\]]*)\]\(([^)\s]+)\)")
WORKER = pathlib.Path("skills/poteto-mode/worker.md")
WORKER_DROP = (
    "- Never call a tool that shows a person a question.",
    "- Open every PR ready for review",
    "- PR title:",
    "- PR body:",
    "- Put evidence logs, run histories and long tables in a file or a PR comment",
)

MODE = pathlib.Path("skills/poteto-mode/SKILL.md")
AGENT = pathlib.Path("agents/poteto-agent.md")
REPLACE = (
    (MODE, "Reversible work and external actions (team chat, ticket updates, kicking off evals) proceed without asking.",
     "Reversible local work, such as running evals, proceeds without asking."),
    (MODE, "**Always pause** for irreversible writes: force-push to shared branches, deploys, data deletion, customer messages.",
     "**Always pause** for outbound sends (team chat, ticket updates, email, pull requests, publishing, customer messages) "
     "and irreversible writes (force-push to shared branches, deploys, data deletion), unless the user asked for that exact action."),
    (MODE, '"be fully autonomous" → keep going.',
     '"be fully autonomous" → keep going on everything else. These words approve nothing under **Always pause**.'),
    (MODE, "so omit `model` and spawn a general-purpose subagent (`generalPurpose` in Cursor), because `poteto-agent` defaults to Opus 5.5.",
     "so omit `model`."),
    (AGENT, "is_background: true\nmodel: claude-opus-5-5-xhigh-fast\n", ""),
    (AGENT, "With no path, before any other work, search `~/.cursor/plugins/` for a file whose path ends in `skills/poteto-mode/SKILL.md`. "
     "If more than one file matches, use the copy whose `.cursor-plugin/plugin.json` has the highest `version`. "
     "Your skill catalog hides this skill, so a missing catalog entry does not mean pstack is absent. "
     "If no such file exists, stop and tell your parent.",
     "With no path, read `~/.claude/skills/poteto-mode/SKILL.md`, or `~/.agents/skills/poteto-mode/SKILL.md` in Codex. "
     "If it does not exist, stop and tell your parent."),
)


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def skill_files() -> list[pathlib.Path]:
    return [pathlib.Path(p) for p in git("ls-files", "skills", "automations").splitlines()]


def remove_flag() -> None:
    for path in skill_files():
        if path.name == "SKILL.md":
            text = path.read_text()
            new = "".join(l for l in text.splitlines(True) if l.rstrip("\n") != FLAG)
            if new != text:
                path.write_text(new)


def codex_policy() -> None:
    subprocess.run([sys.executable, "mirror-assets/codex-policy.py"], check=True)


def write_manifest() -> None:
    version = json.loads(pathlib.Path("plugin.json").read_text())["version"]
    skills = sorted(p.parent.name for p in pathlib.Path("skills").glob("*/SKILL.md"))
    manifest = {
        "name": "pstack",
        "version": version,
        "description": "pstack skills by Lauren Tan, for Claude Code",
        "license": "MIT",
        "skills": [f"./skills/{s}" for s in skills],
    }
    out = pathlib.Path(".claude-plugin/plugin.json")
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(manifest, indent=2) + "\n")


def remove_root_manifest() -> None:
    git("rm", "-q", "plugin.json")


def skill_root(path: pathlib.Path) -> pathlib.Path | None:
    for parent in path.parents:
        if (parent / "SKILL.md").exists():
            return parent
    return None


def outward(path: pathlib.Path, target: str) -> str | None:
    """Return the repo path a link points to if it leaves the skill folder."""
    if re.match(r"^[a-z][a-z0-9+.-]*:", target) or target.startswith(("#", "/")):
        return None
    root = skill_root(path)
    if root is None:
        return None
    resolved = os.path.normpath(os.path.join(path.parent, target.split("#")[0]))
    if resolved == str(root) or resolved.startswith(str(root) + os.sep):
        return None
    return resolved


def rewrite_links(base: str, change: bool) -> list[str]:
    left = []
    for path in skill_files():
        if path.suffix != ".md":
            continue
        text = path.read_text()

        def fix(m: re.Match) -> str:
            label, target = m.group(1), m.group(2)
            resolved = outward(path, target)
            if resolved is None:
                return m.group(0)
            left.append(f"{path}: {m.group(0)}")
            if (pathlib.Path(resolved).name == "SKILL.md"
                    and (m.start() == 0 or text[m.start() - 1] != "!")):
                return label
            anchor = "#" + target.split("#", 1)[1] if "#" in target else ""
            return f"[{label}]({UPSTREAM}/{base}/{resolved}{anchor})"

        new = LINK.sub(fix, text)
        if change and new != text:
            path.write_text(new)
    return left


def edit_worker() -> None:
    lines = WORKER.read_text().splitlines(True)
    for prefix in WORKER_DROP:
        hits = [l for l in lines if l.startswith(prefix)]
        if len(hits) != 1:
            sys.exit(f"worker.md: expected one line starting {prefix!r}, found {len(hits)}")
    WORKER.write_text("".join(l for l in lines if not l.startswith(WORKER_DROP)))


def edit_texts() -> None:
    for path, old, new in REPLACE:
        text = path.read_text()
        if text.count(old) != 1:
            sys.exit(f"{path}: expected once, found {text.count(old)}: {old[:60]!r}")
        path.write_text(text.replace(old, new))


STEPS = [
    (remove_flag, "remove disable-model-invocation so Claude can start every skill (Claude-System record 0020)"),
    (codex_policy, "remove the Codex explicit-only agents/openai.yaml files, since no skill keeps the flag"),
    (write_manifest, "add a Claude plugin manifest listing every skill"),
    (remove_root_manifest, "remove the root agent-plugins manifest, so APM reads the Claude manifest"),
    (None, "replace links that leave a skill folder with skill names or upstream URLs, so APM installs every file unchanged"),
    (edit_worker, "remove the PR, question, stop-only-for and PR-evidence lines from poteto-mode worker.md, so the user's rules hold"),
    (edit_texts, "change poteto-mode to pause for outbound sends and poteto-agent to inherit its model and find the installed skill"),
]


def check(base: str) -> list[str]:
    problems = []
    for path in skill_files():
        if path.name == "SKILL.md" and path.exists():
            if any(l.strip() == FLAG for l in path.read_text().splitlines()):
                problems.append(f"flag left: {path}")
        if path.name == "openai.yaml" and path.exists():
            problems.append(f"openai.yaml left: {path}")
    problems += [f"outward link left: {l}" for l in rewrite_links(base, change=False)]
    text = WORKER.read_text()
    problems += [f"worker.md line left: {p}" for p in WORKER_DROP if p in text]
    problems += [f"{p}: old text left: {old[:60]!r}" for p, old, _ in REPLACE if old in p.read_text()]
    if pathlib.Path("plugin.json").exists():
        problems.append("root plugin.json left")
    listed = json.loads(pathlib.Path(".claude-plugin/plugin.json").read_text())["skills"]
    have = sorted(f"./skills/{p.parent.name}" for p in pathlib.Path("skills").glob("*/SKILL.md"))
    if listed != have:
        problems.append("manifest skills differ from skills/*/SKILL.md")
    return problems


def main() -> int:
    if not pathlib.Path("mirror-assets/codex-policy.py").exists():
        sys.exit("Run this from the pstack repo root.")
    args = [a for a in sys.argv[1:] if a != "--commit"]
    commit = "--commit" in sys.argv[1:]
    if len(args) != 1:
        sys.exit(__doc__)
    base = git("rev-parse", args[0] + "^{commit}").strip()
    if commit and git("status", "--porcelain", "--untracked-files=no"):
        sys.exit("Commit or drop the tracked changes first.")
    for step, message in STEPS:
        if step is None:
            rewrite_links(base, change=True)
        else:
            step()
        if commit:
            git("add", "-A", "--", *[p for p in ("skills", "agents", "automations", ".claude-plugin") if os.path.exists(p)])
            if git("diff", "--cached", "--name-only"):
                git("commit", "-q", "-m", message)
                print(f"committed: {message}")
            else:
                print(f"no change: {message}")
    problems = check(base)
    for p in problems:
        print(p)
    print(f"{len(problems)} problems.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
