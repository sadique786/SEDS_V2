import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import sys

from config.config_manager import ConfigManager
from app.models import ImageProcessingStatus
from app.utils.logger import setup_logger
from database.database_manager import DatabaseManager, DatabaseMigrationError
from detection.detection_service import DetectionService
from storage.evidence_manager import EvidenceManager


# The dashboard reads this database, so new detections appear there.
DEFAULT_DB = "database/seds.db"
DEFAULT_EVIDENCE_DIR = "captures"

EXIT_OK = 0
EXIT_ERROR = 1  # Nothing was saved. argparse uses 2 for wrong options.
EXIT_METADATA_FAILED = 3


def main(argv=None):
    args = _parse_args(argv)

    if args.image is not None:
        return _process_image(
            args.image,
            DEFAULT_DB if args.db is None else args.db,
            DEFAULT_EVIDENCE_DIR
            if args.evidence_dir is None
            else args.evidence_dir
        )

    print("=" * 60)
    print("🐘 Smart Elephant Detection System v2")
    print("=" * 60)

    logger = setup_logger()
    config = ConfigManager()
    db = DatabaseManager()

    logger.info("SEDS v2 started successfully")

    print("\nSystem initialized successfully")
    print("Configuration loaded")
    print("Logger initialized")
    print("Database connected")

    print("\nReady for AI detection pipeline.")


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        prog="python -m app.main",
        description="Start SEDS v2, or detect animals in one image."
    )
    parser.add_argument(
        "--image",
        metavar="FILE",
        help="process this image and save the accepted detections"
    )
    parser.add_argument(
        "--db",
        metavar="FILE",
        help=f"database to save to (default: {DEFAULT_DB})"
    )
    parser.add_argument(
        "--evidence-dir",
        metavar="FOLDER",
        help=f"folder for the JSON metadata (default: {DEFAULT_EVIDENCE_DIR})"
    )

    args = parser.parse_args(argv)

    if args.image is None and (args.db, args.evidence_dir) != (None, None):
        parser.error("--db and --evidence-dir need --image")

    return args


def _process_image(image_path, db_path, evidence_dir):
    """Process one image, print the result and return the exit code."""
    logger = setup_logger()

    try:
        # Checked before DatabaseManager, which creates a missing database.
        if not Path(image_path).is_file():
            raise FileNotFoundError(f"Image file not found: {image_path}")

        _require_current_database(db_path)

        service = DetectionService(
            db=DatabaseManager(db_path),
            evidence_manager=EvidenceManager(evidence_dir)
        )

        result = service.process_image(image_path)

    except Exception as error:
        logger.exception(f"Could not process {image_path}")

        print(
            f"Nothing was saved. {type(error).__name__}: {error}",
            file=sys.stderr
        )

        return EXIT_ERROR

    _print_result(result, service.rules)

    if result.status is ImageProcessingStatus.PARTIAL_SUCCESS:
        return EXIT_METADATA_FAILED

    return EXIT_OK


def _require_current_database(db_path):
    """Raise if opening an existing database would upgrade it.

    DatabaseManager upgrades an older database as soon as it opens it. This
    check is read-only, so the user can make a backup first.
    """
    path = Path(db_path)

    if not path.exists():
        return

    next_step = (
        "then run: python -m app.main"
        if path == Path(DEFAULT_DB)
        else "then open it once with DatabaseManager."
    )

    try:
        with closing(
            sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        ) as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
    except sqlite3.Error as error:
        # For example, a write that was cut off by a power failure. SQLite
        # still has to undo it, and needs the -journal file to do so.
        raise DatabaseMigrationError(
            f"{db_path} cannot be checked without changing it ({error}). "
            f"Back it up with any -journal file beside it, {next_step}"
        ) from error

    if version == 0:
        raise DatabaseMigrationError(
            f"{db_path} needs an upgrade first. Back it up, {next_step}"
        )


def _print_result(result, rules):
    """Show what was saved, and why the other detections were rejected."""
    if result.accepted:
        noun = "detection" if len(result.accepted) == 1 else "detections"
        print(f"Saved {len(result.accepted)} {noun} as {result.event_id}")
    else:
        print("No detections accepted. Nothing was saved.")

    rows = [("accepted", event) for event in result.accepted]
    rows += [("rejected", event) for event in result.rejected]
    width = max((len(event.object_class) for _, event in rows), default=0)

    for outcome, event in rows:
        # Three decimals, so that 0.849 is not shown as an accepted 0.85.
        print(
            f"  {outcome}  {event.object_class:<{width}}  "
            f"{event.confidence:.3f}"
        )

    print(
        f"Rule: {', '.join(rules.target_classes)} "
        f"at {rules.threshold} or higher"
    )

    if result.metadata_path is not None:
        print(f"Metadata: {result.metadata_path}")

    if result.metadata_error is not None:
        print(
            "The detections are saved, but the metadata file was not "
            f"written. {result.metadata_error}",
            file=sys.stderr
        )


if __name__ == "__main__":
    sys.exit(main())
