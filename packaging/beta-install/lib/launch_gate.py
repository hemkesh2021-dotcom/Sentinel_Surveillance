#!/usr/bin/env python3
"""Would the memory guard start a run now? Read once, without changing anything.

usage: python3 -I -B launch_gate.py --app APP_DIR [--meminfo FILE]
       python3 -I -B launch_gate.py --app APP_DIR [--meminfo FILE] --profiles FILE --lighter-for FEATURES
                                    --desktop STATE
       python3 -I -B launch_gate.py --app APP_DIR --judged GUARD_RESULT_JSON
       python3 -I -B launch_gate.py --app APP_DIR --earlier-launches RUNS_DIR

The launcher asks this before it lets the operator start, and again immediately before the camera is opened. The
answer is the guard's own: this helper reads the memory once (/proc/meminfo, or FILE for the package's tests, and
the swap counters) and gives the reading to the functions the guard itself runs before it starts anything
(app/benchmarks/runner/operator_check.py): do its stop conditions already hold, and is its start headroom there. No
limit is defined here; the three headroom figures below only put the guard's refusal into words, and a test keeps
them equal to the guard's.

The limits are the guard's existing ones, measured for the full stack on the reference device. They are limits,
not evidence about this device: no run of core monitoring alone has been measured, on any device, so a figure of
its own for core monitoring does not exist yet.

Prints fixed labels and numbers, and each of the three headroom readings with its limit and whether it limits the
launch (guard_gate_reading=). Exit 0: the guard would start. Exit 3: it would refuse; each condition that is not met
is named with its reading. Exit 1: the memory could not be read.

Beta.2 doorway batch (launch reliability): a reading that passes is a reading, not a reservation. Two launches on
the reference device were READY with 1,969,135,616 and 1,965,555,712 bytes in use and were refused at the final
admission with 2,006,630,400 and 2,003,828,736: the limit is 2,000,000,000, so the first readings had 30.9 and 34.4
MB to spare, and nothing said so. For each start figure this helper therefore also prints how far the reading is
from its limit (guard_gate_margin=what|bytes; negative: over it), and the guard's own conditions for stopping a run
that is under way (guard_stop_limit=what|comparison threshold), which are other figures and are never start
limits. It still defines no limit: every number is the guard's.

The reading that decides is the guard's own, and it comes later (the independent review of 17 December 2026). Those
two launches passed the launcher's final check and were refused by the guard itself ("initial_headroom_refused"),
which reads memory after the launcher has started its helpers and the guard: 37,494,784 and 38,273,024 bytes more
than the launcher had read. What added them is not known. Two read-only modes put that into the launcher's words,
and decide nothing:

- --judged GUARD_RESULT_JSON: a refusal the guard recorded, in words. The reading it was decided on
  (guard_refusal_sample=) and each start condition that reading does not meet (guard_refusal_short=), worded by the
  same function as a refusal here, from the guard's own conditions. Nothing is read from the device.
- --earlier-launches RUNS_DIR: what this installation's own earlier launches measured between the launcher's final
  reading (launch.txt, in_use_before_launch_bytes) and the guard's own first reading (guard/result.json: the
  reading of a refusal, or the baseline of a run that started): launch_rise=launcher|guard|rise|outcome for each of
  the latest RUNS_READ launches that recorded both, among the newest FOLDERS_SEEN folders, then launch_rises=N.
  Measurements of this device, read from its own records; no figure for the rise is defined anywhere.
  Beta.2 fix13: each start figure is followed by its own readings, never another's (a rise of memory in use is not
  a fall of MemFree): launch_move=FIGURE|launcher|guard|adverse|outcome for memory in use, MemFree and MemAvailable,
  each only where that launch recorded the figure at both readings (memavailable_before_launch_bytes is recorded by
  this build's launches; MemFree's by every launch since revision 9). ``adverse`` is the movement towards the
  figure's own start limit: a rise of memory in use, a fall of MemFree or MemAvailable; negative when it moved away.
  Then launch_moves=FIGURE|N for each figure. The launcher forecasts from these alone; the guard decides on its own
  reading after START.

With --lighter-for (beta.2 O2): is a lighter profile offered instead of the selection FEATURES, on this one reading?
The package's own profile record (manifest/profiles.json, checked with every other file of the package) lists each
lighter profile and its validation. A profile is offered only when all of these hold on the reading: its record says
it was validated on the target hardware, with the memory it was validated with; the memory guard's own start
conditions are met (the same guard on every path); every figure it was validated with is met; and, when it was
validated only without a desktop session, no desktop runs (--desktop: display-manager's state, as systemctl gives
it). A record that cannot be read or used offers nothing. Each profile considered is printed with why it is or is not
offered (lighter_considered=), then the first one offered (lighter_offer=, or none) with what it leaves out. Exit 0:
one is offered; 4: none is; 1: the memory could not be read. Nothing is chosen here: the operator types the word.
"""

