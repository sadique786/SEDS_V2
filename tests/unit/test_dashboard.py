"""Isolated tests for the Streamlit dashboard pages.

Streamlit's AppTest runs each page without a browser or a server. The pages
always read ``database/seds.db`` in the current folder, so every test runs in
a temporary folder. A guard also stops any attempt to open a database outside
that folder, which keeps the project's real database out of reach.
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from database.database_manager import DatabaseManager


DASHBOARD = Path(__file__).resolve().parents[2] / "dashboard"

HOME = "Home.py"
HISTORY = "pages/History.py"
ANALYTICS = "pages/Analytics.py"

NO_DETECTIONS = (
    "No detections in database/seds.db yet. If you expected some, "
    "check that the dashboard was started from the project folder."
)


@pytest.fixture(autouse=True)
def project_folder(tmp_path, monkeypatch):
    """Run in a temporary folder and refuse databases outside it."""
    monkeypatch.chdir(tmp_path)
    allowed = tmp_path.resolve()
    open_database = DatabaseManager.get_connection

    def guarded_open(self):
        path = Path(self.db_path).resolve()
        if not path.is_relative_to(allowed):
            raise AssertionError(f"Test tried to open a database at {path}")
        return open_database(self)

    monkeypatch.setattr(DatabaseManager, "get_connection", guarded_open)
    return tmp_path


@pytest.fixture
def detections():
    """Save two detections, oldest first."""
    db = DatabaseManager()
    db.insert_detection("time-1", "elephant", 0.90, "a.jpg", "EVT-1")
    db.insert_detection("time-2", "elephant", 0.96, "b.jpg", "EVT-2")


def _run(page):
    return AppTest.from_file(str(DASHBOARD / page), default_timeout=30).run()


def _errors(app):
    return [error.value for error in app.exception]


def _messages(app):
    return [message.value for message in app.info]


def _metrics(app):
    return {metric.label: metric.value for metric in app.metric}


# --- No detections -----------------------------------------------------------


@pytest.mark.parametrize("database", ["missing", "empty"])
@pytest.mark.parametrize("page", [HOME, HISTORY, ANALYTICS])
def test_page_explains_that_there_are_no_detections(page, database):
    if database == "empty":
        DatabaseManager()

    app = _run(page)

    assert _errors(app) == []
    assert _messages(app) == [NO_DETECTIONS]
    assert len(app.dataframe) == 0
    assert len(app.get("plotly_chart")) == 0
    if page == HOME:
        assert _metrics(app) == {
            "Total Detections": "0",
            "Average Confidence": "—",
        }


# --- With detections ---------------------------------------------------------


def test_home_shows_total_and_average(detections):
    app = _run(HOME)

    assert _errors(app) == []
    assert _messages(app) == []
    assert _metrics(app) == {
        "Total Detections": "2",
        "Average Confidence": "0.93",
    }


def test_history_lists_newest_detection_first(detections):
    app = _run(HISTORY)

    assert _errors(app) == []
    assert _messages(app) == []
    table = app.dataframe[0].value
    assert list(table.columns) == [
        "ID", "Timestamp", "Object", "Confidence", "Image", "Event ID"
    ]
    assert table.values.tolist() == [
        [2, "time-2", "elephant", 0.96, "b.jpg", "EVT-2"],
        [1, "time-1", "elephant", 0.90, "a.jpg", "EVT-1"],
    ]


def test_analytics_shows_confidence_chart(detections):
    app = _run(ANALYTICS)

    assert _errors(app) == []
    assert _messages(app) == []
    assert len(app.get("plotly_chart")) == 1


# --- Safety ------------------------------------------------------------------


def test_database_outside_the_temporary_folder_is_never_opened(
    tmp_path_factory, monkeypatch
):
    # A second temporary folder stands in for the real project folder.
    elsewhere = tmp_path_factory.mktemp("elsewhere")
    monkeypatch.chdir(elsewhere)

    app = _run(HOME)

    assert len(app.exception) == 1
    assert "Test tried to open a database" in app.exception[0].value
    assert not (elsewhere / "database" / "seds.db").exists()
