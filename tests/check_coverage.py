"""Enforce Home Assistant's per-module quality-scale coverage thresholds."""

import json
from pathlib import Path


def main() -> None:
    report = json.loads(Path("coverage.json").read_text(encoding="utf-8"))
    files = report["files"]
    modules = Path("custom_components/hostwatch").glob("**/*.py")
    failures: list[str] = []
    for path in sorted(modules):
        module = files.get(path.as_posix())
        if module is None:
            failures.append(f"{path}: missing from coverage report")
            continue
        summary = module["summary"]
        total = summary["num_statements"]
        covered = summary["covered_lines"]
        if path.name == "config_flow.py":
            if covered != total:
                failures.append(f"{path}: requires 100% line coverage")
        elif total and covered * 100 <= total * 95:
            failures.append(f"{path}: {covered / total:.2%}, must exceed 95%")
    if failures:
        raise SystemExit("\n".join(failures))
    print("Every integration module exceeds 95%; config flow is at 100%.")


if __name__ == "__main__":
    main()