from __future__ import annotations

import argparse
import json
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


PROFILES_SCHEMA = "sentinel-beta-profiles/1"
# What a validated lighter profile was validated with, in words: (what, the reading's key, the record's key, kept when).
NEEDS = (
    ("MemFree", "MemFree", "memfree_bytes_at_least", "at least"),
    ("MemAvailable", "MemAvailable", "memavailable_bytes_at_least", "at least"),
    ("memory in use (MemTotal - MemAvailable)", "in_use", "in_use_bytes_below", "below"),
)
HEADLESS = ("inactive", "failed")  # display-manager states in which no desktop session runs
FEATURE_WORDS = {"core": "core monitoring", "face": "face recognition", "chat": "visual chat"}


def headroom_readings(sample: dict) -> list[str]:
    """Each of the guard's three start headroom figures: what, the reading, the limit, and whether it limits."""
    values = {"in_use": sample["MemTotal"] - sample["MemAvailable"], "MemFree": sample["MemFree"],
              "MemAvailable": sample["MemAvailable"]}
    lines = []
    for what, key, kept, limit in HEADROOM:
        fits = values[key] < limit if kept == "below" else values[key] >= limit
        lines.append(f"{what}|{values[key]}|{kept} {limit}|{'ok' if fits else 'limiting'}")
    return lines


def headroom_margins(sample: dict) -> list[str]:
    """For each of the guard's three start figures: how many bytes the reading is from its limit (what|bytes).
    Positive: room to spare. Zero or negative: the limit is not met (a figure kept "below" a limit is not met at
    the limit itself)."""
    values = {"in_use": sample["MemTotal"] - sample["MemAvailable"], "MemFree": sample["MemFree"],
              "MemAvailable": sample["MemAvailable"]}
    return [f"{what}|{limit - values[key] if kept == 'below' else values[key] - limit}" for what, key, kept, limit in HEADROOM]


def stop_limits(guard) -> list[str]:
    """The guard's conditions for stopping a run that is under way, from its own constants (what|comparison
    threshold): not start limits, and not judged here."""
    return [f"memory in use (MemTotal - MemAvailable)|at or above {guard.PRESSURE_STOP}",
            f"MemFree|below {guard.FREE_FLOOR}", f"MemAvailable|below {guard.AVAILABLE_FLOOR}",
            "swap-in or swap-out count|any change since the run began"]


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


RUNS_READ = 8  # the latest earlier launches whose measured rise is said
FOLDERS_SEEN = 64  # the newest run folders looked at for them
RECORD_BYTES = 1 << 20  # no record of a launch is read beyond this
LABEL_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


def guard_modules(app: Path):
    """The guard's own module (its conditions and limits), from the packaged application."""
    runner = str(app / "benchmarks" / "runner")
    if runner not in sys.path:
        sys.path.insert(0, runner)
    import operator_check as guard

    return guard


def _record(path: Path):
    """A small JSON record, or None when it cannot be read as one."""
    try:
        with open(path, errors="replace") as handle:
            raw = handle.read(RECORD_BYTES + 1)
        return json.loads(raw) if len(raw) <= RECORD_BYTES else None
    except (OSError, ValueError):
        return None


def _in_use(sample) -> int | None:
    """Memory in use (MemTotal - MemAvailable) of a sample the guard recorded, or None."""
    if not isinstance(sample, dict):
        return None
    total, available = sample.get("MemTotal"), sample.get("MemAvailable")
    if _whole(total) and _whole(available) and available <= total:
        return total - available
    return sample["pressure_bytes"] if _whole(sample.get("pressure_bytes")) else None


def judged(args) -> int:
    """A refusal the guard recorded, in words (see the module's notes). Exit 0 also when the record holds none."""
    result = _record(args.judged)
    if not isinstance(result, dict):
        print("guard_refusal=unreadable")
        return 1
    status = str(result.get("status") or "")
    if not status.startswith("refused:"):
        print("guard_refusal=none")
        return 0
    label = status[len("refused:"):]
    print(f"guard_refusal={label if label and set(label) <= LABEL_CHARS else 'unnamed'}")
    sample = result.get("preflight_sample")
    if not isinstance(sample, dict) or not all(_whole(sample.get(key)) for key in ("MemTotal", "MemFree", "MemAvailable")):
        return 0
    print(f"guard_refusal_sample=memfree_bytes={sample['MemFree']} memavailable_bytes={sample['MemAvailable']} "
          f"in_use_bytes={sample['MemTotal'] - sample['MemAvailable']}")
    try:
        guard = guard_modules(args.app)
        _, said = unmet(guard, {key: sample.get(key) for key in guard.MEMORY_KEYS})
    except (OSError, ImportError, KeyError, TypeError):
        return 0
    for item in said:
        print(f"guard_refusal_short={item}")
    return 0


