"""Some production tests read files from the larger workspace this folder came from (its deliverables, flow and
character-studio folders). When OpenCinema stands alone those folders are not there, so such a test is skipped
with the reason, never passed. Put them beside this folder to run everything."""

from pathlib import Path

import pytest

WORKSPACE = Path(__file__).resolve().parents[2]
NEIGHBOURS = [WORKSPACE / name for name in ("deliverables", "flow", "character-studio", "integrations")]


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(item, call):
    report = yield
    error = call.excinfo.value if call.excinfo else None
    if report.failed and isinstance(error, FileNotFoundError) and error.filename:
        missing = Path(error.filename)
        for folder in NEIGHBOURS:
            if folder in missing.parents and not folder.exists():
                report.outcome = "skipped"
                report.longrepr = (str(item.path), item.location[1] or 0, f"Skipped: needs {folder.name}/ beside OpenCinema")
    return report
