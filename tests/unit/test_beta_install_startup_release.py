"""Beta.2 fix16: a launch with visual chat that is short of memory says what holds it, and gives back the page
cache of the two verified model files on the operator's typed word, and on nothing else.

The trigger (21 December 2026, the reference device): the display manager was stopped and the page cache released,
yet the launcher said NOT READY. MemFree was what limited; the launcher's own verification had just read the two
model files into the page cache; and an idle virtual desktop that no display manager owns was running. The operator
released the two files' clean pages by hand in another shell while the launcher waited.

The launcher tests' synthetic device, with the aid's two system calls and its reading of the process table replaced
by fixture files (``standin/startup_aid``; its calls are logged apart, in ``aid.log``). What the aid itself does
with real files is in test_startup_aid.py, and one test here runs the real aid through the launcher. Shown:

- NOT READY names the figure that limits and what holds the memory: the cache, the two model files' measured share
  of it, every desktop process with its owner and resident memory, and the logins. Read only;
- RELEASE is offered only when it can help: MemFree is short, and the two files hold a measurable share of the cache;
- typed, it names exactly the two verified files, once; the launcher reads memory again and says both readings;
  READY then still needs the camera address and START; the launch's record says what was released;
- not enough, partial or refused, it says so with the numbers, tries nothing in its place, and a bounded WAIT is
  still the operator's to type;
- nothing is stopped, signalled, dropped system-wide or asked of sudo on any path, and a virtual desktop is named
  as its owner's to decide.

No camera, no model, no real desktop; the memory readings are a fixture file's.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))  # importlib mode: the tests' own modules, by name

from beta_install_fixture import said  # noqa: E402
from test_beta_install_chat_supported import UNQUALIFIED, chat_ready  # noqa: E402
from test_beta_install_core import SUB_URL, Blank, blank, to_core_start  # noqa: E402, F401 - blank is the fixture
from test_beta_install_launch import Terminal  # noqa: E402

TOTAL = 7802736
SHORT_FREE = f"MemTotal: {TOTAL} kB\nMemFree: 4000000 kB\nMemAvailable: 6600000 kB\n"  # MemFree 1,584,693,248 B short
AFTER_RELEASE = f"MemTotal: {TOTAL} kB\nMemFree: 5700000 kB\nMemAvailable: 6600000 kB\n"  # 5,836,800,000 B: it fits
STILL_SHORT = f"MemTotal: {TOTAL} kB\nMemFree: 4400000 kB\nMemAvailable: 6600000 kB\n"
IN_USE_SHORT = f"MemTotal: {TOTAL} kB\nMemFree: 6300000 kB\nMemAvailable: 6400000 kB\n"  # only memory in use is over
FLOOR = 5_680_693_248
MODEL, PROJECTOR = 790_000_000, 460_000_000
CACHED = MODEL + PROJECTOR


def measured(model: int = MODEL, projector: int = PROJECTOR) -> str:
    return (f"model_cache_file=model.gguf|{MODEL}|{model}\nmodel_cache_file=mmproj.gguf|{PROJECTOR}|{projector}\n"
            f"model_cache_bytes={model + projector}\nmodel_cache=measured\n")


def released(left: int = 0, result: str | None = None, extra: str = "") -> str:
    return (f"{extra}model_cache_file=model.gguf|{MODEL}|{MODEL}|{left}\n"
            f"model_cache_file=mmproj.gguf|{PROJECTOR}|{PROJECTOR}|0\nmodel_cache_bytes={CACHED}\n"
            f"model_cache_released_bytes={CACHED - left}\nmodel_cache_left_bytes={left}\n"
            f"model_cache_release={result or ('done' if left == 0 else 'partial')}\n")


VNC = ("desktop_process=Xtigervnc|virtual|:2|tester|4321|63008768\n"
       "desktop_process=xfwm4|display_or_compositor|:2|tester|4400|20480000\ndesktop_processes=2\n"
       "login=tester|pts/0|remote\nlogin=tester|:2|local\nlogins=2\n")
RELEASE_PROMPT = (rf"type RELEASE to give back the page cache of the two verified model files \({CACHED} B measured; "
                  r"nothing else is touched\), WAIT to wait for memory \(at most 6 s\), or press Enter to stop: ")
WAIT_PROMPT = r"type WAIT to wait for memory \(at most 6 s; a fresh reading every 1 s\), or press Enter to stop: "


def device(blank: Blank, memory: str = SHORT_FREE, cache: str | None = None, host: str = VNC) -> Blank:
    chat_ready(blank, UNQUALIFIED)
    blank.fixture("meminfo", memory)
    blank.fixture("aid.measure", measured() if cache is None else cache)
    blank.fixture("aid.host", host)
    return blank


def aid_calls(launch: Blank) -> list[str]:
    return (launch.tmp / "aid.log").read_text().splitlines()


def the_two_files(launch: Blank) -> str:
    return f"{launch.prefix}/assets/models/lfm3-vl/model.gguf {launch.prefix}/assets/models/lfm3-vl/mmproj.gguf"


def never_touched_anything_else(launch: Blank, text: str) -> None:
    assert not any(call.startswith("sudo") for call in launch.calls()), launch.calls()
    assert set(launch.calls()) <= {"systemctl is-active display-manager"}, launch.calls()  # read, never changed
    for call in aid_calls(launch):  # the aid is only ever asked about the two verified files, or to read the device
        assert call in (f"cache-measure {the_two_files(launch)}", f"cache-release {the_two_files(launch)}",
                        f"host --proc {launch.tmp}/proc"), call
    for never in ("type CLOSE", "type PREPARE", "drop_caches"):
        assert never not in text, never


def test_not_ready_names_what_limits_and_what_holds_the_memory_and_changes_nothing(blank: Blank) -> None:
    launch = device(blank)
    terminal = Terminal(launch)
    assert terminal.wait_for(rf"NOT READY: MemFree 4096000000 B is below the launch floor {FLOOR} B"), terminal.text()
    assert terminal.wait_for(RELEASE_PROMPT), terminal.text()
    terminal.type("")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert f"The figure that limits most: MemFree, 4096000000 B; it needs at least {FLOOR} B, and is {FLOOR - 4096000000} B short." in text
    assert ("MemFree does not count the page cache: 2662400000 B of this device's memory is cache or otherwise "
            "reclaimable (MemAvailable - MemFree, the same reading)") in text
    assert (f"The two model files this launcher has just verified hold {CACHED} B of the page cache (measured now; "
            "nothing was changed)") in text
    assert (f"Giving that back can raise MemFree by at most {CACHED} B; it is {FLOOR - 4096000000} B short, so "
            "that alone would not be enough") in text
    assert ("Also running on this device: Xtigervnc on display :2, a virtual desktop that no display manager owns "
            "(owner tester, process 4321, 63008768 B resident)") in text
    assert "xfwm4 on display :2 (owner tester, process 4400, 20480000 B resident)" in text
    assert ("The launcher stops none of them and does not judge them: whether a desktop stays is its owner's "
            "decision") in text
    assert "Logged in: 2 (tester on pts/0, remote; tester on :2, local)." in text
    assert "STOP: not ready: MemFree 4096000000 B is below the launch floor" in text and "The camera was not opened." in text
    assert aid_calls(launch) == [f"cache-measure {the_two_files(launch)}", f"host --proc {launch.tmp}/proc"]
    never_touched_anything_else(launch, text)  # (the desktop's state was read, as for every launch with visual chat)
    assert launch.nothing_started() and launch.observations() == []


def test_release_typed_gives_back_only_the_two_files_reads_again_and_start_is_still_the_operators(blank: Blank) -> None:
    launch = device(blank, cache=measured(MODEL + 600_000_000, PROJECTOR))  # 1.85 GB cached: more than the shortage
    launch.fixture("aid.release", released().replace(f"|{MODEL}|{MODEL}|", f"|{MODEL}|{MODEL + 600_000_000}|"))
    launch.fixture("aid.meminfo-after", AFTER_RELEASE)  # what the kernel then reports: the pages are free
    terminal = Terminal(launch)
    assert terminal.wait_for(r"type RELEASE to give back the page cache of the two verified model files \(1850000000 B measured; "
                             r"nothing else is touched\), WAIT to wait for memory \(at most 6 s\), or press Enter to stop: "), terminal.text()
    assert "that alone would not be enough" not in terminal.text()
    terminal.type("RELEASE")
    assert terminal.wait_for(rf"Released: {CACHED} B of the two model files' page cache\. None of it is left in the cache\."), terminal.text()
    assert terminal.wait_for(r"Read again after the release: MemFree is 5836800000 B \(it was 4096000000 B\)\."), terminal.text()
    assert terminal.wait_for(r"READY: memory is sufficient for this launch on a fresh reading \(MemFree 5836800000 B"), terminal.text()
    assert launch.nothing_started()  # ready is not started: the address and START are still asked for
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): ")
    terminal.type(SUB_URL)
    assert terminal.wait_for(r"type START to open the camera now, or press Enter to stop without opening it: ")
    assert launch.nothing_started()
    terminal.type("START")
    assert terminal.wait_for(r"Features this run started with:", 30), terminal.text()
    terminal.interrupt()
    terminal.finish()
    text = terminal.text()
    (observation,) = launch.observations()
    record = (observation / "launch.txt").read_text().splitlines()
    assert f"model_cache_release=typed result=done released_bytes={CACHED} left_bytes=0" in record
    assert "history=validation" in record  # the launch is what it was: this build's chat is a validation run
    assert aid_calls(launch) == [f"cache-measure {the_two_files(launch)}", f"host --proc {launch.tmp}/proc",
                                 f"cache-release {the_two_files(launch)}"]  # one release, of exactly the two files
    assert ("The model files' page cache that was released refills by itself when they are next read: nothing is "
            "to be restored") in " ".join(text.split())
    never_touched_anything_else(launch, text)


def test_a_release_that_is_not_enough_says_so_and_only_a_typed_wait_goes_on(blank: Blank) -> None:
    launch = device(blank)
    launch.fixture("aid.release", released())
    launch.fixture("aid.meminfo-after", STILL_SHORT)
    terminal = Terminal(launch)
    assert terminal.wait_for(RELEASE_PROMPT), terminal.text()
    terminal.type("RELEASE")
    assert terminal.wait_for(r"Read again after the release: MemFree is 4505600000 B \(it was 4096000000 B\)\."), terminal.text()
    assert terminal.wait_for(rf"Still NOT READY: MemFree 4505600000 B is below the launch floor {FLOOR} B"), terminal.text()
    assert terminal.wait_for(WAIT_PROMPT), terminal.text()
    terminal.type("")  # not typed: nothing goes on by itself
    assert terminal.finish() == 1
    text = terminal.text()
    assert "STOP: not ready: MemFree 4505600000 B is below the launch floor" in text and "The camera was not opened." in text
    assert aid_calls(launch).count(f"cache-release {the_two_files(launch)}") == 1  # not asked a second time
    assert "type RELEASE" not in text.split("Still NOT READY")[1]  # and not offered a second time
    never_touched_anything_else(launch, text)
    assert launch.nothing_started() and launch.observations() == []


def test_after_a_release_that_was_not_enough_a_typed_wait_returns_to_ready_when_memory_recovers(blank: Blank) -> None:
    launch = device(blank)
    launch.fixture("aid.release", released())
    launch.fixture("aid.meminfo-after", STILL_SHORT)
    terminal = Terminal(launch)
    assert terminal.wait_for(RELEASE_PROMPT), terminal.text()
    terminal.type("RELEASE")
    assert terminal.wait_for(WAIT_PROMPT), terminal.text()
    terminal.type("WAIT")
    assert terminal.wait_for(r"Waiting for memory, at most 6 s"), terminal.text()
    launch.fixture("meminfo", AFTER_RELEASE)
    assert terminal.wait_for(r"READY: memory is sufficient for this launch on a fresh reading \(MemFree 5836800000 B", 20), terminal.text()
    assert terminal.wait_for(r"camera SUB-stream URL \(hidden, never saved\): ")
    terminal.type("")
    assert terminal.finish() == 1 and launch.nothing_started()


@pytest.mark.parametrize("case", ["partial", "refused", "unreadable"])
def test_a_partial_or_failed_release_is_said_with_its_numbers_and_nothing_is_tried_in_its_place(blank: Blank,
                                                                                               case: str) -> None:
    launch = device(blank)
    if case == "partial":
        launch.fixture("aid.release", released(left=120_000_000))
        expected = (rf"Released: {CACHED - 120_000_000} B of the two model files' page cache; 120000000 B of them is "
                    r"still cached \(the kernel keeps a page that is in use or not yet written to the disk\)\. Nothing was forced\.")
        result = f"model_cache_release=typed result=partial released_bytes={CACHED - 120_000_000} left_bytes=120000000"
    elif case == "refused":
        launch.fixture("aid.release", released(left=MODEL, result="failed:model.gguf",
                                               extra="model_cache_advice_failed=model.gguf:ESPIPE\n"))
        launch.fixture("aid.release.rc", "3\n")
        expected = (rf"The release did not work as asked \(model\.gguf: ESPIPE\): {PROJECTOR} B was given back and "
                    rf"{MODEL} B is still cached\. Nothing else is tried in its place, and nothing else was touched\.")
        result = f"model_cache_release=typed result=failed released_bytes={PROJECTOR} left_bytes={MODEL}"
    else:
        launch.fixture("aid.release", "an unexpected line\n")
        launch.fixture("aid.release.rc", "1\n")
        expected = (r"The release did not work as asked \(no result was reported\): unknown B was given back and "
                    r"unknown B is still cached\. Nothing else is tried in its place, and nothing else was touched\.")
        result = "model_cache_release=typed result=failed released_bytes=unknown left_bytes=unknown"
    terminal = Terminal(launch)  # the memory reading does not change: the launch stays short
    assert terminal.wait_for(RELEASE_PROMPT), terminal.text()
    terminal.type("RELEASE")
    assert terminal.wait_for(expected), terminal.text()
    assert terminal.wait_for(r"Read again after the release: MemFree is 4096000000 B \(it was 4096000000 B\)\."), terminal.text()
    assert terminal.wait_for(WAIT_PROMPT), terminal.text()
    terminal.type("")
    assert terminal.finish() == 1
    assert aid_calls(launch).count(f"cache-release {the_two_files(launch)}") == 1
    never_touched_anything_else(launch, terminal.text())
    assert launch.nothing_started() and launch.observations() == [] and result  # (no launch: no record to hold it)


@pytest.mark.parametrize("case", ["nothing_cached", "below_the_floor_of_what_is_worth_it", "memfree_is_not_what_is_short",
                                  "not_measured", "a_desktop_is_the_blocker"])
def test_release_is_offered_only_where_it_can_help(blank: Blank, case: str) -> None:
    memory, cache = SHORT_FREE, measured()
    if case == "nothing_cached":
        cache = measured(0, 0)
    elif case == "below_the_floor_of_what_is_worth_it":
        cache = measured(11, 0)  # a few bytes of a file are no remedy
    elif case == "memfree_is_not_what_is_short":
        memory = IN_USE_SHORT
    elif case == "not_measured":
        cache = "model_cache_unreadable=model.gguf:EACCES\nmodel_cache_bytes=0\nmodel_cache=failed:model.gguf\n"
    launch = device(blank, memory, cache)
    if case == "not_measured":
        launch.fixture("aid.measure.rc", "3\n")
    if case == "a_desktop_is_the_blocker":
        launch.fixture("desktop", "active\n")
    terminal = Terminal(launch)
    if case == "a_desktop_is_the_blocker":
        assert terminal.finish() == 1
    else:
        assert terminal.wait_for(WAIT_PROMPT), terminal.text()
        terminal.type("")
        assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert "type RELEASE" not in text and "cache-release" not in "\n".join(aid_calls(launch))
    if case == "nothing_cached":
        assert "The two model files this launcher has just verified hold 0 B of the page cache" in text
    elif case == "memfree_is_not_what_is_short":
        assert "The figure that limits most: memory in use (MemTotal - MemAvailable)" in text
        assert "page cache counts as available, so giving any of it back would not change this figure" in text
    elif case == "not_measured":
        assert "The model files' share of the page cache could not be measured (model.gguf: EACCES); nothing was changed" in text
    elif case == "a_desktop_is_the_blocker":
        assert "NOT READY: visual chat needs a headless session, and the desktop (display-manager) is active" in text
        assert "Also running on this device: Xtigervnc on display :2" in text  # still said, still read only
    never_touched_anything_else(launch, text)
    assert launch.nothing_started() and launch.observations() == []


def test_a_typed_word_that_is_not_offered_starts_nothing(blank: Blank) -> None:
    launch = device(blank, cache=measured(0, 0))
    terminal = Terminal(launch)
    assert terminal.wait_for(WAIT_PROMPT), terminal.text()
    terminal.type("RELEASE")  # not offered here: it is no command
    assert terminal.finish() == 1
    assert "STOP: not ready" in terminal.text() and "cache-release" not in "\n".join(aid_calls(launch))
    assert launch.nothing_started()


def test_a_headless_device_with_nothing_else_running_says_so(blank: Blank) -> None:
    launch = device(blank, host="desktop_processes=0\nlogins=1\nlogin=tester|pts/0|remote\n")
    terminal = Terminal(launch)
    assert terminal.wait_for(RELEASE_PROMPT), terminal.text()
    terminal.type("")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert "No X, VNC or compositor process is running on this device." in text
    assert "Logged in: 1 (tester on pts/0, remote)." in text
    launch.fixture("aid.host", "desktop_processes=unread\nlogins=unread\n")
    terminal = Terminal(launch)
    assert terminal.wait_for(RELEASE_PROMPT), terminal.text()
    terminal.type("")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert "Which desktop processes run on this device could not be read." in text
    assert "Who is logged in could not be read." in text


def test_a_core_monitoring_launch_measures_no_model_file_and_offers_no_release(blank: Blank) -> None:
    """Core monitoring verifies no model file and loads none: there is nothing of its own to give back."""
    launch = blank
    record = launch.core_ready()
    launch.fixture("meminfo", f"MemTotal: {TOTAL} kB\nMemFree: 2000000 kB\nMemAvailable: 6600000 kB\n")
    terminal = Terminal(launch, "--device-artifacts", str(record))
    assert terminal.wait_for(WAIT_PROMPT), terminal.text()
    terminal.type("")
    assert terminal.finish() == 1
    assert "type RELEASE" not in terminal.text() and not (launch.tmp / "aid.log").read_text()


def test_the_check_says_what_the_two_files_hold_and_which_desktops_run_and_changes_nothing(blank: Blank) -> None:
    launch = device(blank)
    check = launch.check()
    assert check.returncode == 0, said(check)
    lines = check.stdout.splitlines()
    assert f"model_files_page_cache_bytes={CACHED} (the two model files this check has just verified; measured, nothing changed)" in lines
    assert ("desktop_processes=2 (Xtigervnc on display :2, virtual, owner tester, 63008768 B resident; xfwm4 on "
            "display :2, owner tester, 20480000 B resident; read only: the launcher stops none)") in lines
    assert "logins=2" in lines
    assert aid_calls(launch) == [f"cache-measure {the_two_files(launch)}", f"host --proc {launch.tmp}/proc"]
    never_touched_anything_else(launch, check.stdout)


class RealAid(Blank):
    """The same device with the package's own lib/startup_aid.py, as shipped: only the process table it reads is the
    synthetic device's (an empty one)."""

    STAND_IN_AID = False