# The start figures followed launch by launch (beta.2 fix13): (FIGURE, launch.txt's key for the launcher's final
# reading, the guard sample's key or None for memory in use, +1 when a rise is adverse or -1 when a fall is)
FIGURES = (("in_use", "in_use_before_launch_bytes", None, +1),
           ("MemFree", "memfree_before_launch_bytes", "MemFree", -1),
           ("MemAvailable", "memavailable_before_launch_bytes", "MemAvailable", -1))


def _launches(root: Path) -> list[tuple[dict[str, str], dict]]:
    """(launch.txt's key=value lines, guard/result.json) of the newest FOLDERS_SEEN launch folders that hold both,
    newest first."""
    try:
        folders = sorted((path.name for path in root.iterdir() if path.name.startswith("obs-") and path.is_dir()),
                         reverse=True)[:FOLDERS_SEEN]
    except OSError:
        return []
    found = []
    for name in folders:
        try:
            with open(root / name / "launch.txt", errors="replace") as handle:
                lines = handle.read(RECORD_BYTES).splitlines()
        except OSError:
            continue
        result = _record(root / name / "guard" / "result.json")
        if isinstance(result, dict):
            found.append(({key: value for key, _, value in (line.partition("=") for line in lines)}, result))
    return found


def _guard_sample(result: dict):
    """The guard's own first reading: the reading of a refusal, or the baseline of a run that started."""
    refused = str(result.get("status") or "").startswith("refused:")
    return result.get("preflight_sample") if refused else result.get("baseline"), "refused" if refused else "started"


def earlier_launches(root: Path) -> list[tuple[int, int, str]]:
    """(the launcher's final reading of memory in use, the guard's own first reading, "refused" or "started") for
    the latest RUNS_READ launches on record under ``root`` that hold both, newest first."""
    found: list[tuple[int, int, str]] = []
    for lines, result in _launches(root):
        if len(found) == RUNS_READ:
            break
        launcher = lines.get("in_use_before_launch_bytes", "")
        if not (launcher.isdigit() and len(launcher) <= 15):
            continue
        sample, outcome = _guard_sample(result)
        guard_read = _in_use(sample)
        if guard_read is not None:
            found.append((int(launcher), guard_read, outcome))
    return found


def earlier_moves(root: Path) -> dict[str, list[tuple[int, int, int, str]]]:
    """For each start figure, its own (launcher's final reading, the guard's first reading, adverse movement,
    outcome) in the latest RUNS_READ launches that recorded that figure at both readings, newest first."""
    moves: dict[str, list[tuple[int, int, int, str]]] = {figure: [] for figure, _, _, _ in FIGURES}
    for lines, result in _launches(root):
        sample, outcome = _guard_sample(result)
        for figure, launch_key, sample_key, adverse in FIGURES:
            if len(moves[figure]) == RUNS_READ:
                continue
            launcher = lines.get(launch_key, "")
            if not (launcher.isdigit() and len(launcher) <= 15):
                continue
            guard_read = _in_use(sample) if sample_key is None else (
                sample.get(sample_key) if isinstance(sample, dict) and _whole(sample.get(sample_key)) else None)
            if guard_read is not None:
                moves[figure].append((int(launcher), guard_read, adverse * (guard_read - int(launcher)), outcome))
    return moves


def lighter_profiles(path: Path, selected: str) -> tuple[list[dict], str | None]:
    """(the lighter profiles listed instead of ``selected``, in the record's order; why none can be used, or None)."""
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return [], f"the profile record could not be read ({type(error).__name__})"
    if not isinstance(record, dict) or record.get("schema") != PROFILES_SCHEMA or not isinstance(record.get("lighter"), list):
        return [], "the profile record is not one this launcher reads"
    return [item for item in record["lighter"] if isinstance(item, dict) and item.get("instead_of") == selected], None


def judge(profile: dict, sample: dict, guard_label: str | None, guard_said: list[str], desktop: str) -> str | None:
    """Why ``profile`` is not offered on this reading, or None when it is."""
    validation = profile.get("validation")
    if not isinstance(validation, dict) or validation.get("state") != "validated":
        why = validation.get("why") if isinstance(validation, dict) else None
        return f"not validated on the target hardware ({why or 'no validation is recorded'})"
    needs = validation.get("needs")
    if (not isinstance(needs, dict) or not all(_whole(needs.get(key)) for _, _, key, _ in NEEDS)
            or validation.get("desktop_session") not in ("allowed", "not_allowed")
            or not all(isinstance(validation.get(key), str) and validation.get(key) for key in ("hardware", "evidence"))):
        return "its validation record is incomplete, so it cannot be used"
    if validation["desktop_session"] == "not_allowed" and desktop not in HEADLESS:
        return f"it was validated only without a desktop session, and the desktop is {desktop}"
    if guard_label is not None:
        return "the memory guard's own start conditions are not met: " + "; ".join(guard_said or [guard_label])
    values = {"in_use": sample["MemTotal"] - sample["MemAvailable"], "MemFree": sample["MemFree"],
              "MemAvailable": sample["MemAvailable"]}
    short = []
    for what, key, record_key, kept in NEEDS:
        limit = needs[record_key]
        if (values[key] >= limit) if kept == "below" else (values[key] < limit):
            short.append(f"{what} is {values[key]} B; it was validated with it {kept} {limit} B")
    return "; ".join(short) or None


