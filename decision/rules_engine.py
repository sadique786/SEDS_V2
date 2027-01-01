from config.config_manager import ConfigManager


class RulesEngine:

    def __init__(self, threshold=None, target_classes=None):

        self.config = ConfigManager() if threshold is None or target_classes is None else None

        self.threshold = (
            threshold
            if threshold is not None
            else self.config.get("detection", "confidence_threshold")
        )

        self.target_classes = (
            target_classes
            if target_classes is not None
            else self.config.get("detection", "target_classes")
        )

    def validate_detection(
        self,
        object_class,
        confidence
    ):

        if object_class not in self.target_classes:
            return False

        return confidence >= self.threshold
