# S9 and R5: durable replay of rule observations, and the storage it needs (design note)

Status: a design for the maintainer's decision, 2026-12-14. Nothing here is built. Building durable replay, and
deciding retention, deletion, release scope and deferrals, stay with the maintainer. Everything below is either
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
