"""Isolated tests for RulesEngine configuration validation.

Configuration files, databases and evidence are temporary, and the detector is
a fake. No test loads YOLO weights or touches the project's data.
"""

import logging
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.models import DetectionEvent, ImageProcessingStatus
from database.database_manager import DatabaseManager
from decision.rules_engine import RulesEngine
from detection import detection_service, yolo_detector
from detection.detection_service import DetectionService
from storage.evidence_manager import EvidenceManager


PROJECT_ROOT = Path(__file__).resolve().parents[2]

VALID_THRESHOLD = "  confidence_threshold: 0.85\n"
VALID_CLASSES = "  target_classes: [elephant]\n"


@pytest.fixture
def write_config(tmp_path, monkeypatch):
    """Make a temporary config/config.yaml the one RulesEngine() reads."""
    monkeypatch.chdir(tmp_path)

    def write(text):
        path = tmp_path / "config" / "config.yaml"
        path.parent.mkdir(exist_ok=True)
        path.write_text(text)

    return write


# --- Target classes ----------------------------------------------------------


@pytest.mark.parametrize(
    ("setting", "message"),
    [
        pytest.param("  target_classes: []\n", "at least one", id="empty"),
        pytest.param('  target_classes: [""]\n', "non-blank", id="blank-entry"),
        pytest.param(
            '  target_classes: [elephant, "  "]\n',
            "non-blank",
            id="whitespace-entry-after-a-valid-one",
        ),
        pytest.param(
            "  target_classes: [elephant, 7]\n", "non-blank", id="number-entry"
        ),
        pytest.param(
            "  target_classes:\n    - elephant\n    -\n",
            "non-blank",
            id="null-entry",
        ),
        pytest.param("  target_classes:\n", "must be a list", id="none"),
        pytest.param(
            "  target_classes: elephant\n", "must be a list", id="plain-text"
        ),
        pytest.param("  target_classes: 7\n", "must be a list", id="number"),
        pytest.param(
            "  target_classes: {elephant: true}\n",
            "must be a list",
            id="mapping",
        ),
        pytest.param(
            "",
            "Missing configuration setting: detection.target_classes",
            id="missing-key",
        ),
    ],
)
def test_invalid_configured_target_classes_are_rejected(
    write_config, setting, message
):
    write_config("detection:\n" + VALID_THRESHOLD + setting)

    with pytest.raises(ValueError, match=message):
        RulesEngine()


@pytest.mark.parametrize(
    "target_classes", [[], (), set(), [""], [None], "elephant", "", 7]
)
def test_invalid_injected_target_classes_are_rejected(target_classes):
    with pytest.raises(ValueError, match="target_classes"):
        RulesEngine(threshold=0.85, target_classes=target_classes)


# --- Confidence threshold ----------------------------------------------------


@pytest.mark.parametrize(
    "value",
    ["", " null", ' ""', ' "  "', " high", ' "0.85"', " [0.85]", " true"]
    + [" -0.01", " 1.01", " 85", " .nan", " .inf", " -.inf"],
)
def test_invalid_configured_threshold_is_rejected(write_config, value):
    write_config(
        f"detection:\n  confidence_threshold:{value}\n" + VALID_CLASSES
    )

    with pytest.raises(ValueError, match="number from 0 to 1"):
        RulesEngine()


def test_missing_threshold_key_is_rejected(write_config):
    write_config("detection:\n" + VALID_CLASSES)

    with pytest.raises(
        ValueError,
        match="Missing configuration setting: detection.confidence_threshold",
    ):
        RulesEngine()


@pytest.mark.parametrize(
    "threshold",
    ["", "0.85", [0.85], True, False, -0.01, 1.01, 85]
    + [float("nan"), float("inf"), float("-inf")],
)
def test_invalid_injected_threshold_is_rejected(threshold):
    with pytest.raises(ValueError, match="number from 0 to 1"):
        RulesEngine(threshold=threshold, target_classes=["elephant"])


@pytest.mark.parametrize(
    "text",
    ["", "detection:\n", "detection: text\n", "project: {name: x}\n"],
    ids=["empty-file", "blank-section", "text-section", "no-section"],
)
def test_missing_detection_section_is_rejected(write_config, text):
    write_config(text)

    with pytest.raises(ValueError, match="Missing configuration setting"):
        RulesEngine()


# --- Valid configuration -----------------------------------------------------


