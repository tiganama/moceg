"""Writes the licence texts of Moceg Analytics and everything shipped inside its standalone binary.

    python packaging/collect_licenses.py OUT.txt

Run it in the environment the binary is built from. It fails when a dependency has no licence text, so a
release cannot leave one out.
"""
from __future__ import annotations

import re
import sys
import sysconfig
from importlib import metadata
from pathlib import Path

_FILE = re.compile(r"(^|/)(licen[cs]e|copying|notice|authors)[^/]*$", re.IGNORECASE)


def _shipped(root: str = "moceg-analytics") -> list[str]:
    """The package, its run-time dependencies and those of the excel extra."""
    from packaging.requirements import Requirement
    seen, todo = {}, [(root, "excel")]
    while todo:
        name, extra = todo.pop()
        key = re.sub(r"[-_.]+", "-", name).lower()
        if key in seen:
            continue
        seen[key] = name
        for line in metadata.requires(name) or []:
            req = Requirement(line)
            if req.marker is None or req.marker.evaluate({"extra": extra}):
                todo.append((req.name, ""))
    return sorted(seen)


def _python_license() -> str:
    places = [Path(sysconfig.get_path("stdlib")) / "LICENSE.txt", Path(sys.base_prefix) / "LICENSE.txt"]
    for p in places:
        if p.is_file():
            return p.read_text(encoding="utf-8", errors="replace")
    raise SystemExit(f"No Python licence text found in {', '.join(map(str, places))}")


def collect() -> str:
    parts = ["Moceg Analytics and the open source software included in its standalone binary.\n"]
    for name in _shipped():
        dist = metadata.distribution(name)
        files = [f for f in dist.files or [] if _FILE.search(str(f).replace("\\", "/"))
                 and ".dist-info" in str(f) and dist.locate_file(f).is_file()]
        texts = [Path(dist.locate_file(f)).read_text(encoding="utf-8", errors="replace") for f in files]
        if not texts:
            raise SystemExit(f"No licence text found for {name} {dist.version}")
        parts.append(f"{'=' * 78}\n{dist.metadata['Name']} {dist.version}\n{'=' * 78}\n" + "\n".join(texts))
    parts.append(f"{'=' * 78}\nPython {sys.version.split()[0]}\n{'=' * 78}\n" + _python_license())
    return "\n".join(parts)


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(collect(), encoding="utf-8")
