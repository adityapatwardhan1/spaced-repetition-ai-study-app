import json
import os
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).parent
FIXTURES = TESTS_DIR / "fixtures"
GOLDEN = TESTS_DIR / "golden"


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture(scope="session")
def built_docs(tmp_path_factory) -> dict[str, Path]:
    """Binary fixture documents, generated once per session."""
    from tests import _docgen

    out = tmp_path_factory.mktemp("docs")
    return {
        "docx": _docgen.build_docx(out / "probability.docx"),
        "odt": _docgen.build_odt(out / "linear-algebra.odt"),
        "pdf": _docgen.build_pdf(out / "optimization.pdf"),
        "scanned_pdf": _docgen.build_scanned_pdf(out / "scanned.pdf"),
    }


@pytest.fixture(scope="session")
def golden():
    """Compare against a committed golden file, or rewrite it when asked.

    Run `UPDATE_GOLDEN=1 pytest` after an intentional parser change, then read
    the diff before committing it.
    """
    update = os.environ.get("UPDATE_GOLDEN") == "1"

    def _check(name: str, actual) -> None:
        path = GOLDEN / f"{name}.json"
        serialized = json.dumps(actual, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        if update or not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(serialized, encoding="utf-8")
            if not update:
                pytest.fail(f"Golden file {path.name} was missing; it has been written.")
            return
        expected = json.loads(path.read_text(encoding="utf-8"))
        assert actual == expected, (
            f"Output drifted from golden file {path.name}. "
            "Re-run with UPDATE_GOLDEN=1 if the change is intended."
        )

    return _check


@pytest.fixture
def no_fuzz_scheduler(monkeypatch):
    """FSRS with interval fuzzing off, so scheduling assertions are exact."""
    from fsrs import Scheduler

    from app.config import settings
    from app.scheduling import fsrs

    scheduler = Scheduler(
        desired_retention=settings.fsrs_desired_retention,
        maximum_interval=settings.fsrs_maximum_interval,
        enable_fuzzing=False,
    )
    monkeypatch.setattr(fsrs, "get_scheduler", lambda: scheduler)
    return scheduler