@pytest.fixture
def real(tmp_path: Path):
    status = Path("/proc/self/status")
    if not status.exists() or not re.search(r"^THP_enabled:\s*1$", status.read_text(), re.M):
        pytest.skip("the launcher requires transparent huge pages enabled for the shell (Linux)")
    device_ = RealAid(tmp_path)
    yield device_
    device_.end_terminals()


def test_the_shipped_aid_runs_through_the_launcher_on_the_two_verified_files(real: RealAid) -> None:
    """The wiring, with the real helper: it is given exactly the two files, measures them (a few bytes: the synthetic
    files), reads the synthetic process table, and the launcher says what it found. No release is offered for a few
    bytes, and none is made."""
    chat_ready(real, UNQUALIFIED)
    real.fixture("meminfo", SHORT_FREE)
    terminal = Terminal(real)
    assert terminal.wait_for(WAIT_PROMPT), terminal.text()
    terminal.type("")
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    found = re.search(r"The two model files this launcher has just verified hold (\d+) B of the page cache", text)
    assert found and 0 <= int(found.group(1)) <= len(b"model") + len(b"mmproj"), text
    assert "No X, VNC or compositor process is running on this device." in text
    assert "type RELEASE" not in text and real.nothing_started()


# ---------------------------------------------------------------- the llama-server path: the operator's own setting


