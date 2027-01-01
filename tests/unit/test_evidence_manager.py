"""Isolated tests for interrupted and failed evidence metadata writes.

Every test uses a temporary evidence directory. No test loads YOLO weights or
writes to the project's database, captures or logs.
"""

import errno
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys

import cv2
import numpy as np
import pytest

from app.models import DetectionEvent, ImageProcessingStatus
from database.database_manager import DatabaseManager
from decision.rules_engine import RulesEngine
from detection import detection_service
from detection.detection_service import DetectionService
from storage.evidence_manager import EvidenceManager


PROJECT_ROOT = Path(__file__).resolve().parents[2]

METADATA = {"event_id": "EVT-test", "animals_detected": 2}

# json.dump writes the first key before it reaches the value it cannot convert.
UNWRITABLE_METADATA = {"event_id": "EVT-test", "animals_detected": object()}


@pytest.fixture
def evidence_dir(tmp_path):
    return tmp_path / "evidence"


@pytest.fixture
def manager(evidence_dir):
    return EvidenceManager(base_dir=evidence_dir)


def _files(directory):
    return [path for path in directory.rglob("*") if path.is_file()]


def _fail_with_full_disk(*args):
    raise OSError(errno.ENOSPC, "No space left on device")


# --- Successful writes -------------------------------------------------------


def test_successful_save_leaves_one_file_in_the_established_format(
    manager, evidence_dir
):
    saved_path = manager.save_metadata("EVT-test", METADATA)

    assert saved_path.name == "EVT-test.json"
    assert _files(evidence_dir) == [saved_path]
    assert saved_path.read_bytes() == (
        b'{\n    "event_id": "EVT-test",\n    "animals_detected": 2\n}'
    )


def test_saving_the_same_event_again_replaces_the_file(manager, evidence_dir):
    manager.save_metadata("EVT-test", METADATA)

    saved_path = manager.save_metadata("EVT-test", {"animals_detected": 3})

    assert _files(evidence_dir) == [saved_path]
    assert saved_path.read_bytes() == b'{\n    "animals_detected": 3\n}'


def test_metadata_is_complete_and_on_disk_before_it_gets_its_final_name(
    manager, monkeypatch
):
    steps = []
    real_fsync = os.fsync
    real_replace = os.replace

    def fsync(descriptor):
        steps.append(("fsync", os.fstat(descriptor).st_size))
        real_fsync(descriptor)

    def replace(source, target):
        steps.append(("replace", Path(source).stat().st_size))
        assert not Path(target).exists()
        real_replace(source, target)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)

    size = manager.save_metadata("EVT-test", METADATA).stat().st_size

    assert steps == [("fsync", size), ("replace", size)]


# --- Failed writes -----------------------------------------------------------


def test_failure_partway_leaves_no_file_and_raises_the_original_error(
    manager, evidence_dir
):
    with pytest.raises(TypeError, match="not JSON serializable"):
        manager.save_metadata("EVT-test", UNWRITABLE_METADATA)

    assert _files(evidence_dir) == []


@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_disk_error_leaves_no_file_and_raises_the_original_error(
    manager, evidence_dir, monkeypatch, step
):
    monkeypatch.setattr(os, step, _fail_with_full_disk)

    with pytest.raises(OSError, match="No space left on device"):
        manager.save_metadata("EVT-test", METADATA)

    assert _files(evidence_dir) == []


def test_failed_cleanup_does_not_hide_the_original_error(manager, monkeypatch):
    def refuse(self, missing_ok=False):
        raise PermissionError("cannot delete")

    monkeypatch.setattr(Path, "unlink", refuse)

    with pytest.raises(TypeError, match="not JSON serializable"):
        manager.save_metadata("EVT-test", UNWRITABLE_METADATA)


def test_failed_save_keeps_the_earlier_file(manager, evidence_dir):
    saved_path = manager.save_metadata("EVT-test", METADATA)
    earlier = saved_path.read_bytes()

    with pytest.raises(TypeError):
        manager.save_metadata("EVT-test", UNWRITABLE_METADATA)

    assert _files(evidence_dir) == [saved_path]
    assert saved_path.read_bytes() == earlier


# --- Killed program ----------------------------------------------------------


@pytest.mark.skipif(
    not hasattr(signal, "SIGKILL"), reason="needs a signal Windows lacks"
)
def test_program_killed_during_the_write_leaves_no_json_file(
    manager, evidence_dir
):
    script = """
import json, os, signal, sys
from storage.evidence_manager import EvidenceManager

real_dump = json.dump

def dump_then_die(metadata, file, **options):
    real_dump(metadata, file, **options)
    os.kill(os.getpid(), signal.SIGKILL)

json.dump = dump_then_die
EvidenceManager(sys.argv[1]).save_metadata("EVT-test", {"animals_detected": 2})
"""
    process = subprocess.run(
        [sys.executable, "-c", script, str(evidence_dir)],
        cwd=PROJECT_ROOT,
        timeout=60,
    )

    assert process.returncode == -signal.SIGKILL
    assert list(evidence_dir.rglob("*.json")) == []

    # A temporary file left by the killed program must not block a new save.
    saved_path = manager.save_metadata("EVT-test", METADATA)
    assert _files(evidence_dir) == [saved_path]


# --- Image processing --------------------------------------------------------


def test_process_image_keeps_the_rows_when_the_json_write_fails(
    tmp_path, manager, evidence_dir, monkeypatch
):
    class FakeDetector:
        def detect(self, image_path):
            return [DetectionEvent("time", "elephant", 0.93, image_path)]

    monkeypatch.setattr(
        detection_service,
        "setup_logger",
        lambda: logging.getLogger("SEDS.test_evidence_manager"),
    )
    monkeypatch.setattr(os, "replace", _fail_with_full_disk)
    image = tmp_path / "input.png"
    assert cv2.imwrite(str(image), np.zeros((8, 8, 3), dtype=np.uint8))
    db = DatabaseManager(tmp_path / "test.db")

    result = DetectionService(
        db=db,
        detector=FakeDetector(),
        rules=RulesEngine(threshold=0.85, target_classes=["elephant"]),
        evidence_manager=manager,
    ).process_image(image)

    assert result.status is ImageProcessingStatus.PARTIAL_SUCCESS
    assert "No space left on device" in result.metadata_error
    assert [row[5] for row in db.get_all_detections()] == [result.event_id]
    assert _files(evidence_dir) == []
