from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from uuid import uuid4


@dataclass
class DetectionEvent:

    timestamp: str

    object_class: str

    confidence: float

    image_path: str

    event_id: str = ""


class ImageProcessingStatus(str, Enum):
    """Outcome of processing one image that did not raise an error."""

    NO_ACCEPTED_DETECTIONS = "no_accepted_detections"

    SAVED = "saved"

    # Detections are in the database, but their metadata file was not written.
    PARTIAL_SUCCESS = "partial_success"


@dataclass(frozen=True)
class ImageProcessingResult:
    """What ``DetectionService.process_image()`` did with one image."""

    status: ImageProcessingStatus

    # Shared by every accepted detection; None when nothing was accepted.
    event_id: str | None

    accepted: tuple[DetectionEvent, ...]

    # Returned for the caller's information only; never persisted.
    rejected: tuple[DetectionEvent, ...]

    metadata_path: Path | None = None

    metadata_error: str | None = None
