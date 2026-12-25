"""Where the operator tools' private results may lie, for tests (beta.2 fix15).

``operator_check`` takes a private result only from a ``sentinel-operator-*`` folder under its ``OUTPUT_ROOT``, which
is ``/tmp``. The tests of the operator check and of step 4 write theirs under pytest's temporary folder. That folder
is under ``/tmp`` by default, and is not when ``--basetemp`` names another place: with the temporary folder on another
drive every such run ended ``refused`` (67 tests of the two files, in the first full suite that was run that way).

The session's base temporary folder then stands for ``/tmp``: every ``tmp_path`` lies under it, as every one lies
under ``/tmp`` by default. Nothing changes where the temporary folder is under ``/tmp`` already, and a test that sets
``OUTPUT_ROOT`` itself still decides it.
"""
from __future__ import annotations

from pathlib import Path

_AS_WRITTEN: dict[str, Path] = {}  # the tool's own OUTPUT_ROOT, by module name, as it was before any test changed it


def results_under_this_sessions_temp(module, monkeypatch, tmp_path_factory) -> None:
    """Point ``module.OUTPUT_ROOT`` at pytest's base temporary folder for this test, unless that folder already lies
    under it."""
    _AS_WRITTEN.setdefault(module.__name__, module.OUTPUT_ROOT)  # (every change of a test is undone when it ends)
    base = tmp_path_factory.getbasetemp().resolve()
    if not base.is_relative_to(module.OUTPUT_ROOT.resolve()):
        monkeypatch.setattr(module, "OUTPUT_ROOT", base)


def output_root_as_written(module) -> Path:
    """The tool's own ``OUTPUT_ROOT``: what it uses outside these tests, whatever this session substituted."""
    return _AS_WRITTEN[module.__name__]
