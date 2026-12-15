# S9 and R5: durable replay of rule observations, and the storage it needs (design note)

Status: sections 1 to 6 are the design as written for the maintainer's decision on 2026-12-14, kept as they were
(two of their estimates are corrected by measurement in section 7). **Decision, 2026-12-15: Option A**, one SQLite
queue per launch, replayed into that launch's own incident store, with 16 MiB of data pages per queue as a
*provisional* test limit. It is built (status entry 18); section 7 records what was measured for it and what is
still open. Retention, deletion, cloud archiving and release scope stay undecided. Everything below is either
**measured** (with its source) or an **estimate** (with its inputs); the two are never mixed in one figure.

## 1. The problem, as the code stands at `498bee7`

- While the incident database cannot be written, the runtime keeps rule observations waiting **in memory**, at most
  `MAX_PENDING_SIGNALS = 256`, retried once a second (`demo_runtime.py`). A further one is dropped and counted.
- Since `e793d56` (S9, visibility) each interruption of recording keeps how many it dropped and the span of their own
  observation times, the dashboard keeps that warning after recording resumes, and the stop line and the launcher's
  closing break the count down (still waiting at the stop, dropped). This makes the loss visible. It does not
  prevent it.
- What is still lost: (a) observations beyond the 256 slots during a long interruption, and (b) everything waiting
  in memory when the process stops abruptly (power cut, kill), below the bound too. The register's S9 acceptance
  asks for a bounded, **durable** queue under the R5 storage budget, replayed with stable IDs.
- Every observation already has a stable ID (`observation_id`), and `IncidentService.record()` deduplicates on it:
  a replay of an observation that was committed before (its acknowledgement lost) is a duplicate, not a second record.
  This is measured behaviour (the S9 test of a lost acknowledgement; the Dec 3 queue experiment).

## 2. Measured inputs

**Jetson, 2026-12-14** (`JETSON_RESULTS.json`, private handoff `20261214-storage-hmvfq3yk`): the reference board
(Orin Nano Super developer kit), revision `b34ef38`, its NVMe root volume (ext2/3/4 family), Python 3.12.3,
SQLite 3.45.1, schema 5, 4,096-byte pages, WAL, `synchronous=FULL`, autocheckpoint 1,000 pages. One visit = one
entry and one exit through `IncidentService.record`, two commits. Two trials; every figure below was identical in
both, and equal to the Mac run of Dec 3 in rows and logical sizes.

| Workload | Observations | Peak just after a commit (db+WAL+shm) | of which WAL | Open, after the final checkpoint | Closed |
|---|---:|---:|---:|---:|---:|
| Empty store | 0 | 197,576 B | 160,712 B | 312,264 B | 118,784 B |
| 100 visits, one case each | 200 | 4,574,856 B | 4,148,872 B | 4,636,296 B | 454,656 B |
| Same, a read transaction held open | 200 | 9,973,736 B | 9,834,472 B | 10,321,896 B | 454,656 B |
| 100 visits, four per case | 200 | 4,480,840 B | 4,181,832 B | 4,607,816 B | 393,216 B |
| 1,000 visits, one case each | 2,000 | 7,692,128 B | 4,185,952 B | 7,761,760 B | 3,543,040 B |
| 1,000 visits, four per case | 2,000 | 7,032,648 B | 4,181,832 B | 7,053,128 B | 2,838,528 B |

- The evidence payload stored is about 720 B per observation (144,144 B for 200; 1,449,120 B for 2,000).
- **WAL peak:** about 4.2 MB in every idle-reader workload, set by the 1,000-page autocheckpoint, whatever the
  number of visits. With one read transaction held open, the checkpoint could move only 39 of 2,387 frames and the
  WAL reached 9.8 MB for 200 observations: a reader left open lets the WAL grow with every commit until it ends.
- **Per-store overhead:** ten stores of 10 visits each closed at 139,264 B each, 1,392,640 B in all; one store of
  the same 100 visits closed at 454,656 B. An empty store closes at 118,784 B.
- **Device headroom:** free space 13,547,966,464 B before the run, lowest sample 13,536,079,872 B, against the
  snapshot store's reserve of 12,388,792,320 B: about 1.15 GB above it that evening. At the start of this batch
  (2026-12-14) the margin was 579,569,664 B: the device's headroom moves by hundreds of MB with tool updates and caches.

