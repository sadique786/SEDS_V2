# SEDS V2

**Smart Elephant Detection System (SEDS) V2** is an early-stage, local wildlife detection project. It currently contains image-based YOLO inference, a configurable class/confidence rules component, SQLite persistence, JSON evidence metadata writing, and a Streamlit dashboard. These components are not yet connected into a complete automated monitoring system.

> **Status:** Prototype for development and simulation on macOS. Raspberry Pi deployment has not been validated. `app/main.py` initializes configuration, logging, and the database, and can process one image file with `--image`. It does not start continuous monitoring.

## Motivation and problem

Wildlife entering human-populated areas can create risks for people, animals, crops, and property. SEDS explores a local, edge-oriented workflow for identifying target wildlife and recording detections. This repository is a starting implementation, not a field-proven system. It does not establish detection accuracy, response time, or conservation impact.

## Objectives

- Explore image-based wildlife detection with Ultralytics YOLO.
- Represent detections as Python events and persist records locally.
- Provide basic history and confidence analytics through Streamlit.
- Build toward a maintainable, reproducible edge monitoring platform while keeping planned work separate from implemented behavior.

## Current feature status

| Capability | Status | Evidence / limitation |
|---|---|---|
| YOLO inference on an image | Implemented in code; runtime depends on weights and installed dependencies | `detection/yolo_detector.py` defaults to `YOLO("yolov8n.pt")` and returns one `DetectionEvent` per box. A model object or explicit model path can be injected. |
| Mock detection | Implemented in code | `detection/mock_detector.py` returns a fixed elephant event. |
| Confidence and class rules | Implemented | `decision/rules_engine.py` reads YAML values or accepts injected values, and raises `ValueError` for a missing or invalid threshold or target class list. Class names are not checked against the model. |
| Image processing | Implemented for one image file per run | `python -m app.main --image FILE` calls `DetectionService.process_image()`, which takes the file through detection, rules, batch saving and metadata. |
| SQLite detection records | Implemented | `DatabaseManager` uses schema version 1 with six detection columns and supports single-row and atomic same-event batch inserts. |
| Dashboard | Implemented, basic | Home metrics, a history table, and confidence histogram read SQLite through `AnalyticsManager`. |
| Evidence metadata | Partially implemented | `EvidenceManager` can write JSON metadata to a configurable base directory. `process_image()` calls it after saving accepted detections. Images are not copied or stored. |
| Event IDs | Partially implemented | `EventManager` generates full UUID-based IDs, and `process_image()` gives one ID to all accepted detections in an image; the database batch API groups rows by a shared ID and guards duplicate IDs for callers using that API. No time/space event aggregation is implemented. |
| Camera, video, tracking, cloud, alerts, active learning | Planned or placeholder only | No complete corresponding pipeline is present. |
| Raspberry Pi operation | Hardware-unverified | No deployment or performance validation is documented. |

## Architecture overview

```mermaid
flowchart LR
    I[Image file] --> P[DetectionService.process_image]
    P --> A[YOLODetector]
    A --> B[DetectionEvent per box]
    B --> C[RulesEngine]
    C -- accepted --> E[(SQLite detections)]
    C -- rejected --> R[Returned in the result, not saved]
    E -- after the save succeeds --> G[EvidenceManager]
    G --> H[JSON under captures/]
    E --> M[AnalyticsManager]
    M --> J[Streamlit pages]
```

`DetectionService.process_image(image_path)` processes one image file:

1. It checks that the file exists and can be read as an image.
2. It runs the detector and applies the rules to each detection. The default detector and rules engine are created on the first call.
3. If nothing is accepted, it returns `no_accepted_detections` and saves nothing.
4. Otherwise it gives the accepted detections one event ID and saves them in a single transaction with `DatabaseManager.insert_detections()`.
5. It then writes the JSON metadata. If only this step fails, the saved rows are kept and the result is `partial_success`; otherwise the result is `saved`.

