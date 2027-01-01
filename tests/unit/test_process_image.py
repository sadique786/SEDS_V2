"""Isolated tests for DetectionService.process_image().

Every test uses a temporary image, database and evidence directory. No test
loads YOLO weights or writes to the project's database, captures or logs.
"""

import json
import logging
from pathlib import Path
import sqlite3
import subprocess
import sys
from uuid import UUID

import cv2
import numpy as np
import pytest

from app.models import (
    DetectionEvent,
    ImageProcessingResult,
    ImageProcessingStatus,
)
from database.database_manager import DatabaseManager, DuplicateEventError
from decision.event_manager import EventManager
from decision.rules_engine import RulesEngine
from detection import detection_service, yolo_detector
from detection.detection_service import DetectionService
from storage.evidence_manager import EvidenceManager


PROJECT_ROOT = Path(__file__).resolve().parents[2]

ELEPHANT_A = ("elephant", 0.93)
ELEPHANT_B = ("elephant", 0.88)
WEAK_ELEPHANT = ("elephant", 0.40)
DEER = ("deer", 0.99)


class _FakeDetector:
    def __init__(self, *detections, error=None):
        self.detections = detections
        self.error = error
        self.received = []

    def detect(self, image_path):
        self.received.append(image_path)
        if self.error is not None:
            raise self.error
        return [
            DetectionEvent(f"time-{number}", object_class, confidence, image_path)
            for number, (object_class, confidence) in enumerate(self.detections)
        ]


class _FixedEventManager:
    def __init__(self, event_id):
        self.event_id = event_id

    def create_event_id(self):
        return self.event_id


