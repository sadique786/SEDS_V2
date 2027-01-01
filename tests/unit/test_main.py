"""Isolated tests for the ``python -m app.main`` command.

Every test runs in a temporary folder with its own configuration, database
and evidence directory. No test loads YOLO weights or writes to the project's
database, captures or logs.
"""

import json
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import cv2
import numpy as np
import pytest

from app import main as app_main
from app.models import DetectionEvent
from database.analytics_manager import AnalyticsManager
from database.database_manager import DatabaseManager
from detection import detection_service, yolo_detector
from storage.evidence_manager import EvidenceManager


PROJECT_ROOT = Path(__file__).resolve().parents[2]

ELEPHANT_A = ("elephant", 0.932)
ELEPHANT_B = ("elephant", 0.918)
ALMOST_ELEPHANT = ("elephant", 0.849)
SPORTS_BALL = ("sports ball", 0.585)

LEGACY_TABLE_SQL = """
CREATE TABLE detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    object_class TEXT NOT NULL,
    confidence REAL NOT NULL,
    image_path TEXT
)
"""


class _FakeYOLO:
    """Stand in for the YOLODetector class and count how often it is built."""

    def __init__(self):
        self.detections = ()
        self.error = None
        self.created = 0

    def __call__(self):
        self.created += 1
        return self

    def detect(self, image_path):
        if self.error is not None:
            raise self.error
        return [
            DetectionEvent(f"time-{number}", object_class, confidence, image_path)
            for number, (object_class, confidence) in enumerate(self.detections)
        ]


@pytest.fixture(autouse=True)
def project_folder(tmp_path, monkeypatch):
    """Run in a temporary project folder that has only a configuration."""
    monkeypatch.chdir(tmp_path)
    Path("config").mkdir()
    Path("config/config.yaml").write_text(
        "detection:\n"
        "  confidence_threshold: 0.85\n"
        "  target_classes:\n"
        "    - elephant\n"
    )
    for module in (app_main, detection_service):
        monkeypatch.setattr(
            module, "setup_logger", lambda: logging.getLogger("SEDS.test_main")
        )
    return tmp_path


@pytest.fixture(autouse=True)
def yolo(monkeypatch):
    fake = _FakeYOLO()
    monkeypatch.setattr(yolo_detector, "YOLODetector", fake)
    return fake


@pytest.fixture
def image():
    assert cv2.imwrite("input.png", np.zeros((8, 8, 3), dtype=np.uint8))
    return "input.png"


@pytest.fixture
def run(image):
    """Run the command on the test image with a trial database and folder."""
    def run_command(image_path=image):
        return app_main.main([
            "--image", str(image_path),
            "--db", "trial/test.db",
            "--evidence-dir", "trial/evidence",
        ])

    return run_command


def _trial_rows():
    return DatabaseManager("trial/test.db").get_all_detections()


def _trial_metadata_files():
    return list(Path("trial/evidence").rglob("*.json"))


# --- Without --image ---------------------------------------------------------


def test_start_up_without_image_is_unchanged(capsys, yolo):
    assert app_main.main([]) is None

    line = "=" * 60
    assert capsys.readouterr().out == (
        f"{line}\n🐘 Smart Elephant Detection System v2\n{line}\n"
        "\nSystem initialized successfully\n"
        "Configuration loaded\n"
        "Logger initialized\n"
        "Database connected\n"
        "\nReady for AI detection pipeline.\n"
    )
    assert DatabaseManager("database/seds.db").get_all_detections() == []
    assert yolo.created == 0


@pytest.mark.parametrize(
    "options", [["--db", "x.db"], ["--evidence-dir", "x"]], ids=["db", "evidence"]
)
def test_save_locations_are_refused_without_image(options, capsys):
    with pytest.raises(SystemExit) as stopped:
        app_main.main(options)

    assert stopped.value.code == 2
    assert "need --image" in capsys.readouterr().err
    assert not Path("database").exists()


# --- Results -----------------------------------------------------------------


