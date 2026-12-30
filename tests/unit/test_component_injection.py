"""Isolated tests for injectable detection component dependencies."""

import json

from app.models import DetectionEvent
from decision.rules_engine import RulesEngine
from detection import detection_service, yolo_detector
from detection.detection_service import DetectionService
from detection.yolo_detector import YOLODetector
from storage.evidence_manager import EvidenceManager


class _Box:
    def __init__(self, class_id, confidence):
        self.cls = [class_id]
        self.conf = [confidence]


class _Result:
    def __init__(self, boxes):
        self.boxes = boxes


class _FakeModel:
    names = {0: "elephant", 1: "deer"}

    def __init__(self, results):
        self.results = results
        self.received_image = None

    def __call__(self, image_path):
        self.received_image = image_path
        return self.results


def test_yolo_detector_uses_injected_model_and_preserves_detection_contract():
    model = _FakeModel([_Result([_Box(0, 0.93), _Box(1, 0.71)])])

    detector = YOLODetector(model=model)
    detections = detector.detect("image.jpg")

    assert model.received_image == "image.jpg"
    assert len(detections) == 2
    assert all(isinstance(event, DetectionEvent) for event in detections)
    assert [(event.object_class, event.confidence) for event in detections] == [
        ("elephant", 0.93),
        ("deer", 0.71),
    ]
    assert all(event.image_path == "image.jpg" for event in detections)
    assert all(event.event_id == "" for event in detections)


def test_yolo_detector_passes_explicit_model_path_to_ultralytics(monkeypatch):
    constructed = []

    def fake_yolo(path):
        constructed.append(path)
        return _FakeModel([])

    monkeypatch.setattr(yolo_detector, "YOLO", fake_yolo)

    YOLODetector(model_path="weights/custom.pt")

    assert constructed == ["weights/custom.pt"]


def test_yolo_detector_injected_model_skips_ultralytics_construction(monkeypatch):
    model = _FakeModel([])

    def unexpected_yolo(path):
        raise AssertionError("injected model should bypass YOLO construction")

    monkeypatch.setattr(yolo_detector, "YOLO", unexpected_yolo)

    assert YOLODetector(model=model).model is model


def test_rules_engine_accepts_configured_target_at_and_above_threshold():
    engine = RulesEngine(threshold=0.85, target_classes=["elephant"])

    assert engine.validate_detection("elephant", 0.85) is True
    assert engine.validate_detection("elephant", 0.91) is True


def test_rules_engine_rejects_non_target_class_and_below_threshold():
    engine = RulesEngine(threshold=0.85, target_classes=["elephant"])

    assert engine.validate_detection("deer", 0.99) is False
    assert engine.validate_detection("elephant", 0.849) is False


def test_rules_engine_keeps_configuration_based_default_construction(monkeypatch):
    class FakeConfig:
        def get(self, *keys):
            values = {
                ("detection", "confidence_threshold"): 0.8,
                ("detection", "target_classes"): ["elephant"],
            }
            return values[keys]

    monkeypatch.setattr("decision.rules_engine.ConfigManager", FakeConfig)

    engine = RulesEngine()

    assert engine.validate_detection("elephant", 0.8) is True


def test_evidence_manager_writes_metadata_under_injected_base_directory(tmp_path):
    manager = EvidenceManager(base_dir=tmp_path / "evidence")
    metadata = {"event_id": "EVT-test", "count": 2}

    saved_path = manager.save_metadata("EVT-test", metadata)

    assert saved_path.is_relative_to(tmp_path / "evidence")
    assert json.loads(saved_path.read_text()) == metadata
    assert not (tmp_path / "captures").exists()


def test_detection_service_uses_injected_database(monkeypatch):
    class FakeDatabase:
        def __init__(self):
            self.inserted = None

        def insert_detection(self, **values):
            self.inserted = values

    class FakeLogger:
        def info(self, message):
            self.message = message

    database = FakeDatabase()
    monkeypatch.setattr(detection_service, "setup_logger", FakeLogger)

    service = DetectionService(db=database)
    event = DetectionEvent("now", "elephant", 0.9, "image.jpg", "EVT-test")

    assert service.process_detection(event) is True
    assert service.db is database
    assert database.inserted == {
        "timestamp": "now",
        "object_class": "elephant",
        "confidence": 0.9,
        "image_path": "image.jpg",
        "event_id": "EVT-test",
    }
