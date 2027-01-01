from numbers import Real

from config.config_manager import ConfigManager


class RulesEngine:

    def __init__(self, threshold=None, target_classes=None):
        """Create the rules, reading omitted settings from the configuration.

        Raises:
            ValueError: If a setting is missing or invalid. An invalid setting
                would otherwise reject every detection without any warning.
        """
        self.config = ConfigManager() if threshold is None or target_classes is None else None

        self.threshold = self._validate_threshold(
            threshold
            if threshold is not None
            else self._read_setting("confidence_threshold")
        )

        self.target_classes = self._validate_target_classes(
            target_classes
            if target_classes is not None
            else self._read_setting("target_classes")
        )

    def _read_setting(self, name):
        """Return one value from the ``detection`` section."""
        try:
            return self.config.get("detection", name)
        except (KeyError, TypeError) as error:
            # TypeError means the file or its detection section is blank or is
            # not a mapping.
            raise ValueError(
                f"Missing configuration setting: detection.{name}"
            ) from error

    @staticmethod
    def _validate_threshold(threshold):
        """Return the threshold, or raise if it is not a number from 0 to 1."""
        # bool is a number in Python, but "true" is not a usable threshold.
        # The range check also rejects NaN and infinity.
        if (
            isinstance(threshold, bool)
            or not isinstance(threshold, Real)
            or not 0 <= threshold <= 1
        ):
            raise ValueError(
                "confidence_threshold must be a number from 0 to 1, "
                f"got {threshold!r}"
            )

        return threshold

    @staticmethod
    def _validate_target_classes(target_classes):
        """Return the target classes, or raise if none could ever match."""
        # A plain string is refused because "in" would match parts of it.
        if not isinstance(target_classes, (list, tuple, set, frozenset)):
            raise ValueError(
                "target_classes must be a list of class names, "
                f"got {target_classes!r}"
            )

        if not target_classes:
            raise ValueError("target_classes must name at least one class")

        for name in target_classes:
            if not isinstance(name, str) or not name.strip():
                raise ValueError(
                    "target_classes must contain only non-blank class names, "
                    f"got {name!r}"
                )

        return target_classes

    def validate_detection(
        self,
        object_class,
        confidence
    ):

        if object_class not in self.target_classes:
            return False

        return confidence >= self.threshold