@pytest.mark.parametrize("threshold", [0.0, 0.85, 1.0, 0, 1])
def test_valid_threshold_boundaries_are_accepted(write_config, threshold):
    write_config(
        f"detection:\n  confidence_threshold: {threshold}\n" + VALID_CLASSES
    )

    for engine in (
        RulesEngine(),
        RulesEngine(threshold=threshold, target_classes=["elephant"]),
    ):
        assert engine.threshold == threshold
        assert engine.validate_detection("elephant", threshold) is True
        assert engine.validate_detection("elephant", threshold - 0.01) is False


def test_valid_configuration_still_accepts_and_rejects(write_config):
    write_config(
        "detection:\n"
        + VALID_THRESHOLD
        + "  target_classes: [elephant, deer]\n"
    )

    engine = RulesEngine()

    assert engine.target_classes == ["elephant", "deer"]
    assert engine.validate_detection("elephant", 0.85) is True
    assert engine.validate_detection("deer", 0.99) is True
    assert engine.validate_detection("elephant", 0.849) is False
    assert engine.validate_detection("bird", 0.99) is False


def test_one_injected_setting_still_combines_with_the_configured_other(
    write_config,
):
    write_config("detection:\n" + VALID_THRESHOLD + VALID_CLASSES)

    assert RulesEngine(threshold=0.5).target_classes == ["elephant"]
    assert RulesEngine(target_classes=("deer",)).threshold == 0.85


def test_injecting_both_settings_still_needs_no_configuration_file(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)

    engine = RulesEngine(threshold=0.5, target_classes={"elephant"})

    assert engine.config is None
    assert engine.validate_detection("elephant", 0.5) is True


def test_the_project_configuration_is_valid(monkeypatch):
    monkeypatch.chdir(PROJECT_ROOT)

    engine = RulesEngine()

    assert engine.validate_detection("elephant", 1.0) is True


# --- process_image() ---------------------------------------------------------


class _FakeDetector:
    def __init__(self):
        self.calls = 0

    def detect(self, image_path):
        self.calls += 1
        return [DetectionEvent("time", "elephant", 0.93, image_path)]


@pytest.fixture
def image(tmp_path):
    path = tmp_path / "input.png"
    assert cv2.imwrite(str(path), np.zeros((8, 8, 3), dtype=np.uint8))
    return path


@pytest.fixture
def service(tmp_path, monkeypatch):
    """A service with default rules, and everything else fake or temporary."""
    monkeypatch.setattr(
        detection_service,
        "setup_logger",
        lambda: logging.getLogger("SEDS.test_rules_engine_validation"),
    )
    return DetectionService(
        db=DatabaseManager(tmp_path / "data" / "test.db"),
        detector=_FakeDetector(),
        evidence_manager=EvidenceManager(base_dir=tmp_path / "evidence"),
    )


INVALID_CONFIGURATIONS = pytest.mark.parametrize(
    "settings",
    [
        VALID_THRESHOLD + "  target_classes: []\n",
        VALID_THRESHOLD + "  target_classes:\n",
        VALID_THRESHOLD,
        "  confidence_threshold: 85\n" + VALID_CLASSES,
        "  confidence_threshold:\n" + VALID_CLASSES,
        VALID_CLASSES,
    ],
    ids=[
        "empty-classes",
        "none-classes",
        "missing-classes",
        "threshold-out-of-range",
        "none-threshold",
        "missing-threshold",
    ],
)


@INVALID_CONFIGURATIONS
def test_process_image_raises_configuration_errors_before_doing_anything(
    write_config, service, image, tmp_path, settings
):
    write_config("detection:\n" + settings)

    with pytest.raises(ValueError, match="confidence_threshold|target_classes"):
        service.process_image(image)

    assert service.detector.calls == 0
    assert service.db.get_all_detections() == []
    assert not (tmp_path / "evidence").exists()


def test_invalid_configuration_is_raised_before_yolo_is_loaded(
    write_config, service, image, monkeypatch
):
    def unexpected_yolo(*args, **kwargs):
        raise AssertionError("YOLO must not be loaded")

    monkeypatch.setattr(yolo_detector, "YOLODetector", unexpected_yolo)
    service.detector = None
    write_config("detection:\n" + VALID_THRESHOLD + "  target_classes: []\n")

    with pytest.raises(ValueError, match="target_classes"):
        service.process_image(image)


def test_process_image_still_works_with_a_valid_configuration(
    write_config, service, image
):
    write_config("detection:\n" + VALID_THRESHOLD + VALID_CLASSES)

    result = service.process_image(image)

    assert result.status is ImageProcessingStatus.SAVED
    assert service.detector.calls == 1
    assert len(service.db.get_all_detections()) == 1
