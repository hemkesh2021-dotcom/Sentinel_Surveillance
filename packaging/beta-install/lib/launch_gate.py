#!/usr/bin/env python3
"""Would the memory guard start a run now? Read once, without changing anything.

usage: python3 -I -B launch_gate.py --app APP_DIR [--meminfo FILE]

The launcher asks this before it lets the operator start, and again immediately before the camera is opened. The
answer is the guard's own: this helper reads the memory once (/proc/meminfo, or FILE for the package's tests, and
the swap counters) and gives the reading to the functions the guard itself runs before it starts anything
(app/benchmarks/runner/operator_check.py): do its stop conditions already hold, and is its start headroom there. No
limit is defined here; the three headroom figures below only put the guard's refusal into words, and a test keeps
them equal to the guard's.

The limits are the guard's existing ones, measured for the full stack on the reference device. They are limits,
not evidence about this device: no run of core monitoring alone has been measured, on any device, so a figure of
its own for core monitoring does not exist yet.

Prints fixed labels and numbers. Exit 0: the guard would start. Exit 3: it would refuse; each condition that is not
met is named with its reading. Exit 1: the memory could not be read.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# The guard's start headroom (operator_check.baseline_problem), in words: (what, the reading's key, kept when).
HEADROOM = (
    ("memory in use (MemTotal - MemAvailable)", "in_use", "below", 2_000_000_000),
    ("MemFree", "MemFree", "at least", 3_500_000_000),
    ("MemAvailable", "MemAvailable", "at least", 4_000_000_000),
)
ADVICE = ("Nothing was closed or changed. Memory that programs hold is freed only by closing them yourself; memory "
          "the system holds as file cache shows as MemAvailable but not as MemFree.")


def reading(app: Path, meminfo: Path):
    """(the guard's modules, the sample it would take): MemTotal, MemFree, MemAvailable and the swap counters."""
    runner = str(app / "benchmarks" / "runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import demo_profile as profile  # the guard's own readers and limits; standard library only
    import operator_check as guard

    sample = {**profile.read_meminfo(meminfo), **profile.read_swap_counters()}
    return guard, sample


def unmet(guard, sample: dict) -> tuple[str | None, list[str]]:
    """(the guard's refusal label or None, the conditions not met, in words)."""
    label = guard.baseline_problem(sample) if not guard.memory_conditions(sample) else guard.memory_problem(sample)
    if label is None:
        return None, []
    said = []
    for condition in guard.memory_conditions(sample):  # a stop condition already holds: the guard's own description
        if "fields" in condition:
            said.append(f"{condition['condition']} ({', '.join(condition['fields'])})")
        else:
            said.append(f"{condition['field']} is {condition['value']} B; the guard stops a run at "
                        f"{condition['comparison']} {condition['threshold']} B")
    if not said:  # the start headroom
        values = {"in_use": sample["MemTotal"] - sample["MemAvailable"], "MemFree": sample["MemFree"],
                  "MemAvailable": sample["MemAvailable"]}
        for what, key, kept, limit in HEADROOM:
            if (values[key] >= limit) if kept == "below" else (values[key] < limit):
                said.append(f"{what} is {values[key]} B; the guard starts with it {kept} {limit} B")
    return label, said


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--meminfo", type=Path, default=Path("/proc/meminfo"))
    args = parser.parse_args(argv)
    try:
        guard, sample = reading(args.app, args.meminfo)
    except (OSError, ImportError) as error:
        print(f"guard_gate=unreadable ({type(error).__name__})")
        return 1
    label, said = unmet(guard, sample)
    numbers = " ".join(f"{name}={sample.get(key)}" for name, key in (
        ("memfree_bytes", "MemFree"), ("memavailable_bytes", "MemAvailable"), ("memtotal_bytes", "MemTotal")))
    if label is None:
        print(f"guard_gate=met {numbers}")
        return 0
    print(f"guard_gate=not_met:{label} {numbers}")
    for item in said:
        print(f"guard_gate_short={item}")
    print(f"guard_gate_note={ADVICE}")
    return 3


if __name__ == "__main__":
    sys.exit(main())
