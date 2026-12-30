from ultralytics import YOLO

from datetime import datetime

from app.models import DetectionEvent


class YOLODetector:

    def __init__(self, model=None, model_path="yolov8n.pt"):
        """Create a detector using an injected model or the default weights."""
        self.model = model if model is not None else YOLO(model_path)

    def detect(
        self,
        image_path
    ):

        results = self.model(
            image_path
        )

        detections = []

        for result in results:

            for box in result.boxes:

                class_id = int(
                    box.cls[0]
                )

                class_name = (
                    self.model.names[
                        class_id
                    ]
                )

                confidence = float(
                    box.conf[0]
                )

                detections.append(

                    DetectionEvent(
                        timestamp=str(
                            datetime.now()
                        ),

                        object_class=class_name,

                        confidence=confidence,

                        image_path=image_path
                    )
                )

        return detections
