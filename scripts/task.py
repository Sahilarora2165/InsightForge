"""Inspect one InsightForge task. Read-only, no package dependencies."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PLAN = "IMPLEMENTATION_PLAN.md"
BASE = "origin/main"
REPO = "Sahilarora2165/InsightForge"


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*args):
    result = subprocess.run(args, cwd=ROOT, capture_output=True, text=True)
    require(result.returncode == 0, result.stderr.strip() or f"Failed: {args[0]}")
    return result.stdout.strip()


def current(plan):
    cards = re.split(r"(?m)^## ", plan)[1:]
    require(cards, "Missing task cards")
    active = None
    for number, card in enumerate(cards, 1):
        match = re.match(r"\[([ x])\] (\d\d) .+\n", card)
        require(match and int(match[2]) == number, f"Invalid task {number}")
        if match[1] == "x":
            require(active is None, "Out-of-order completion")
        elif active is None:
            active = (number, card.strip())
    return active or (len(cards) + 1, None)


def previous(number):
    if number == 1:
        return
    branch = f"task/{number - 1:02d}"
    prs = json.loads(run("gh", "pr", "list", "-R", REPO, "--base", "main",
                         "--head", branch, "--state", "merged", "--limit", "1",
                         "--json", "number,mergeCommit"))
    require(prs and prs[0]["mergeCommit"], f"Need merged PR for {branch}")
    run("git", "merge-base", "--is-ancestor", prs[0]["mergeCommit"]["oid"], BASE)
    pr = str(prs[0]["number"])
    checks = json.loads(run("gh", "pr", "view", pr, "-R", REPO,
                            "--json", "statusCheckRollup"))["statusCheckRollup"]
    bad = [c.get("name") or c.get("context") for c in checks
           if (c.get("conclusion") or c.get("state")) != "SUCCESS"]
    require(checks and not bad, f"PR #{pr} needs successful checks: {bad or 'none reported'}")


def main(mode):
    local = run("git", "rev-parse", BASE)
    remote = run("git", "ls-remote", "--exit-code", "origin", "refs/heads/main")
    require(remote.split()[0] == local, "Run git fetch origin main and retry")
    plan = run("git", "show", f"{BASE}:{PLAN}")
    number, card = current(plan)
    previous(number)
    if card is None:
        require(mode == "next", "No active task")
        print("All cards merged. Verify deployment separately.")
        return
    branch = f"task/{number:02d}"
    here = run("git", "branch", "--show-current")
    if mode == "next" and here == "main":
        require(run("git", "rev-parse", "HEAD") == local, "Sync main first")
        require(not run("git", "status", "--porcelain"), "Use clean main")
        print(f"Create or resume {branch} from {BASE}\n{card}")
        return
    require(here == branch, f"Expected {branch}. Start from clean, updated main.")
    run("git", "merge-base", "--is-ancestor", BASE, "HEAD")
    if mode == "next":
        print(f"Resume {branch}\n{card}")
        return
    ref = ":" if mode == "check" else "HEAD:"
    expected = plan.replace(f"## [ ] {number:02d} ", f"## [x] {number:02d} ", 1)
    require(run("git", "show", ref + PLAN) == expected, "Mark only the current task")
    diff = ["git", "diff"] + (["--cached"] if mode == "check" else [])
    run(*diff, "--check", BASE)
    files = run(*diff, "--name-only", BASE).splitlines()
    require(any(f != PLAN for f in files), "Missing implementation or evidence")
    if mode == "pushed":
        require(not run("git", "status", "--porcelain"), "Uncommitted work")
        head = run("git", "rev-parse", "HEAD")
        published = run("git", "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}")
        require(published.split()[0] == head, "Remote branch differs from HEAD")
        print(f"Published {head}")
    print(f"{branch} checkpoint OK. Verify test evidence and CI separately.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["next", "check", "pushed"])
    try:
        main(parser.parse_args().mode)
    except (OSError, ValueError, KeyError, IndexError) as error:
        sys.exit(f"Checkpoint unavailable: {error}")
