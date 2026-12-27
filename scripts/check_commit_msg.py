"""Accept Conventional Commit messages only.

The commit-msg hook passes the message file; CI passes `--range <base>..<head>`.
"""

import re
import subprocess
import sys
from pathlib import Path

TYPES = "build|chore|ci|docs|feat|fix|perf|refactor|revert|style|test"
SUBJECT = re.compile(rf"(?:{TYPES})(?:\([\w./#-]+\))?!?: \S.*")
# git-cliff only reads the exact spelling; anything close to it would be lost.
FOOTER = re.compile(r"BREAKING[ -]CHANGE: \S.*")
FOOTER_ATTEMPT = re.compile(r"(?i:breaking[ -]changes?)\s*:|BREAKING[ -]CHANGES?\b")
# `git commit --verbose` appends the diff below this line.
SCISSORS = "# ------------------------ >8"
# Written by git and GitHub, not by a person.
GENERATED = ("Merge ", 'Revert "')


def subject_of(message: str) -> str:
    lines = (line.strip() for line in message.splitlines())
    return next((line for line in lines if line and not line.startswith("#")), "")


def problems_of(message: str) -> list[str]:
    message = message.split(SCISSORS, maxsplit=1)[0]
    subject = subject_of(message)
    if subject.startswith(GENERATED):
        return []
    problems = []
    if SUBJECT.fullmatch(subject) is None:
        problems.append(
            f"Not a Conventional Commit: {subject!r}\n"
            f"Use <type>(<scope>)!: <summary> with one of: {TYPES}."
        )
    problems.extend(
        f"Unreadable breaking change footer: {line!r}\n"
        "Write BREAKING CHANGE: <what breaks>."
        for line in message.splitlines()
        if FOOTER_ATTEMPT.match(line) and not FOOTER.fullmatch(line.rstrip())
    )
    return problems


def messages_in(revisions: str) -> list[str]:
    command = ["git", "log", "--no-merges", "-z", "--format=%B", revisions]
    log = subprocess.run(command, capture_output=True, encoding="utf-8", check=True)
    return [message for message in log.stdout.split("\0") if message]


def main(arguments: list[str]) -> int:
    match arguments:
        case ["--range", revisions]:
            messages = messages_in(revisions)
        case [path]:
            messages = [Path(path).read_text(encoding="utf-8")]
        case _:
            print("Usage: check_commit_msg.py <file> | --range <base>..<head>")
            return 2
    problems = [problem for message in messages for problem in problems_of(message)]
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
