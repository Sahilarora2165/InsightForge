"""Inspect one InsightForge task. Read-only, no package dependencies."""

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLAN = "IMPLEMENTATION_PLAN.md"


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*args):
    result = subprocess.run(args, check=False, cwd=ROOT, capture_output=True, text=True)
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


def published(branch):
    ref = f"origin/{branch}"
    remote = run("git", "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}")
    require(remote.split()[0] == run("git", "rev-parse", ref), f"Fetch {ref} first")
    return ref


def checkpoint_base(number: int) -> str:
    base = published("main" if number == 1 else f"task/{number - 1:02d}")
    base_commit = run("git", "rev-parse", base)
    if run("git", "merge-base", base, "HEAD") != base_commit:
        # A squash merge creates new ancestry but must preserve the entire checkpoint tree.
        main = published("main")
        fork = run("git", "merge-base", main, "HEAD")
        require(
            run("git", "rev-parse", f"{fork}^{{tree}}")
            == run("git", "rev-parse", f"{base}^{{tree}}"),
            f"HEAD must descend from {base} or a tree-identical checkpoint on {main}",
        )
    return base


def task_cards(plan):
    return re.split(r"(?m)(?=^## \[)", plan)[1:]


def main(mode, allow_current_card_edit=False):
    here = run("git", "branch", "--show-current")
    match = re.fullmatch(r"task/(\d{2})", here)
    require(here == "main" or match is not None, "Use main or an ordered task branch")
    number = int(match[1]) if match else 0

    if mode == "next":
        head_plan = run("git", "show", f"HEAD:{PLAN}")
        next_number, card = current(head_plan)
        if number and next_number == number:
            base = checkpoint_base(number)
            require(
                current(run("git", "show", f"{base}:{PLAN}"))[0] == number,
                f"{base} must complete exactly the previous tasks",
            )
            print(f"Resume {here}\n{card}")
            return
        base = published(here)
        require(next_number == number + 1, "The plan and branch number disagree")
        require(
            run("git", "rev-parse", "HEAD") == run("git", "rev-parse", base),
            f"Finish publishing {here} first",
        )
        require(not run("git", "status", "--porcelain"), "Use a clean worktree")
        if card is None:
            print("All tasks published. Follow the final-stage delivery instructions.")
        else:
            print(f"Create or resume task/{next_number:02d} from {base}\n{card}")
        return

    require(number > 0, "Run this checkpoint on the current task branch")
    base = checkpoint_base(number)
    plan = run("git", "show", f"{base}:{PLAN}")
    require(
        current(plan)[0] == number, f"{base} must complete exactly the previous tasks"
    )
    ref = ":" if mode == "check" else "HEAD:"
    expected = plan.replace(f"## [ ] {number:02d} ", f"## [x] {number:02d} ", 1)
    cards = task_cards(run("git", "show", ref + PLAN))
    expected_cards = task_cards(expected)
    if allow_current_card_edit:
        require(len(cards) == len(expected_cards), "Do not add or remove task cards")
        index = number - 1
        require(
            cards[index].splitlines()[0] == expected_cards[index].splitlines()[0],
            "Preserve the current task heading and mark it complete",
        )
        cards[index] = expected_cards[index]
    require(cards == expected_cards, "Mark only the current task")
    diff = (
        ["git", "diff", "--cached", base]
        if mode == "check"
        else ["git", "diff", base, "HEAD"]
    )
    run(*diff, "--check")
    files = run(*diff, "--name-only").splitlines()
    require(any(f != PLAN for f in files), "Missing implementation or evidence")
    if mode == "pushed":
        require(not run("git", "status", "--porcelain"), "Uncommitted work")
        require(
            run("git", "rev-parse", "HEAD") == run("git", "rev-parse", published(here)),
            "Remote branch differs from HEAD",
        )
        print(f"Published {run('git', 'rev-parse', 'HEAD')}")
    print(f"{here} checkpoint OK")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["next", "check", "pushed"])
    parser.add_argument(
        "--allow-current-card-edit",
        action="store_true",
        help="Allow an explicitly authorized revision to the current card body",
    )
    options = parser.parse_args()
    try:
        main(options.mode, options.allow_current_card_edit)
    except (OSError, ValueError, KeyError, IndexError) as error:
        sys.exit(f"Checkpoint unavailable: {error}")