OTHER_BUILD = '#!/bin/bash\necho "version: 0.7.0-dev (build 1, commit aaaaaaaaa)"\n'


def own_setting(launch: Blank, path: Path) -> None:
    done = launch.run("configure.sh", "--set", f"LLAMA_SERVER={path}", package=launch.installed)
    assert done.returncode == 0, said(done)


def stopped(launch: Blank) -> str:
    terminal = Terminal(launch)
    assert terminal.finish() == 1
    text = " ".join(terminal.text().split())
    assert "The camera was not opened." in text and launch.nothing_started() and launch.observations() == []
    return text


def test_another_build_at_the_operators_own_path_is_said_as_that_and_the_installations_own_build_is_named(
        blank: Blank) -> None:
    """The setting points at another llama.cpp build while the installation's own build is the pinned one. Before,
    the only advice was to build (53 minutes on the reference device). Now the path is named as the operator's own
    setting and the installation's own build as what it is; nothing is switched."""
    launch = device(blank)
    other = launch.tmp / "my builds" / "llama-server"
    launch.script(other, OTHER_BUILD)
    own_setting(launch, other)
    text = stopped(launch)
    site = launch.data / "config/site.conf"
    own = launch.prefix / "assets/llama.cpp/build/bin/llama-server"
    assert (f"STOP: {other} is not the llama.cpp build this package needs (it reports commit 'aaaaaaaaa', the pinned "
            f"one is ") in text
    assert f"That path is your own setting (LLAMA_SERVER in {site})." in text
    assert (f"The installation's own build, {own}, reports the pinned commit: to use it, remove the LLAMA_SERVER line "
            f"from {site}. No path is switched for you.") in text
    assert "build-llama.sh" not in text.split("is not the llama.cpp build this package needs")[1]  # no 53-minute advice
    assert f"LLAMA_SERVER={other}" in site.read_text()  # the setting is as the operator wrote it
    assert aid_calls(launch) == []  # it stopped before memory was looked at