def lighter(args, guard, sample: dict) -> int:
    profiles, problem = lighter_profiles(args.profiles, args.lighter_for)
    if problem is not None:
        print(f"lighter_considered=none reason={problem}")
    label, said = unmet(guard, sample)
    offer = None
    for profile in profiles:
        features = str(profile.get("features") or "")
        why = judge(profile, sample, label, said, args.desktop)
        if why is None and not (set(features.split(",")) < set(args.lighter_for.split(",")) and "core" in features.split(",")):
            why = "its record does not name a lighter selection of this one"
        print(f"lighter_considered={profile.get('id')} features={features} eligible={'no' if why else 'yes'}"
              + (f" reason={why}" if why else ""))
        if why is None and offer is None:
            offer = profile
    if offer is None:
        print("lighter_offer=none")
        return 4
    features = offer["features"].split(",")
    left_out = [name for name in args.lighter_for.split(",") if name not in features]
    validation = offer["validation"]
    print(f"lighter_offer={offer['id']}")
    print(f"lighter_offer_features={offer['features']}")
    print(f"lighter_offer_started={', '.join(FEATURE_WORDS.get(name, name) for name in features)}")
    print(f"lighter_offer_left_out={', '.join(FEATURE_WORDS.get(name, name) for name in left_out)}")
    unavailable = offer.get("unavailable")
    if isinstance(unavailable, list) and unavailable and all(isinstance(item, str) for item in unavailable):
        print(f"lighter_offer_unavailable={', '.join(unavailable)}")
    else:
        print(f"lighter_offer_unavailable={', '.join(FEATURE_WORDS.get(name, name) for name in left_out)}")
    print(f"lighter_offer_validated={validation['hardware']}; {validation['evidence']}; desktop session "
          f"{'allowed' if validation['desktop_session'] == 'allowed' else 'not allowed'}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--meminfo", type=Path, default=Path("/proc/meminfo"))
    parser.add_argument("--profiles", type=Path)
    parser.add_argument("--lighter-for")
    parser.add_argument("--desktop", default="unknown")
    parser.add_argument("--judged", type=Path)
    parser.add_argument("--earlier-launches", type=Path)
    args = parser.parse_args(argv)
    if (args.profiles is None) is not (args.lighter_for is None):
        parser.error("--profiles and --lighter-for go together")
    if args.judged is not None:
        return judged(args)
    if args.earlier_launches is not None:
        rises = earlier_launches(args.earlier_launches)
        for launcher, guard_read, outcome in rises:
            print(f"launch_rise={launcher}|{guard_read}|{guard_read - launcher}|{outcome}")
        print(f"launch_rises={len(rises)}")
        moves = earlier_moves(args.earlier_launches)
        for figure, _, _, _ in FIGURES:
            for launcher, guard_read, adverse, outcome in moves[figure]:
                print(f"launch_move={figure}|{launcher}|{guard_read}|{adverse}|{outcome}")
            print(f"launch_moves={figure}|{len(moves[figure])}")
        return 0
    try:
        guard, sample = reading(args.app, args.meminfo)
    except (OSError, ImportError) as error:
        print(f"guard_gate=unreadable ({type(error).__name__})")
        return 1
    if args.lighter_for is not None:
        if not all(isinstance(sample.get(key), int) for key in ("MemTotal", "MemFree", "MemAvailable")):
            print("lighter_considered=none reason=memory could not be read")
            print("lighter_offer=none")
            return 1
        return lighter(args, guard, sample)
    label, said = unmet(guard, sample)
    numbers = " ".join(f"{name}={sample.get(key)}" for name, key in (
        ("memfree_bytes", "MemFree"), ("memavailable_bytes", "MemAvailable"), ("memtotal_bytes", "MemTotal")))
    if all(isinstance(sample.get(key), int) for key in ("MemTotal", "MemFree", "MemAvailable")):
        for line in headroom_readings(sample):
            print(f"guard_gate_reading={line}")
        for line in headroom_margins(sample):
            print(f"guard_gate_margin={line}")
    for line in stop_limits(guard):
        print(f"guard_stop_limit={line}")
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
