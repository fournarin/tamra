"""Guards against source files that exist locally but not in the repository.

A file present in every working tree that created it, and absent from a clean
checkout, produces a green local run and a red CI run with an error that points
somewhere else entirely. This happened once: a `.gitignore` entry meant for
downloaded model weights also matched `src/tamra/db/models/`.
"""

import subprocess
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def test_every_source_file_is_tracked_by_git() -> None:
    on_disk = {p.relative_to(SRC.parent).as_posix() for p in SRC.rglob("*.py")}
    tracked = set(
        subprocess.run(
            ["git", "ls-files", "src"],
            capture_output=True,
            text=True,
            check=True,
            cwd=SRC.parent,
        ).stdout.split()
    )

    untracked = on_disk - tracked
    assert untracked == set(), f"source files missing from the repository: {sorted(untracked)}"
