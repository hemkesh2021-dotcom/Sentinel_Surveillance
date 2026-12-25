#!/bin/bash
# The low-overhead sampler for matched idle and active intervals, and the scoring of what it wrote (beta.2 fix15; the
# independent review of 20 December 2026, finding 5). For the operator of a supervised retest, in a second shell.
#
#   bash swap_intervals.sh sample [FILE]
#       One line a second until Ctrl-C, appended to FILE (default: ~/swap-intervals-<UTC time>.txt). It reads three
#       small files of /proc with the shell's own builtins and runs one short `sleep` a second: no interpreter stays
#       in memory, nothing is written anywhere else, and nothing is asked of any process. A new FILE begins with what
#       the device held at that moment: MemTotal, Shmem, SwapTotal, SwapFree and the two swap counters, with the
#       seconds since boot (the kernel's own monotonic count, the first number of /proc/uptime).
#       Columns: seconds_since_boot pswpin pswpout MemFree_kB MemAvailable_kB SwapFree_kB
#
#   bash swap_intervals.sh score FILE NAME:FROM:TO [NAME:FROM:TO ...]
#       For each interval (FROM and TO in seconds since boot, as the first column has them): its samples, the change
#       of pswpin and pswpout, the lowest MemFree and MemAvailable, SwapFree at its start and at its lowest, and the
#       longest pause between two samples. Reads FILE only; prints numbers and fixed words.
#
# What the figures can and cannot say.
# - The counters are the whole system's. A step in pswpin says that some page was read back from swap, never whose:
#   nothing here names a process, and no figure may be read as one process's.
# - A page can be swapped IN only if one is in swap. When SwapFree equals SwapTotal nothing is: an interval that
#   starts so cannot show a swap-in unless a swap-out comes first (which by itself stops a strict run). Such an
#   interval is marked "swap-in coverage: UNMEASURED": its pswpin of 0 is no evidence that nothing would be swapped
#   in under the same load with swap in use.
# - Nothing here causes swapping, clears caches or changes any setting, and it must not be made to.
set -u
PROC="${SWAP_INTERVALS_PROC:-/proc}"   # (a test reads synthetic files in another folder)
usage() { sed -n '2,25p' "$0" | sed 's/^# \{0,1\}//'; }

read_now() {  # sets up pin pout free avail swapfree swaptotal shmem total; 1 when a figure is missing
  local key value rest
  up=""; pin=""; pout=""; free=""; avail=""; swapfree=""; swaptotal=""; shmem=""; total=""
  read -r up rest < "$PROC/uptime" || return 1
  while read -r key value rest; do
    case "$key" in pswpin) pin=$value;; pswpout) pout=$value;; esac
  done < "$PROC/vmstat" || return 1
  while read -r key value rest; do
    case "$key" in MemTotal:) total=$value;; MemFree:) free=$value;; MemAvailable:) avail=$value;;
      Shmem:) shmem=$value;; SwapTotal:) swaptotal=$value;; SwapFree:) swapfree=$value;; esac
  done < "$PROC/meminfo" || return 1
  for value in "$up" "$pin" "$pout" "$free" "$avail" "$swapfree" "$swaptotal" "$shmem" "$total"; do
    [ -n "$value" ] || return 1
  done
}

case "${1:-}" in
sample)
  f="${2:-$HOME/swap-intervals-$(date -u +%Y%m%dT%H%M%SZ).txt}"
  left="${SWAP_INTERVALS_SAMPLES:-}"   # (a test takes a fixed number of samples; unset: until Ctrl-C)
  pause="${SWAP_INTERVALS_SLEEP:-1}"
  if [ ! -s "$f" ]; then  # a new file needs the whole first reading: its start line is what the scoring rests on
    if ! read_now; then echo "swap_intervals: $PROC/uptime, vmstat or meminfo could not be read whole; nothing written" >&2; exit 2; fi
    { echo "# sentinel-swap-intervals/2"
      echo "# start seconds_since_boot=$up MemTotal_kB=$total Shmem_kB=$shmem SwapTotal_kB=$swaptotal SwapFree_kB=$swapfree pswpin=$pin pswpout=$pout"
      if [ "$swapfree" = "$swaptotal" ]; then
        echo "# swap_at_start=empty (SwapFree equals SwapTotal: nothing is in swap; no page can be swapped in until one has been swapped out)"
      else
        echo "# swap_at_start=in_use ($((swaptotal - swapfree)) kB of swap hold pages, whose is not known)"
      fi
      echo "# columns: seconds_since_boot pswpin pswpout MemFree_kB MemAvailable_kB SwapFree_kB"; } >> "$f" || exit 2
    echo "swap_intervals: writing one line a second to $f (Ctrl-C to stop)" >&2
  fi
  while :; do
    if read_now; then printf '%s %s %s %s %s %s\n' "$up" "$pin" "$pout" "$free" "$avail" "$swapfree" >> "$f"
    else printf '# unreadable at %s\n' "${up:-?}" >> "$f"; fi
    if [ -n "$left" ]; then left=$((left - 1)); [ "$left" -gt 0 ] || break; fi
    sleep "$pause"
  done
  ;;