def test_accepted_detections_are_saved_and_reported(run, yolo, image, capsys):
    yolo.detections = (ELEPHANT_A, SPORTS_BALL, ELEPHANT_B)

    assert run() == 0

    rows = _trial_rows()
    event_id = rows[0][5]
    assert [row[1:] for row in rows] == [
        ("time-0", "elephant", 0.932, image, event_id),
        ("time-2", "elephant", 0.918, image, event_id),
    ]
    [metadata_file] = _trial_metadata_files()
    assert json.loads(metadata_file.read_text())["event_id"] == event_id
    output = capsys.readouterr()
    assert output.out == (
        f"Saved 2 detections as {event_id}\n"
        "  accepted  elephant     0.932\n"
        "  accepted  elephant     0.918\n"
        "  rejected  sports ball  0.585\n"
        "Rule: elephant at 0.85 or higher\n"
        f"Metadata: {metadata_file}\n"
    )
    assert output.err == ""
    assert not Path("database").exists()
    assert not Path("captures").exists()


def test_nothing_accepted_saves_nothing(run, yolo, capsys):
    yolo.detections = (ALMOST_ELEPHANT, SPORTS_BALL)

    assert run() == 0

    assert _trial_rows() == []
    assert not Path("trial/evidence").exists()
    assert capsys.readouterr().out == (
        "No detections accepted. Nothing was saved.\n"
        "  rejected  elephant     0.849\n"
        "  rejected  sports ball  0.585\n"
        "Rule: elephant at 0.85 or higher\n"
    )


def test_image_without_any_detection_is_reported(run, capsys):
    assert run() == 0

    assert capsys.readouterr().out == (
        "No detections accepted. Nothing was saved.\n"
        "Rule: elephant at 0.85 or higher\n"
    )


def test_metadata_failure_keeps_the_rows_and_has_its_own_exit_code(
    run, yolo, capsys, monkeypatch
):
    def fail(self, event_id, metadata):
        raise OSError("disk full")

    monkeypatch.setattr(EvidenceManager, "save_metadata", fail)
    yolo.detections = (ELEPHANT_A,)

    assert run() == 3

    [row] = _trial_rows()
    output = capsys.readouterr()
    assert f"Saved 1 detection as {row[5]}\n" in output.out
    assert "Metadata:" not in output.out
    assert "detections are saved" in output.err
    assert "OSError: disk full" in output.err


def test_default_locations_are_the_ones_the_dashboard_uses(image, yolo):
    yolo.detections = (ELEPHANT_A,)

    assert app_main.main(["--image", image]) == 0

    [row] = AnalyticsManager().get_all_detections()
    assert row[2:4] == ("elephant", 0.932)
    assert Path("database/seds.db").is_file()
    [metadata_file] = Path("captures").rglob("*.json")
    assert metadata_file.stem == row[5]


# --- Errors ------------------------------------------------------------------


@pytest.mark.parametrize("image_path", ["missing.jpg", "config", ""])
def test_missing_image_stops_before_any_database_is_created(
    run, yolo, capsys, image_path
):
    assert run(image_path) == 1

    output = capsys.readouterr()
    assert output.out == ""
    assert output.err == (
        "Nothing was saved. FileNotFoundError: "
        f"Image file not found: {image_path}\n"
    )
    assert not Path("trial").exists()
    assert yolo.created == 0


def test_unreadable_image_saves_nothing(run, yolo, capsys):
    Path("corrupt.jpg").write_bytes(b"this is not an image")

    assert run("corrupt.jpg") == 1

    assert "not a readable image: corrupt.jpg" in capsys.readouterr().err
    assert _trial_rows() == []
    assert not Path("trial/evidence").exists()
    assert yolo.created == 0


def test_detector_error_saves_nothing_and_logs_the_details(
    run, yolo, capsys, caplog
):
    yolo.error = RuntimeError("inference failed")

    with caplog.at_level(logging.ERROR):
        assert run() == 1

    assert capsys.readouterr().err == (
        "Nothing was saved. RuntimeError: inference failed\n"
    )
    assert "Traceback" in caplog.text
    assert _trial_rows() == []
    assert not Path("trial/evidence").exists()


def test_invalid_configuration_saves_nothing(run, yolo, capsys):
    Path("config/config.yaml").write_text("detection: {}\n")

    assert run() == 1

    assert "detection.confidence_threshold" in capsys.readouterr().err
    assert _trial_rows() == []


def test_database_error_saves_no_rows_or_metadata(run, yolo, capsys):
    db = DatabaseManager("trial/test.db")
    with db.connection() as conn:
        conn.execute(
            """
            CREATE TRIGGER fail_second_row
            BEFORE INSERT ON detections
            WHEN NEW.confidence = 0.918
            BEGIN
                SELECT RAISE(ABORT, 'injected row failure');
            END
            """
        )
        conn.commit()
    yolo.detections = (ELEPHANT_A, ELEPHANT_B)

    assert run() == 1

    assert "injected row failure" in capsys.readouterr().err
    assert _trial_rows() == []
    assert not Path("trial/evidence").exists()