**Earlier measurements reused:** a one-page commit on this NVMe took 0.7-0.8 ms at the median, 4.3-4.6 ms at the
90th percentile and at most 6.9 ms (R6 write check, 300 probes per interpreter, with other work running:
`storage/write_health.py`). The 256-slot queue and its 1 s retry are code constants. The reference overflow
(262 submitted, 259 recorded, 3 lost, one of them a whole visit) is reproduced on this device by
`tests/unit/test_signal_loss_visible.py`.

**Not measured:** any real event rate (the live doorway retest is deferred), real outage lengths, the camera's
frame rate during an outage, ext4 behaviour of a preallocated file on a full volume, and the memory of a spool.

## 3. Estimates (inputs labelled; none measured)

Event rate: a restricted zone makes two observations per visit (entry, exit). Assumed rates, not measured: a quiet
doorway 100 visits a day (0.0023 obs/s), a busy one 1,000 a day (0.023 obs/s), and a burst of one visit every 10 s
(0.2 obs/s) and of one a second (2 obs/s).

| | Quiet (100 visits/day) | Busy (1,000/day) | Burst, 1 visit/10 s | Burst, 1 visit/s |
|---|---:|---:|---:|---:|
| Outage the 256 in-memory slots hold before dropping | ~31 h | ~3.1 h | ~21 min | ~2.1 min |
| A durable spool of 16 MiB at ~1.2 KB per observation (~13,900 obs) holds | ~70 days | ~7 days | ~19 h | ~1.9 h |
| History growth, closed, ~3.5 KB per visit (measured per visit, one case each) | ~0.35 MB/day | ~3.5 MB/day | | |
| 30 days / 90 days of history at that rate | ~11 / 32 MB | ~106 / 319 MB | | |

The 1.2 KB per spooled observation is the measured ~720 B payload plus an estimated ~500 B of the signal's other
fields and framing. Outage lengths by cause (estimates): a write lock held by another process, seconds (the runtime
owns the writer lock, so normally none); an I/O error that remounts the volume read-only, or a full volume, until
someone acts: hours, possibly the rest of the run.

**Disk-full is the outage that matters most here, and it defeats a spool on the same volume that needs new blocks.**
On the reference device the root volume is ~90% full and its headroom above the snapshot reserve is under 1.2 GB.

## 4. Option A: a spool in its own small SQLite database (one per launch, beside the incident database)

Each rule observation is inserted into `spool.db` (primary key `observation_id`, the signal's fields, its arrival
order) in its own commit before the runtime attempts `record()`; a row is deleted once `record()` returns (created
or duplicate). A failed `record()` leaves the row; retries read the oldest rows in order. At startup the spool is
replayed first, in order, before new observations: the stable IDs make a replay of an already committed observation
a duplicate. Bound: e.g. 16 MiB of pages (about 13,900 observations); beyond it, the bounded in-memory queue and the
S9 drop accounting as now.

- **Cost (estimates from the measured commit):** one extra commit per observation, ~1 ms median and up to ~7 ms on
  this NVMe, at an expected 0.002-0.2 obs/s: negligible CPU and I/O. Disk: the spool's WAL peaks near 4.2 MB like the
  incident store's (same autocheckpoint), plus its pages: ~21 MB worst case at the 16 MiB bound. Memory: flat.
- **Covers:** an incident database that is locked, corrupt or cannot be opened while its volume is fine; an abrupt
  stop (power cut, kill) with observations waiting (replayed at the next start, deduplicated).
- **Does not cover:** a full or read-only volume: the spool's own insert needs new pages and fails exactly when the
  incident store does (unless the spool lives on another volume, which this device's layout does not offer by
  default). Then it falls back to the in-memory bound, with S9's accounting.
- **Code and test cost:** small. It reuses SQLite's crash safety (WAL, `synchronous=FULL`, `integrity_check`), the
  existing `record()` deduplication and the S9 harness; no new file format.

## 5. Option B: a preallocated, append-only journal (a fixed-size ring file per launch)