def test_nothing_at_the_operators_own_path_is_said_with_what_the_installation_itself_holds(blank: Blank) -> None:
    launch = device(blank)
    absent = launch.tmp / "my builds" / "llama-server"
    own_setting(launch, absent)
    text = stopped(launch)
    site = launch.data / "config/site.conf"
    assert f"asset llama_server: MISSING ({absent})" in text
    assert (f"llama-server: nothing is at {absent}. That path is your own setting (LLAMA_SERVER in {site}). The "
            f"installation's own build, {launch.prefix}/assets/llama.cpp/build/bin/llama-server, reports the pinned "
            "commit") in text
    assert "STOP: an asset is missing or is not the pinned file (above)." in text


def test_an_own_path_with_no_pinned_build_anywhere_still_names_the_build_step(blank: Blank) -> None:
    launch = device(blank)
    other = launch.tmp / "my builds" / "llama-server"
    launch.script(other, OTHER_BUILD)
    own_setting(launch, other)
    launch.fixture("llama.commit", "bbbbbbbbb\n")  # the installation's own build (a stand-in) is another one too
    own = launch.prefix / "assets/llama.cpp/build/bin/llama-server"
    text = stopped(launch)
    assert f"The installation's own build, {own}, reports commit 'bbbbbbbbb', which is not the pinned one either." in text
    assert text.rstrip().split("which is not the pinned one either.")[1].startswith(f" Run: bash {launch.installed}/build-llama.sh")


def test_a_file_that_cannot_be_run_at_the_path_is_said_as_that(blank: Blank) -> None:
    launch = device(blank)
    other = launch.tmp / "my builds" / "llama-server"
    launch.script(other, OTHER_BUILD)
    other.chmod(0o644)
    own_setting(launch, other)
    text = stopped(launch)
    assert f"STOP: {other} is not the llama.cpp build this package needs (it reports commit 'none'" in text
    assert "It is not a program this account can run (no execute permission)." in text


def test_the_installations_own_place_with_another_build_says_what_it_always_said(blank: Blank) -> None:
    """No setting of the operator's: the message is the accepted one, word for word."""
    launch = device(blank)
    own = launch.prefix / "assets/llama.cpp/build/bin/llama-server"
    launch.script(own, OTHER_BUILD)
    text = stopped(launch)
    assert (f"STOP: {own} is not the llama.cpp build this package needs (it reports commit 'aaaaaaaaa', the pinned one "
            "is ") in text
    assert text.split("the pinned one is ")[1].split(")", 1)[1].startswith(f". Run: bash {launch.installed}/build-llama.sh")
    assert "your own setting" not in text