# --- Existing databases ------------------------------------------------------


def _create_legacy_database(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(LEGACY_TABLE_SQL)
    conn.execute(
        "INSERT INTO detections VALUES (1, 'old', 'elephant', 0.9, 'old.jpg')"
    )
    conn.commit()
    conn.close()
    return path


@pytest.mark.parametrize(
    ("db_path", "next_step"),
    [
        ("database/seds.db", "python -m app.main"),
        ("trial/test.db", "DatabaseManager"),
    ],
)
def test_outdated_database_is_left_alone(
    image, yolo, capsys, db_path, next_step
):
    database = _create_legacy_database(db_path)
    before = database.read_bytes()

    assert app_main.main(["--image", image, "--db", db_path]) == 1

    assert database.read_bytes() == before
    assert list(database.parent.iterdir()) == [database]
    error = capsys.readouterr().err
    assert f"{db_path} needs an upgrade first. Back it up" in error
    assert next_step in error
    assert yolo.created == 0


def test_start_up_upgrades_the_database_so_the_command_can_use_it(image, yolo):
    _create_legacy_database("database/seds.db")
    yolo.detections = (ELEPHANT_A,)
    assert app_main.main(["--image", image]) == 1

    app_main.main([])

    assert app_main.main(["--image", image]) == 0
    rows = DatabaseManager().get_all_detections()
    assert rows[0] == (1, "old", "elephant", 0.9, "old.jpg", None)
    assert len(rows) == 2


def test_existing_rows_are_kept_when_an_event_is_added(run, yolo):
    DatabaseManager("trial/test.db").insert_detection(
        "old", "elephant", 0.9, "old.jpg", "EVT-old"
    )
    yolo.detections = (ELEPHANT_A,)

    assert run() == 0

    rows = _trial_rows()
    assert rows[0] == (1, "old", "elephant", 0.9, "old.jpg", "EVT-old")
    assert len(rows) == 2


def test_newer_database_is_refused_unchanged(run, yolo, capsys):
    DatabaseManager("trial/test.db")
    conn = sqlite3.connect("trial/test.db")
    conn.execute("PRAGMA user_version = 2")
    conn.commit()
    conn.close()
    before = Path("trial/test.db").read_bytes()

    assert run() == 1

    assert "newer than the supported version" in capsys.readouterr().err
    assert Path("trial/test.db").read_bytes() == before
    assert yolo.created == 0


def test_database_with_an_interrupted_write_is_left_alone(run, yolo, capsys):
    """SQLite must undo the cut-off write, which would change the file."""
    DatabaseManager("trial/test.db").insert_detection(
        "old", "elephant", 0.9, "old.jpg" * 2000, "EVT-old"
    )
    subprocess.run([
        sys.executable, "-c",
        "import os, sqlite3\n"
        "conn = sqlite3.connect('trial/test.db')\n"
        "conn.execute('PRAGMA cache_size = 1')\n"
        "conn.execute('BEGIN')\n"
        "conn.execute('UPDATE detections SET image_path = ?', ('x' * 99999,))\n"
        "os._exit(0)\n",
    ], check=True)
    assert Path("trial/test.db-journal").exists()
    before = Path("trial/test.db").read_bytes()

    assert run() == 1

    error = capsys.readouterr().err
    assert "cannot be checked without changing it" in error
    assert "with any -journal file" in error
    assert Path("trial/test.db").read_bytes() == before
    assert Path("trial/test.db-journal").exists()
    assert yolo.created == 0


# --- As a real process -------------------------------------------------------


def test_exit_code_reaches_the_shell_without_loading_yolo(tmp_path):
    completed = subprocess.run(
        [
            sys.executable, "-X", "importtime",
            "-m", "app.main", "--image", "missing.jpg",
        ],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(PROJECT_ROOT)},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )

    assert completed.returncode == 1
    assert "Image file not found: missing.jpg" in completed.stderr
    assert "detection.detection_service" in completed.stderr
    assert "ultralytics" not in completed.stderr
    assert not (tmp_path / "database").exists()
    assert "Traceback" in (tmp_path / "logs/application.log").read_text()