score)
  [ $# -ge 3 ] || { usage >&2; exit 2; }
  exec python3 -I -B - "${@:2}" <<'PY'
import sys

path, wanted = sys.argv[1], sys.argv[2:]
GAP_S = 2.5  # two samples further apart than this: the sampler paused (it writes once a second)
start, rows, unreadable = {}, [], 0
try:
    with open(path, encoding="ascii", errors="replace") as handle:
        for line in handle:
            words = line.split()
            if line.startswith("# start "):
                for word in words[2:]:
                    key, _, value = word.partition("=")
                    start[key] = value
            elif line.startswith("# unreadable"):
                unreadable += 1
            elif words and not line.startswith("#"):
                try:
                    if len(words) != 6:
                        raise ValueError
                    rows.append((float(words[0]), *(int(word) for word in words[1:])))
                except ValueError:
                    unreadable += 1
except OSError as error:
    sys.exit(f"swap_intervals: {path} could not be read ({type(error).__name__})")
try:
    swap_total = int(start["SwapTotal_kB"])
    shmem = int(start["Shmem_kB"])
except (KeyError, ValueError):
    sys.exit(f"swap_intervals: {path} has no start line of this sampler (SwapTotal and Shmem at its start): "
             "an earlier sampler's file cannot be scored for swap in use")
print(f"file: {path}")
print(f"at the sampler's start ({start.get('seconds_since_boot', '?')} s since boot): Shmem {shmem} kB, SwapTotal "
      f"{swap_total} kB, SwapFree {start.get('SwapFree_kB', '?')} kB, pswpin {start.get('pswpin', '?')}, pswpout "
      f"{start.get('pswpout', '?')}; samples {len(rows)}, lines not readable {unreadable}")
print("interval | seconds since boot | samples | pswpin change | pswpout change | lowest MemFree kB | lowest "
      "MemAvailable kB | SwapFree kB at start | lowest SwapFree kB | longest pause s | swap-in coverage")
bad = 0
for spec in wanted:
    name, _, span = spec.partition(":")
    first, _, last = span.partition(":")
    try:
        begin, end = float(first), float(last)
        if not name or end <= begin:
            raise ValueError
    except ValueError:
        print(f"{spec} | not an interval: use NAME:FROM:TO in seconds since boot, FROM before TO")
        bad += 1
        continue
    inside = [row for row in rows if begin <= row[0] <= end]
    if len(inside) < 2:
        print(f"{name} | {begin:g} - {end:g} | {len(inside)} | too few samples in this interval: NOT SCORED")
        bad += 1
        continue
    pause = max(b[0] - a[0] for a, b in zip(inside, inside[1:]))
    swapin, swapout = inside[-1][1] - inside[0][1], inside[-1][2] - inside[0][2]
    free_at_start = inside[0][5]
    if free_at_start < swap_total:
        coverage = f"possible ({swap_total - free_at_start} kB of swap in use at its start)"
    elif swapout > 0:
        coverage = ("began with nothing in swap; possible only after the swap-out during it (which stops a strict "
                    "run by itself)")
    else:
        coverage = "UNMEASURED (nothing in swap at its start, nothing swapped out during it: no swap-in was possible)"
    notes = []
    if pause > GAP_S:
        notes.append(f"the sampler paused for {pause:.1f} s: changes inside that pause are not placed in time")
    if inside[0][0] - begin > GAP_S or end - inside[-1][0] > GAP_S:
        notes.append("the samples do not reach both ends of the interval")
    if swapin < 0 or swapout < 0:
        notes.append("a counter fell: the device restarted, or this is not one boot's file")
    print(f"{name} | {inside[0][0]:.2f} - {inside[-1][0]:.2f} | {len(inside)} | {swapin:+d} | {swapout:+d} | "
          f"{min(row[3] for row in inside)} | {min(row[4] for row in inside)} | {free_at_start} | "
          f"{min(row[5] for row in inside)} | {pause:.2f} | {coverage}" + ("".join(f" [{note}]" for note in notes)))
print("The counters are the whole system's: a change says that some page moved, never whose. An interval marked "
      "UNMEASURED says nothing about swap-ins, in either direction.")
sys.exit(1 if bad else 0)
PY
  ;;
*)
  usage >&2; exit 2 ;;
esac