At launch the runtime creates `observations.journal` with a fixed size (e.g. 16 MiB) and allocates its blocks at once
(`posix_fallocate`), refusing the launch (with the reason) if it cannot. Each observation is appended as one record:
length, `observation_id`, the signal, a CRC32; `fdatasync` after each record or per small group. A header keeps the
replay cursor (the last record known committed to the incident store). Replay reads forward from the cursor,
verifying each record's CRC (a torn tail ends the replay), and calls `record()`. When the ring would overwrite
records not yet committed, the new observation is dropped and counted (S9's accounting).

- **Cost (estimates):** one append and data sync per record (~1 ms, comparable to a commit), no WAL; disk is the
  fixed 16 MiB reserved at launch, no growth. Memory: flat.
- **Covers:** everything Option A covers, **and a full volume**: writes land in blocks reserved at launch, so a full
  volume does not stop the journal (estimate: on ext4, writing into preallocated extents needs no new data blocks;
  converting them can rarely need a metadata block, which an unprivileged process may not get on a 100% full
  volume; to be measured on the device before relying on it).
- **Does not cover:** a volume remounted read-only or failing I/O (nothing on that volume can be written); a journal
  that cannot be preallocated at launch (the launch says so).
- **Code and test cost:** larger. A new on-disk format with CRCs, a torn-tail rule, ring wrap, a cursor that must be
  crash-safe itself, fault injection for each; and 16 MiB taken from the headroom at every launch whether or not it
  is used.

## 6. Recommendation for the 8 GB Jetson

**Option A, with its bound set from the measured WAL behaviour and the device's headroom, and with the disk-full
case kept visible rather than solved.** Reasons:

1. Memory is not the constraint on the 8 GB board; disk headroom is (under 1.2 GB above the reserve, and moving).
   Both options are bounded at a few tens of MB; Option B reserves its space at every launch, Option A only uses it
   when needed.
2. The failures Option A covers (a locked or unopenable incident store, an abrupt stop) are exactly the losses the
   Dec 3 experiment and this batch's tests show; the one it does not cover (a full volume) needs disk-space policy
   anyway: R5's retention, the existing low-volume warning (1 GB) and the snapshot reserve stop writes long before
   the volume is 100% full, and S9 now says what was lost if it happens.
3. It reuses SQLite's measured crash safety and the existing deduplication by stable ID: far less new code to get
   wrong than a custom journal, and the same tools (`integrity_check`, the evidence profile) apply.
4. Option B's one advantage (a full volume) rests on an unmeasured assumption about preallocated extents on a full
   ext4 volume for an unprivileged process. If the maintainer wants that case covered, measure it on the device
   first; Option B can be added later behind the same replay interface.

**Trade-offs to decide (the maintainer's):** the spool's bound (16 MiB suggested: ~13,900 observations, about 19 h
of a 1-visit-per-10-s burst, estimate); one spool per launch (simple, matches one store per launch) or one per
installation (survives a relaunch onto a new run folder, but crosses R7's run histories); whether an observation
replayed at the next launch belongs to the earlier run's store or the new one (recommended: the earlier run's, so
history stays per run); and R5's retention, which this note does not decide: at the busy estimate the incident
history grows ~3.5 MB a day, ~106 MB in 30 days and ~319 MB in 90, a significant share of the measured headroom.

**What must be measured before building either:** a real event rate at the doorway (the live retest); the spool's
commit cost and WAL peak on the device under a 1-visit-per-second burst; for Option B only, writing into a
preallocated file on a full ext4 volume as an unprivileged user; and a reader held open by the dashboard during an
outage (the measured 9.8 MB WAL for 200 observations shows the WAL grows without bound while a reader pins it).

## 7. Option A as built: measurements and what they change (2026-12-15)

All figures in this section are **synthetic measurements on the reference device** (Orin Nano Super, its NVMe root
volume, Python 3.12.3, SQLite 3.45.1): an isolated prototype of the queue beside a real incident store, fed zone
observations as the rule makes them (entry and exit of a visit), through `IncidentService.record`. Nothing live: no
camera, no model, no real event rate, no power cut. The queue's settings as built: 4,096-byte pages, WAL,
`synchronous=FULL`, `auto_vacuum=INCREMENTAL`, a checkpoint every 64 pages, the log cut back to 1 MiB when it can be
reset, `max_page_count` 4,096 (16 MiB).

**Cost per observation** (one insert commit before the record, one removal commit after it). Unpaced, 600
observations, median / 99th percentile / maximum in ms:

| | Queue insert | `record()` | Queue removal | All three, median |
|---|---:|---:|---:|---:|
| Checkpoint every 64 pages (built) | 0.36 / 0.84 / 0.93 | 0.60 / 1.19 / 2.74 | 0.28 / 0.75 / 1.35 | 1.24 |
| Checkpoint every 1,000 pages | 0.65 / 1.05 / 1.80 | 0.61 / 1.19 / 2.88 | 0.58 / 0.91 / 1.25 | 1.84 |
| 64 pages, removal batched into the next insert | 0.36 / 0.77 / 1.34 | 0.56 / 1.37 / 2.68 | none | 0.92 |

Paced at one visit a second (two observations a second, 240 observations): insert 0.82 / 2.95 / 3.93, `record()`
1.66 / 3.48 / 4.24, removal 0.39 / 1.59 / 1.94 (commits are slower when the device idles between them). The queue
adds about 0.64 ms to an unpaced observation and about 1.2 ms to a paced one, on the loop's thread. Built with the
removal as its own commit (simpler: a row leaves the file as soon as its record is known); batching it would save
about 0.3 ms.

**Disk, one launch.** The queue's files while a run is healthy: 20,480 B of data, a log of at most 267,832 B and
32,768 B of shared memory, 321,080 B in all (with the default 1,000-page checkpoint the log alone reached
4,124,152 B). At a clean close with nothing waiting the queue is removed: a clean launch's data directory is the
incident store alone (139,264 B after 10 visits; keeping the empty queue would add 20,480 B to each launch). A run
stopped abruptly with two observations waiting left 90,456 B of queue files (data 4,096, log 53,592, shared memory
32,768).

**Capacity of the provisional limit: about 8,000 observations, not 13,900.** A queued observation takes 2,095 B of
data pages (its signal is 1,250 to 1,320 B of JSON; with its ID, times and digest it is too large for three rows to
share a 4,096-byte page). The limit refused the 8,033rd insert, at 16,777,216 B, with a log of 296,672 B. Section 3
estimated 1.2 KB and about 13,900 observations: **that estimate was 42 % too high.** At the section's assumed rates
(estimates): 8,032 observations are about 40 days of a quiet doorway, 4 days of a busy one, 11 h of one visit every
10 s and 67 min of one visit a second. Compressing the signal, or dropping the columns that repeat it, would raise
the capacity; neither is built.

**Replay.** With the incident store writable again, a backlog is recorded at 950 rows/s (2,000 rows) and 727 rows/s
(8,032 rows) when nothing else runs (read, `record()`, removal). The runtime does not replay at that rate: one step
of the loop records at most 32 rows within 20 ms, so that frames keep being processed; at 15 steps a second that is
at most about 480 rows/s. After the drain the file returned to 20,480 B (the built module; the prototype's own
vacuum call was wrong and left it at 16.8 MB).

**Memory.** The process's resident set stayed flat while 8,032 rows were queued and replayed (59.6 MB before,
59.95 MB after). The 256 observations memory holds at most are 619,042 B of Python objects (2,418 B each).

**A reader held open, and why the page limit bounds neither log.** With a read transaction held on the *incident
store*, its log grew to 7,811,552 B in 240 observations (32.5 KB per observation), as measured on Dec 14; the queue
was unaffected. With a read transaction held on the *queue*, the queue's log grew to 3,984,072 B in 240
observations (16.6 KB per observation, about 120 MB an hour at one visit a second) while its data stayed 12,288 B:
`max_page_count` bounds the data pages only. The queue therefore has its own log bound (4 MiB, a starting value):
over it, and while the log cannot be reset, nothing is written to the queue (new observations wait in memory only,
removals are remembered) and the reset is tried again once a second. Nothing of Sentinel reads the queue while its
owner runs; this is for a foreign tool. The incident store's log has no such bound (unchanged; R6's volume warning
is what covers it).

