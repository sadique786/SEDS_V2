from dataclasses import replace
import os
from pathlib import Path

from database.database_manager import DatabaseManager

from app.models import (
    DetectionEvent,
    ImageProcessingResult,
    ImageProcessingStatus,
)

from app.utils.logger import setup_logger

from decision.event_manager import EventManager

from decision.rules_engine import RulesEngine

from storage.evidence_manager import EvidenceManager


class DetectionService:

    def __init__(
        self,
        db=None,
        detector=None,
        rules=None,
        event_manager=None,
        evidence_manager=None
    ):
        """Create the service, using defaults for anything not injected.

        The default detector and rules engine are created on the first
        ``process_image()`` call, so callers that only persist events do not
        load YOLO weights or need the rules configuration.
        """
        self.db = db if db is not None else DatabaseManager()

        self.logger = setup_logger()

        self.detector = detector

        self.rules = rules

        self.event_manager = (
            event_manager if event_manager is not None else EventManager()
        )

        self.evidence_manager = (
            evidence_manager
            if evidence_manager is not None
            else EvidenceManager()
        )

    def process_detection(
        self,
        event: DetectionEvent
    ):

        self.db.insert_detection(
            timestamp=event.timestamp,
            object_class=event.object_class,
            confidence=event.confidence,
            image_path=event.image_path,
	    event_id=event.event_id
        )

        self.logger.info(
            f"{event.object_class} detected "
            f"({event.confidence:.2f})"
        )

        return True

    def process_image(
        self,
        image_path: str | os.PathLike[str]
    ) -> ImageProcessingResult:
        """Detect, filter and save the target animals in one image.

        Accepted detections share one new event ID and are saved in a single
        transaction. Metadata is written only after that transaction commits,
        so a metadata failure is reported as a partial success instead of
        being raised. Rejected detections are returned but never persisted.

        Raises:
            FileNotFoundError: If the image file does not exist.
            ValueError: If the file cannot be read as an image.
            Exception: Configuration, detector, rules and database errors
                propagate unchanged, with nothing saved.
        """
        image_path = os.fspath(image_path)

        self._require_readable_image(image_path)

        self._create_missing_defaults()

        accepted = []
        rejected = []

        for event in self.detector.detect(image_path):

            if self.rules.validate_detection(
                event.object_class,
                event.confidence
            ):
                accepted.append(event)
            else:
                rejected.append(event)

        if not accepted:

            self.logger.info(
                f"No accepted detections in {image_path} "
                f"({len(rejected)} rejected)"
            )

            return ImageProcessingResult(
                status=ImageProcessingStatus.NO_ACCEPTED_DETECTIONS,
                event_id=None,
                accepted=(),
                rejected=tuple(rejected)
            )

        event_id = self.event_manager.create_event_id()

        accepted = [
            replace(event, event_id=event_id) for event in accepted
        ]

        self.db.insert_detections(accepted)

        self.logger.info(
            f"{event_id}: saved {len(accepted)} detection(s) "
            f"from {image_path}"
        )

        metadata_path = None
        metadata_error = None

        try:
            metadata_path = self.evidence_manager.save_metadata(
                event_id,
                self._build_metadata(event_id, image_path, accepted)
            )
        except Exception as error:
            # The rows are already committed. Raising here would make a saved
            # sighting look lost, so report the failure in the result.
            metadata_error = f"{type(error).__name__}: {error}"

            self.logger.exception(
                f"{event_id}: detections saved, but metadata was not written"
            )

        return ImageProcessingResult(
            status=(
                ImageProcessingStatus.SAVED
                if metadata_error is None
                else ImageProcessingStatus.PARTIAL_SUCCESS
            ),
            event_id=event_id,
            accepted=tuple(accepted),
            rejected=tuple(rejected),
            metadata_path=metadata_path,
            metadata_error=metadata_error
        )

    @staticmethod
    def _require_readable_image(image_path):
        """Raise if the path is not one image file that OpenCV can read.

        Ultralytics also accepts folders, videos and URLs, which would be
        grouped into a single event, and it reports an unreadable image with
        an unrelated array error.
        """
        # Imported here so that persistence-only callers do not load OpenCV.
        from detection.camera_manager import CameraManager

        if not Path(image_path).is_file():
            raise FileNotFoundError(f"Image file not found: {image_path}")

        if CameraManager().load_image(image_path) is None:
            raise ValueError(f"File is not a readable image: {image_path}")

    def _create_missing_defaults(self):
        """Create the default rules engine and detector when first needed."""
        if self.rules is None:
            self.rules = RulesEngine()

        if self.detector is None:
            # Imported here because it loads Ultralytics and PyTorch.
            from detection.yolo_detector import YOLODetector

            self.detector = YOLODetector()

    @staticmethod
    def _build_metadata(event_id, image_path, accepted):
        """Describe the accepted detections of one event for its JSON file."""
        return {
            "event_id": event_id,
            "image_path": image_path,
            "animals_detected": len(accepted),
            "max_confidence": max(event.confidence for event in accepted),
            "detections": [
                {
                    "timestamp": event.timestamp,
                    "object_class": event.object_class,
                    "confidence": event.confidence
                }
                for event in accepted
            ]
        }
