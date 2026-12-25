"""Beta.2 fix15: the low-overhead sampler for matched idle and active intervals, and its scoring (the independent
review of 20 December 2026, finding 5: "B's method: nothing is in swap now ... The sampler does not record swap in
use").

``benchmarks/runner/swap_intervals.sh`` is run here against synthetic /proc files in a temporary folder. No device
figure is read, nothing is swapped, no cache is cleared, and no process is named: the counters are the whole system's.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "benchmarks/runner/swap_intervals.sh"
TOTAL_SWAP = 3_901_344  # kB, as the reference device has it


def proc(folder: Path, *, up: float, pswpin: int = 0, pswpout: int = 0, free: int = 4_100_000, avail: int = 5_500_000,
         swap_free: int = TOTAL_SWAP, shmem: int = 91_084, lines: bool = True) -> Path:
    """A /proc with the three files the sampler reads, as the kernel writes them (other lines among them)."""
    folder.mkdir(exist_ok=True)
    (folder / "uptime").write_text(f"{up:.2f} {up * 3:.2f}\n")
    (folder / "vmstat").write_text(f"nr_free_pages 1000\npswpin {pswpin}\npswpout {pswpout}\npgfault 77\n")
    meminfo = (f"MemTotal:        7802744 kB\nMemFree:         {free} kB\nMemAvailable:    {avail} kB\n"
               f"Buffers:           10000 kB\nShmem:           {shmem} kB\nSwapTotal:       {TOTAL_SWAP} kB\n"
               f"SwapFree:        {swap_free} kB\n")
    (folder / "meminfo").write_text(meminfo if lines else meminfo.replace(f"SwapFree:        {swap_free} kB\n", ""))
    return folder


def sample(folder: Path, out: Path, samples: int = 1) -> subprocess.CompletedProcess:
    env = {**os.environ, "SWAP_INTERVALS_PROC": str(folder), "SWAP_INTERVALS_SAMPLES": str(samples),
           "SWAP_INTERVALS_SLEEP": "0"}
    return subprocess.run(["bash", str(SCRIPT), "sample", str(out)], env=env, capture_output=True, text=True, timeout=30)


def score(out: Path, *intervals: str) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(SCRIPT), "score", str(out), *intervals], capture_output=True, text=True, timeout=30)


def trace(tmp_path: Path, steps: list[dict]) -> Path:
    """One sample for each step of a synthetic /proc, appended to one file as the sampler appends a line a second."""
    out = tmp_path / "samples.txt"
    for step in steps:
        proc(tmp_path / "proc", **step)
        done = sample(tmp_path / "proc", out)
        assert done.returncode == 0, done.stderr
    return out


def test_a_new_file_begins_with_what_the_device_held_and_every_sample_has_swap_free(tmp_path: Path) -> None:
    """The review: the sampler did not record swap in use. The first lines of a new file say Shmem, SwapTotal,
    SwapFree and both counters at the start, with the seconds since boot (the kernel's monotonic count); each sample
    has SwapFree as its sixth column. A path with spaces is taken as it is."""
    folder = tmp_path / "a folder with spaces"
    folder.mkdir()
    out = trace(folder, [dict(up=38786.10, pswpin=0, pswpout=0), dict(up=38787.11, pswpin=0, pswpout=0, free=4_099_000)])
    lines = out.read_text().splitlines()
    assert lines[0] == "# sentinel-swap-intervals/2"
    assert lines[1] == (f"# start seconds_since_boot=38786.10 MemTotal_kB=7802744 Shmem_kB=91084 SwapTotal_kB={TOTAL_SWAP} "
                        f"SwapFree_kB={TOTAL_SWAP} pswpin=0 pswpout=0")
    assert lines[2] == ("# swap_at_start=empty (SwapFree equals SwapTotal: nothing is in swap; no page can be swapped in "
                        "until one has been swapped out)")
    assert lines[3] == "# columns: seconds_since_boot pswpin pswpout MemFree_kB MemAvailable_kB SwapFree_kB"
    assert lines[4:] == [f"38786.10 0 0 4100000 5500000 {TOTAL_SWAP}", f"38787.11 0 0 4099000 5500000 {TOTAL_SWAP}"]


def test_swap_in_use_at_the_start_is_said_without_saying_whose(tmp_path: Path) -> None:
    out = trace(tmp_path, [dict(up=100.0, pswpin=5204, pswpout=48013, swap_free=TOTAL_SWAP - 1_200)])
    text = out.read_text()
    assert "# swap_at_start=in_use (1200 kB of swap hold pages, whose is not known)" in text
    assert "pid" not in text.lower() and "process" not in text.lower()


def test_a_reading_that_is_not_whole_writes_nothing_at_the_start_and_a_marked_line_later(tmp_path: Path) -> None:
    folder = proc(tmp_path / "proc", up=10.0, lines=False)  # /proc/meminfo without SwapFree
    out = tmp_path / "samples.txt"
    refused = sample(folder, out)
    assert refused.returncode == 2 and not out.exists() and "nothing written" in refused.stderr
    proc(folder, up=10.0)
    assert sample(folder, out).returncode == 0
    proc(folder, up=11.0, lines=False)
    assert sample(folder, out).returncode == 0
    assert out.read_text().splitlines()[-1] == "# unreadable at 11.00"


def steps(begin: float, count: int, **figures) -> list[dict]:
    return [dict(up=begin + index, **figures) for index in range(count)]


def test_an_interval_that_starts_with_nothing_in_swap_is_marked_unmeasured_for_swap_ins(tmp_path: Path) -> None:
    """The device as the review found it: pswpin 0, pswpout 0, SwapFree equal to SwapTotal. Idle and active intervals
    of that kind both show "pswpin +0", and neither can show anything else: the score says UNMEASURED, not "no
    swap-ins"."""
    out = trace(tmp_path, steps(1000.0, 8) + steps(1008.0, 8, free=3_900_000, avail=5_200_000))
    done = score(out, "Idle1:1000:1007", "Active1:1008:1015")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert lines[1].startswith("at the sampler's start (1000.00 s since boot): Shmem 91084 kB, SwapTotal 3901344 kB, "
                               "SwapFree 3901344 kB, pswpin 0, pswpout 0; samples 16, lines not readable 0")
    idle, active = lines[3], lines[4]
    assert idle == ("Idle1 | 1000.00 - 1007.00 | 8 | +0 | +0 | 4100000 | 5500000 | 3901344 | 3901344 | 1.00 | "
                    "UNMEASURED (nothing in swap at its start, nothing swapped out during it: no swap-in was possible)")
    assert active.startswith("Active1 | 1008.00 - 1015.00 | 8 | +0 | +0 | 3900000 | 5200000 | 3901344 | 3901344 | 1.00 "
                             "| UNMEASURED")
    assert lines[-1] == ("The counters are the whole system's: a change says that some page moved, never whose. An "
                         "interval marked UNMEASURED says nothing about swap-ins, in either direction.")


def test_with_swap_in_use_a_swap_in_is_possible_and_its_change_is_counted_for_the_whole_system(tmp_path: Path) -> None:
    used = TOTAL_SWAP - 4_000
    out = trace(tmp_path, steps(2000.0, 5, pswpin=5204, pswpout=48013, swap_free=used)
                + steps(2005.0, 5, pswpin=5205, pswpout=48013, swap_free=used + 4, free=3_800_000))
    done = score(out, "Active1:2000:2009")
    assert done.returncode == 0, done.stderr
    row = done.stdout.splitlines()[3]
    assert row == (f"Active1 | 2000.00 - 2009.00 | 10 | +1 | +0 | 3800000 | 5500000 | {used} | {used} | 1.00 | "
                   "possible (4000 kB of swap in use at its start)")


def test_a_swap_out_inside_an_interval_that_began_empty_and_a_paused_sampler_are_said(tmp_path: Path) -> None:
    out = trace(tmp_path, steps(3000.0, 3) + [dict(up=3003.0, pswpout=9, swap_free=TOTAL_SWAP - 36),
                                              dict(up=3009.5, pswpout=9, pswpin=1, swap_free=TOTAL_SWAP - 32)])
    done = score(out, "Active1:3000:3010", "TooShort:3009:3010", "wrong", "Backwards:5:1")
    assert done.returncode == 1  # two of the four could not be scored, and said so
    rows = done.stdout.splitlines()[3:]
    assert rows[0].startswith("Active1 | 3000.00 - 3009.50 | 5 | +1 | +9 | ")
    assert ("began with nothing in swap; possible only after the swap-out during it (which stops a strict run by "
            "itself)") in rows[0]
    assert "[the sampler paused for 6.5 s: changes inside that pause are not placed in time]" in rows[0]
    assert rows[1] == "TooShort | 3009 - 3010 | 1 | too few samples in this interval: NOT SCORED"
    assert rows[2].startswith("wrong | not an interval") and rows[3].startswith("Backwards:5:1 | not an interval")


def test_an_earlier_samplers_file_is_refused_rather_than_scored_without_swap_in_use(tmp_path: Path) -> None:
    """Fix14's sampler wrote five columns and no start line: nothing in such a file says whether swap was in use."""
    old = tmp_path / "old.txt"
    old.write_text("38786.10 0 0 4100000 5500000\n38787.10 0 0 4100000 5500000\n")
    done = score(old, "Idle1:38786:38787")
    assert done.returncode != 0 and "has no start line of this sampler" in done.stderr


def test_the_sampler_runs_no_interpreter_and_touches_nothing_but_its_file() -> None:
    """Low overhead, by reading the script: the sampling loop uses the shell's builtins and one ``sleep``; python is
    started only by ``score``, after the measurement. It writes to the one file it is given, causes no swapping and
    asks nothing of any process."""
    text = SCRIPT.read_text()
    sampler = text[text.index("\nsample)"):text.index("\nscore)")]
    assert "python" not in sampler and "awk" not in sampler and "grep" not in sampler and "cat " not in sampler
    assert sampler.count("sleep ") == 1 and '>> "$f"' in sampler
    for forbidden in ("swapoff", "swapon", "drop_caches", "sysctl", "sudo", "/proc/$", "kill "):
        assert forbidden not in text, forbidden


@pytest.mark.parametrize("arguments", [[], ["score"], ["score", "file"], ["other"]])
def test_anything_else_prints_the_usage_and_changes_nothing(tmp_path: Path, arguments: list[str]) -> None:
    done = subprocess.run(["bash", str(SCRIPT), *arguments], capture_output=True, text=True, timeout=30, cwd=tmp_path)
    assert done.returncode == 2 and "bash swap_intervals.sh sample [FILE]" in done.stderr
    assert list(tmp_path.iterdir()) == []
