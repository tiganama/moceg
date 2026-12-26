"""Download the benchmark datasets from Kaggle (benchmark only; Moceg itself never goes online).

Credentials come from the environment: KAGGLE_USERNAME and KAGGLE_API_TOKEN.
Newer Kaggle CLIs read KAGGLE_API_TOKEN directly; for a legacy API key the same
value is retried as KAGGLE_KEY.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))


def fetch(slug: str, dest: str) -> tuple[bool, str]:
    os.makedirs(dest, exist_ok=True)
    cmd = ["kaggle", "datasets", "download", "-d", slug, "-p", dest, "--unzip", "-q"]
    tok = os.environ.get("KAGGLE_API_TOKEN", "")
    attempts = [dict(os.environ)]
    legacy = dict(os.environ)
    legacy.pop("KAGGLE_API_TOKEN", None)
    legacy["KAGGLE_KEY"] = tok
    attempts.append(legacy)
    last = ""
    for env in attempts:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800)
        if p.returncode == 0 and any(os.scandir(dest)):
            return True, "ok"
        last = (p.stderr or p.stdout).strip()[-400:]
    return False, last


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data")
    args = ap.parse_args()
    with open(os.path.join(HERE, "datasets.json")) as fh:
        datasets = json.load(fh)["datasets"]
    log = {}
    for d in datasets:
        dest = os.path.join(args.out, d["slug"].replace("/", "__"))
        ok, msg = fetch(d["slug"], dest)
        size = sum(os.path.getsize(os.path.join(r, f)) for r, _, fs in os.walk(dest) for f in fs) if ok else 0
        log[d["slug"]] = {"ok": ok, "message": msg, "mb": round(size / 1024**2, 1)}
        print(f"{'OK  ' if ok else 'FAIL'} {d['slug']} {log[d['slug']]['mb']} MB {'' if ok else msg}", flush=True)
    with open(os.path.join(args.out, "_download.json"), "w") as fh:
        json.dump(log, fh, indent=1)


if __name__ == "__main__":
    main()
