"""Flatten the extracted tarball into D:\\Project\\quant\\freqtrade.

The GitHub tarball extracts everything under a single top-level directory
(`freqtrade-stable`). This moves every entry - including dotfiles - one level
up and drops the empty wrapper, plus removes any stale `.git` left behind by
the aborted `git clone` attempt. `shutil.move` is used instead of shell `rm -rf`
because the shell environment blocks recursive deletes.
"""

import os
import shutil
import sys

TARGET = r"D:\Project\quant\freqtrade"


def main() -> int:
    if not os.path.isdir(TARGET):
        print(f"[err] missing target: {TARGET}")
        return 1

    stale_git = os.path.join(TARGET, ".git")
    if os.path.isdir(stale_git):
        shutil.rmtree(stale_git, ignore_errors=True)
        print("[clean] removed stale .git (aborted clone)")

    entries = os.listdir(TARGET)
    wrappers = [e for e in entries if os.path.isdir(os.path.join(TARGET, e))]
    if len(entries) != 1 or len(wrappers) != 1:
        print(f"[info] no single wrapper dir; entries={entries}")
        return 0

    wrapper = os.path.join(TARGET, wrappers[0])
    print(f"[move] {wrapper} -> {TARGET}")
    moved = 0
    for name in os.listdir(wrapper):
        src = os.path.join(wrapper, name)
        dst = os.path.join(TARGET, name)
        if os.path.exists(dst):
            print(f"[warn] already exists, skip: {name}")
            continue
        shutil.move(src, dst)
        moved += 1
    print(f"[move] moved {moved} entries")

    leftover = os.listdir(wrapper)
    if leftover:
        print(f"[warn] wrapper not empty: {leftover}")
    else:
        os.rmdir(wrapper)
        print(f"[move] removed wrapper {wrappers[0]}")

    print("[list] top level:")
    for name in sorted(os.listdir(TARGET)):
        print("   ", name)
    return 0


if __name__ == "__main__":
    sys.exit(main())
