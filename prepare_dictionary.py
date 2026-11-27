#!/usr/bin/env python3
"""Build the complete spelling word list from the official VESUM source tree.

Requires git, JDK 11+, and about 5 GiB RAM as documented upstream. This produces
only the generated data file; no dictionary list is hand-written or substituted.
"""
from __future__ import annotations
import os
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEST = ROOT / "dictionary" / "words_spell.txt"
REPO = "https://github.com/brown-uk/dict_uk.git"
REF = os.environ.get("VESUM_REF", "v6.8.6")


def run(command, cwd=None):
    subprocess.run(command, cwd=cwd, check=True)


def main():
    DEST.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vesum-") as temp:
        checkout = Path(temp) / "dict_uk"
        run(["git", "clone", "--depth", "1", "--branch", REF, REPO, str(checkout)])
        wrapper = checkout / "gradlew"
        wrapper.chmod(wrapper.stat().st_mode | 0o111)
        env = os.environ.copy()
        env.setdefault("JAVA_TOOL_OPTIONS", "-Xms1g -Xmx5200m -Dfile.encoding=UTF-8")
        subprocess.run([str(wrapper), "--no-daemon", "expand"], cwd=checkout, env=env, check=True)
        generated = checkout / "out" / "words_spell.txt"
        if not generated.is_file() or generated.stat().st_size < 100_000:
            raise RuntimeError("Official build did not produce out/words_spell.txt; refusing to install incomplete data")
        temp_dest = DEST.with_suffix(".txt.tmp")
        shutil.copyfile(generated, temp_dest)
        temp_dest.replace(DEST)
        version = (checkout / "VERSION").read_text(encoding="utf-8").strip()
        (DEST.parent / "SOURCE.txt").write_text(
            f"VESUM / brown-uk/dict_uk\nSource revision: {REF}\nDictionary VERSION: {version}\n"
            "Generated using the official ./gradlew expand task; words_spell.txt.\n"
            "Dictionary data license: CC BY-NC-SA 4.0. See ATTRIBUTION.md.\n",
            encoding="utf-8",
        )
        print(f"Installed {DEST} ({DEST.stat().st_size:,} bytes), VESUM {version}")


if __name__ == "__main__":
    main()