Image, configuration, detector, rules and database errors are raised, and nothing is saved. `DetectionService.process_detection(event)` still saves one event with `insert_detection()`, without rules or metadata. See [Architecture](docs/Architecture.md) and [Detection Pipeline](docs/DetectionPipeline.md).

## Project documentation

- [Project guide](docs/ProjectGuide.md) — what works today, setup, use, settings and limits
- [Runbook](docs/Runbook.md) — processing photos, health checks, backups, upgrades and error messages
- [Presentation](docs/Presentation.pdf) — 14 slides that introduce the project

The other `docs/` pages linked in this README have not been merged into `main` yet:

- [Folder structure](docs/FolderStructure.md)
- [Database](docs/Database.md)
- [Dashboard](docs/Dashboard.md)
- [Raspberry Pi deployment plan](docs/RaspberryPiDeployment.md) — unvalidated on hardware
- [Testing guide](docs/Testing.md) — until it is added, see [Tests and development scripts](#tests-and-development-scripts)
- [Roadmap](docs/Roadmap.md) — proposed work is labeled as planned
- [Code quality audit](docs/CodeQualityAudit.md) — findings and recommended follow-up

## Technology

The pinned environment in `requirements.txt` includes Python packages for OpenCV, Ultralytics/PyTorch, NumPy, Pandas, Streamlit, Plotly, and PyYAML, among others. Python 3.11 is the intended development version. The repository does not currently declare direct versus transitive dependencies separately.

## Setup (macOS, Python 3.11)

From the repository root, create and activate an isolated environment, then install the checked-in pins:

```bash
python3.11 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

These steps were checked with a clean installation on an Apple Silicon Mac with Python 3.11. CI also installs the pinned packages on Ubuntu with Python 3.11, using CPU builds of PyTorch. Neither check runs YOLO inference, so validate inference behavior in the chosen Python environment.

### Model file

`YOLODetector` defaults to `YOLO("yolov8n.pt")`, a path relative to the working directory. From the repository root, this is the `yolov8n.pt` file tracked in Git. To use a local copy under `models/` instead, pass an explicit path:

```bash
python -c "from detection.yolo_detector import YOLODetector; YOLODetector(model_path='models/yolov8n.pt')"
```

If the selected weight file is absent, Ultralytics may attempt acquisition according to its package behavior. This command was not run as part of this README update. On macOS, calculate the local model checksum with:

```bash
shasum -a 256 models/yolov8n.pt
```

For reproducibility, contributors should record that checksum, the model source, and the Ultralytics version in experiment notes. No expected checksum is provided by this repository. The root `yolov8n.pt` is tracked in Git, although `.gitignore` also lists it. `.pt` files under `models/` are ignored by Git, so a fresh clone does not contain them. No repository-managed model downloader or checksum manifest currently exists. Review the model's own license and distribution terms.

## Running the application components

### Start-up check

From the repository root, after setup:

```bash
python -m app.main
```

This initializes the logger, reads `config/config.yaml`, and constructs `DatabaseManager`; it does **not** run inference, apply rules, or start a camera/video stream. Database initialization validates or migrates supported schemas to version 1, including adding nullable `event_id` to the recognized legacy five-column schema. See [Database](docs/Database.md).

### Detect animals in one image

From the repository root:

```bash
python -m app.main --image test_images/elephant.jpg
```

This runs YOLO on the image, saves the accepted detections to `database/seds.db` and their JSON metadata under `captures/`, and prints each accepted and rejected detection with the rule that was applied. Ultralytics prints its own progress lines first.

For a trial run that leaves your records alone, choose other locations:

```bash
python -m app.main --image test_images/elephant.jpg --db /tmp/seds-trial/test.db --evidence-dir /tmp/seds-trial/evidence
```

| Outcome | What is saved | Exit code |
|---|---|---|
| Detections accepted | Database rows and JSON metadata | 0 |
| Nothing accepted | Nothing | 0 |
| Error, such as a missing image, invalid configuration or a database failure | Nothing | 1 |
| Wrong options | Nothing | 2 |
| Rows saved, but the metadata file failed | Database rows only | 3 |

Errors print one line, and the details go to `logs/application.log`. If there is no database, the command creates one. It never upgrades an existing one: if the database still has the older schema, or has an interrupted write that SQLite must undo first, the command stops and changes nothing. Back up `database/seds.db`, and `database/seds.db-journal` if it exists, then run `python -m app.main`, which opens and upgrades it.

By default, Ultralytics sends anonymous usage data to Google Analytics when it runs online. `yolo settings sync=False` turns this off.

### Streamlit dashboard

Launch from the repository root so relative database and config paths resolve consistently:

```bash
streamlit run dashboard/Home.py
```

Streamlit discovers the additional pages in `dashboard/pages/`. The dashboard reads the local SQLite database. When it holds no detections, every page says so instead of showing an empty table or chart. Opening a page creates an empty database if the file is missing, so the same message appears when the dashboard is started from the wrong folder.

## Tests and development scripts

After installing the runtime dependencies, install the test tooling and run the automated tests:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests/unit/test_database.py tests/unit/test_component_injection.py tests/unit/test_dashboard.py tests/unit/test_evidence_manager.py tests/unit/test_main.py tests/unit/test_process_image.py tests/unit/test_rules_engine_validation.py -v
```

These seven suites use temporary databases and storage paths, and fake detectors or models instead of YOLO weights. The CI workflow in `.github/workflows/ci.yml` runs the same suites on every pull request and every push to `main`. It also checks that every Python file compiles and that the tests leave project files unchanged.

Several older files under `tests/unit/` and `tests/integration/` remain manual scripts that run at import time; some access the default database, write under `captures/`, or load YOLO weights. Do not treat those scripts as safe pytest cases or run them as a suite without reviewing them first. CI excludes them. Hardware and performance test folders contain no substantive cases.

## Data and database

The manager uses `database/seds.db` relative to the current working directory. The database is ignored by Git and initialized by `DatabaseManager` with `PRAGMA user_version` set to schema version 1. `insert_detections()` writes a nonempty same-event group in one transaction and rejects an event ID already present when called through that API. This duplicate guard does not cover direct SQL or legacy `insert_detection()` calls. Detection image paths are stored as strings; `EvidenceManager` writes JSON metadata under date-based `captures/YYYY/MM/DD/` folders when called. `DetectionService.process_image()` calls both `insert_detections()` and `EvidenceManager`, and does not save a copy of the image. The JSON is written to a temporary file and then renamed, so an interrupted write does not leave an incomplete `.json` file, and the database rows stay intact. If the program is killed during the write, a `.json.tmp` file can remain. See [Database](docs/Database.md).

## Limitations and deployment status

- `python -m app.main --image` and `DetectionService.process_image()` handle one image file at a time. They do not accept folders, videos, URLs, or camera streams.
- A misspelled or wrongly capitalized target class is not reported, and its detections are rejected.
- Automated pytest coverage is limited to database reliability, dependency injection, image processing and its command with fake detectors, rules configuration, and the content of the dashboard pages. YOLO inference, the look of the dashboard and the older manual scripts are not covered.
- No video inference, object tracking, camera capture pipeline, cloud synchronization, or notification integration is implemented.
- Raspberry Pi 4B deployment, CPU performance, memory use, camera operation, and startup behavior are not validated.
- No accuracy, latency, or benchmark results are claimed.

## Roadmap

The intended direction is core architecture and reproducibility, dashboard/repository documentation, then video/tracking, improved evidence management, cloud synchronization, IoT alerts, Raspberry Pi validation, and active learning. This roadmap is aspirational; see the source before treating any capability as available.

## Contributing

Contributions should preserve the prototype's existing behavior, include reproducible evidence for claimed functionality, and clearly label untested or hardware-dependent behavior. Until dedicated contribution guidance is added, open a GitHub issue with the use case, environment, and reproduction steps before proposing substantial changes.

## License

The original SEDS V2 project files are distributed under the MIT License; see [LICENSE](LICENSE) for the terms and copyright notice. Third-party packages and model weights may have separate licenses and terms.

## Author

**Sadique Ul Hussain** — developer of SEDS V2.