class _Recorder:
    """Wrap a collaborator and log calls to one method in a shared list."""

    def __init__(self, target, method, calls):
        self._target = target
        self._method = method
        self._calls = calls

    def __getattr__(self, name):
        attribute = getattr(self._target, name)
        if name != self._method:
            return attribute

        def recorded(*args, **kwargs):
            self._calls.append(name)
            return attribute(*args, **kwargs)

        return recorded


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    """Keep relative paths and log output away from the project."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        detection_service,
        "setup_logger",
        lambda: logging.getLogger("SEDS.test_process_image"),
    )


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "input.png"
    assert cv2.imwrite(str(path), np.zeros((8, 8, 3), dtype=np.uint8))
    return str(path)


@pytest.fixture
def db(tmp_path):
    return DatabaseManager(tmp_path / "data" / "test.db")


@pytest.fixture
def evidence_dir(tmp_path):
    return tmp_path / "evidence"


@pytest.fixture
def make_service(db, evidence_dir):
    def make(*detections, **overrides):
        collaborators = {
            "db": db,
            "detector": _FakeDetector(*detections),
            "rules": RulesEngine(threshold=0.85, target_classes=["elephant"]),
            "event_manager": EventManager(),
            "evidence_manager": EvidenceManager(base_dir=evidence_dir),
        }
        collaborators.update(overrides)
        return DetectionService(**collaborators)

    return make


def _files(directory):
    return [path for path in directory.rglob("*") if path.is_file()]


# --- Successful processing ---------------------------------------------------


def test_accepted_detections_are_saved_under_one_event(
    make_service, image, db, evidence_dir
):
    result = make_service(ELEPHANT_A, DEER, ELEPHANT_B).process_image(image)

    assert isinstance(result, ImageProcessingResult)
    assert result.status is ImageProcessingStatus.SAVED
    assert result.metadata_error is None
    assert [e.confidence for e in result.accepted] == [0.93, 0.88]
    assert {e.event_id for e in result.accepted} == {result.event_id}
    assert [row[1:] for row in db.get_all_detections()] == [
        ("time-0", "elephant", 0.93, image, result.event_id),
        ("time-2", "elephant", 0.88, image, result.event_id),
    ]
    assert _files(evidence_dir) == [result.metadata_path]


def test_rejected_detections_are_returned_but_never_persisted(
    make_service, image, db
):
    result = make_service(
        ELEPHANT_A, DEER, WEAK_ELEPHANT
    ).process_image(image)

    assert [(e.object_class, e.confidence) for e in result.rejected] == [
        DEER,
        WEAK_ELEPHANT,
    ]
    assert all(e.event_id == "" for e in result.rejected)
    assert len(db.get_all_detections()) == 1
    metadata_text = result.metadata_path.read_text()
    assert "deer" not in metadata_text
    assert "0.4" not in metadata_text


def test_metadata_describes_only_the_accepted_group(make_service, image):
    result = make_service(ELEPHANT_B, ELEPHANT_A, DEER).process_image(image)

    assert result.metadata_path.name == f"{result.event_id}.json"
    assert json.loads(result.metadata_path.read_text()) == {
        "event_id": result.event_id,
        "image_path": image,
        "animals_detected": 2,
        "max_confidence": 0.93,
        "detections": [
            {
                "timestamp": "time-0",
                "object_class": "elephant",
                "confidence": 0.88,
            },
            {
                "timestamp": "time-1",
                "object_class": "elephant",
                "confidence": 0.93,
            },
        ],
    }


def test_event_id_keeps_prefix_and_uses_a_full_uuid(make_service, image):
    service = make_service(ELEPHANT_A)

    first = service.process_image(image).event_id
    second = service.process_image(image).event_id

    assert first != second
    for event_id in (first, second):
        prefix, _, unique_part = event_id.partition("-")
        assert prefix == "EVT"
        assert str(UUID(unique_part)) == unique_part


def test_one_batch_insert_happens_before_the_metadata_write(
    make_service, image, db, evidence_dir
):
    calls = []
    service = make_service(
        ELEPHANT_A,
        ELEPHANT_B,
        db=_Recorder(db, "insert_detections", calls),
        evidence_manager=_Recorder(
            EvidenceManager(base_dir=evidence_dir), "save_metadata", calls
        ),
    )

    service.process_image(image)

    assert calls == ["insert_detections", "save_metadata"]


def test_path_objects_are_accepted(make_service, image, db):
    detector = _FakeDetector(ELEPHANT_A)

    result = make_service(detector=detector).process_image(Path(image))

    assert result.status is ImageProcessingStatus.SAVED
    assert detector.received == [image]
    assert db.get_all_detections()[0][4] == image


# --- Nothing accepted --------------------------------------------------------


@pytest.mark.parametrize(
    "detections", [(), (DEER, WEAK_ELEPHANT)], ids=["none", "all-rejected"]
)
def test_no_accepted_detections_creates_nothing(
    make_service, image, db, evidence_dir, detections
):
    class UnexpectedEventManager:
        def create_event_id(self):
            raise AssertionError("no event ID should be created")

    result = make_service(
        *detections, event_manager=UnexpectedEventManager()
    ).process_image(image)

    assert result.status is ImageProcessingStatus.NO_ACCEPTED_DETECTIONS
    assert result.event_id is None
    assert result.accepted == ()
    assert len(result.rejected) == len(detections)
    assert result.metadata_path is None
    assert result.metadata_error is None
    assert db.get_all_detections() == []
    assert not evidence_dir.exists()


# --- Failures before anything is saved ---------------------------------------


def _assert_nothing_saved(db, evidence_dir):
    assert db.get_all_detections() == []
    assert not evidence_dir.exists()


def test_missing_image_is_raised_before_detection(
    make_service, tmp_path, db, evidence_dir
):
    detector = _FakeDetector(ELEPHANT_A)

    with pytest.raises(FileNotFoundError, match="missing.jpg"):
        make_service(detector=detector).process_image(tmp_path / "missing.jpg")

    assert detector.received == []
    _assert_nothing_saved(db, evidence_dir)


def test_unreadable_image_is_raised_not_reported_as_empty(
    make_service, tmp_path, db, evidence_dir
):
    corrupt = tmp_path / "corrupt.jpg"
    corrupt.write_bytes(b"this is not an image")
    detector = _FakeDetector()

    with pytest.raises(ValueError, match="not a readable image"):
        make_service(detector=detector).process_image(corrupt)

    assert detector.received == []
    _assert_nothing_saved(db, evidence_dir)


def test_detector_error_propagates(make_service, image, db, evidence_dir):
    detector = _FakeDetector(error=RuntimeError("inference failed"))

    with pytest.raises(RuntimeError, match="inference failed"):
        make_service(detector=detector).process_image(image)

    _assert_nothing_saved(db, evidence_dir)


def test_rules_error_on_a_later_detection_saves_nothing(
    make_service, image, db, evidence_dir
):
    class FailingRules:
        def validate_detection(self, object_class, confidence):
            if object_class == "deer":
                raise TypeError("bad rule")
            return True

    with pytest.raises(TypeError, match="bad rule"):
        make_service(ELEPHANT_A, DEER, rules=FailingRules()).process_image(image)

    _assert_nothing_saved(db, evidence_dir)


def test_configuration_error_is_raised_before_detection(
    make_service, image, db, evidence_dir
):
    # The isolated working directory has no config/config.yaml, so building
    # the default rules engine must fail instead of returning "no detections".
    detector = _FakeDetector()

    with pytest.raises(FileNotFoundError, match="config.yaml"):
        make_service(detector=detector, rules=None).process_image(image)

    assert detector.received == []
    _assert_nothing_saved(db, evidence_dir)


# --- Persistence and metadata failures ---------------------------------------


def test_database_failure_rolls_back_and_writes_no_metadata(
    make_service, image, db, evidence_dir
):
    with db.connection() as conn:
        conn.execute(
            """
            CREATE TRIGGER fail_second_row
            BEFORE INSERT ON detections
            WHEN NEW.confidence = 0.88
            BEGIN
                SELECT RAISE(ABORT, 'injected row failure');
            END
            """
        )
        conn.commit()

    with pytest.raises(sqlite3.IntegrityError, match="injected row failure"):
        make_service(ELEPHANT_A, ELEPHANT_B).process_image(image)

    _assert_nothing_saved(db, evidence_dir)


def test_duplicate_event_id_is_raised_and_keeps_the_first_event(
    make_service, image, db, evidence_dir
):
    service = make_service(
        ELEPHANT_A, event_manager=_FixedEventManager("EVT-same")
    )
    first = service.process_image(image)
    rows = db.get_all_detections()

    with pytest.raises(DuplicateEventError):
        service.process_image(image)

    assert db.get_all_detections() == rows
    assert _files(evidence_dir) == [first.metadata_path]


def test_metadata_failure_returns_partial_success_and_keeps_rows(
    make_service, image, db, caplog
):
    class FailingEvidenceManager:
        def save_metadata(self, event_id, metadata):
            raise OSError("disk full")

    service = make_service(
        ELEPHANT_A, DEER, evidence_manager=FailingEvidenceManager()
    )
    with caplog.at_level(logging.ERROR):
        result = service.process_image(image)

    assert result.status is ImageProcessingStatus.PARTIAL_SUCCESS
    assert result.metadata_path is None
    assert result.metadata_error == "OSError: disk full"
    assert len(result.accepted) == len(result.rejected) == 1
    assert [row[5] for row in db.get_all_detections()] == [result.event_id]
    assert result.event_id in caplog.text
    assert "disk full" in caplog.text


# --- Defaults and backward compatibility -------------------------------------


def test_default_detector_is_created_once_and_only_when_needed(
    make_service, image, monkeypatch
):
    created = []

    class FakeYOLODetector(_FakeDetector):
        def __init__(self):
            super().__init__(ELEPHANT_A)
            created.append(self)

    monkeypatch.setattr(yolo_detector, "YOLODetector", FakeYOLODetector)
    service = make_service(detector=None)
    service.process_detection(
        DetectionEvent("time", "deer", 0.5, "x.jpg", "EVT-legacy")
    )
    assert created == []

    service.process_image(image)
    service.process_image(image)

    assert len(created) == 1


def test_importing_the_service_does_not_load_yolo(tmp_path):
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); "
        "import detection.detection_service; "
        "sys.exit(any(m in sys.modules for m in ('ultralytics', 'torch')))"
    )

    completed = subprocess.run(
        [sys.executable, "-c", code, str(PROJECT_ROOT)], cwd=tmp_path
    )

    assert completed.returncode == 0


def test_process_detection_still_saves_one_event_without_rules_or_metadata(
    db, evidence_dir
):
    service = DetectionService(db)

    saved = service.process_detection(
        DetectionEvent("time", "deer", 0.10, "x.jpg", "EVT-legacy")
    )

    assert saved is True
    assert db.get_all_detections() == [
        (1, "time", "deer", 0.10, "x.jpg", "EVT-legacy")
    ]
    assert not evidence_dir.exists()
    assert not Path("captures").exists()
