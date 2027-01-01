from contextlib import suppress
from pathlib import Path
from datetime import datetime
import json
import os


class EvidenceManager:

    def __init__(self, base_dir="captures"):

        self.base_dir = Path(base_dir)

    def create_event_directory(self):

        now = datetime.now()

        path = (
            self.base_dir /
            str(now.year) /
            f"{now.month:02d}" /
            f"{now.day:02d}"
        )

        path.mkdir(
            parents=True,
            exist_ok=True
        )

        return path

    def save_metadata(
        self,
        event_id,
        metadata
    ):
        """Write the metadata of one event and return the path of its file.

        The JSON goes to a temporary file first and is then renamed, so an
        interrupted write never leaves half a file under the final name. If
        the write fails, the error is raised and an earlier file for the same
        event is kept.
        """
        directory = (
            self.create_event_directory()
        )

        file_path = (
            directory /
            f"{event_id}.json"
        )

        temporary_path = (
            directory /
            f"{file_path.name}.tmp"
        )

        try:
            with open(
                temporary_path,
                "w"
            ) as file:

                json.dump(
                    metadata,
                    file,
                    indent=4
                )

                # Without this, a power cut soon after the rename could
                # still leave an empty file under the final name.
                file.flush()
                os.fsync(file.fileno())

            os.replace(
                temporary_path,
                file_path
            )

        except BaseException:
            # BaseException, so that Ctrl+C also cleans up. A failed cleanup
            # must not hide the original error.
            with suppress(OSError):
                temporary_path.unlink(missing_ok=True)

            raise

        return file_path