**Disk, all launches together.** Each queue is bounded by itself: at most 16 MiB of data, 4 MiB of log and 32 KiB
of shared memory, about 20 MiB. There is no separate total across launch folders: only a launch that ended with
observations waiting keeps a queue file, the next launch of its kind empties and removes it, and a queue takes no
backlog while the volume's free space is within the snapshot store's reserve (the greater of 1 GB and 10 % of the
volume), which is the bound they share. Below the reserve a queue still holds its working size (at most 16 waiting
rows; about 0.3 MB of files with its log). An owner decision: whether it should instead take nothing at all there
(on this device, which often sits within a few hundred MB of its reserve, that would leave many runs without the
queue).

**A device finding from the measurement.** During the first run's fill phase the kernel logged four NVMe events
30 s apart (`nvme nvme0: I/O ... timeout, completion polled`, 12:55:30 to 12:57:03 IST) and one queue insert took
30,251 ms: the driver's 30 s timeout after a missed completion, not the queue (the repeat filled 8,032 rows in
4.62 s with a 1.9 ms maximum). Four such events since boot, all in those two minutes. Any commit on this device
can stall that long, the incident store's own too; with the queue an observation makes three commits where it made
one.

**Still estimates, or not measured at all (deferred to live sessions):** the real event rate at the doorway; how
long real interruptions last; the queue under a camera's load beside the detector; a real power cut (a process
ended at once stands in for it: what `synchronous=FULL` promises for a committed row was not tested by cutting
power); a really full or read-only volume (failures are injected; the namespace volumes of R6 were not used here);
the page cache's effect on the first commit after hours without one.
