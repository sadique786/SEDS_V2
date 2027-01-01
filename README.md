# SEDS V2

**Smart Elephant Detection System (SEDS) V2** is an early-stage, local wildlife detection project. It currently contains image-based YOLO inference, a configurable class/confidence rules component, SQLite persistence, JSON evidence metadata writing, and a Streamlit dashboard. These components are not yet connected into a complete automated monitoring system.

> **Status:** Prototype for development and simulation on macOS. Raspberry Pi deployment has not been validated. `app/main.py` initializes configuration, logging, and the database; it is not a detection-system launcher.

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
| Confidence and class rules | Implemented as a separate component | `decision/rules_engine.py` reads YAML values or accepts injected values; `DetectionService` does not call it. |
| SQLite detection records | Implemented | `DatabaseManager` uses schema version 1 with six detection columns and supports single-row and atomic same-event batch inserts. |
| Dashboard | Implemented, basic | Home metrics, a history table, and confidence histogram read SQLite through `AnalyticsManager`. |
| Evidence metadata | Partially implemented | `EvidenceManager` can write JSON metadata to a configurable base directory. It is not called by `DetectionService`; automatic metadata or image storage is absent. |
| Event IDs | Partially implemented | `EventManager` generates IDs; the database batch API groups rows by a shared ID and guards duplicate IDs for callers using that API. No time/space event aggregation is implemented. |
| Camera, video, tracking, cloud, alerts, active learning | Planned or placeholder only | No complete corresponding pipeline is present. |
| Raspberry Pi operation | Hardware-unverified | No deployment or performance validation is documented. |

## Architecture overview

```mermaid
flowchart LR
    A[MockDetector or YOLODetector] --> B[DetectionEvent]
    B -. separate component .-> C[RulesEngine]
    B --> D[DetectionService]
    D --> E[(SQLite detections)]
    D --> F[Application log]
    G[EvidenceManager] -. writes metadata when called .-> H[JSON under captures/]
    E --> I[AnalyticsManager]
    I --> J[Streamlit pages]
```

The diagram shows available components, not an automatically orchestrated end-to-end flow. `DetectionService` saves one event at a time with `insert_detection()`. `EventManager` and the batch method `DatabaseManager.insert_detections()` are also separate: no application code calls them yet. See [Architecture](docs/Architecture.md) and [Detection Pipeline](docs/DetectionPipeline.md).

## Project documentation

The `docs/` pages linked in this README have not been merged into `main` yet.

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

`app/main.py` is only an initialization placeholder. From the repository root, after setup:

```bash
python -m app.main
```

This initializes the logger, reads `config/config.yaml`, and constructs `DatabaseManager`; it does **not** run inference, apply rules, or start a camera/video stream. Database initialization validates or migrates supported schemas to version 1, including adding nullable `event_id` to the recognized legacy five-column schema. See [Database](docs/Database.md).

### Streamlit dashboard

Launch from the repository root so relative database and config paths resolve consistently:

```bash
streamlit run dashboard/Home.py
```

Streamlit discovers the additional pages in `dashboard/pages/`. The dashboard reads the local SQLite database. Home metrics can fail when there are no rows because average confidence is `None` and the page rounds it.

## Tests and development scripts

After installing the runtime dependencies, install the test tooling and run the automated tests:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests/unit/test_database.py tests/unit/test_component_injection.py -v
```

The database and dependency-injection suites use temporary databases and storage paths, and fake models instead of YOLO weights. The CI workflow in `.github/workflows/ci.yml` runs the same two suites on every pull request and every push to `main`. It also checks that every Python file compiles and that the tests leave project files unchanged.

Several older files under `tests/unit/` and `tests/integration/` remain manual scripts that run at import time; some access the default database, write under `captures/`, or load YOLO weights. Do not treat those scripts as safe pytest cases or run them as a suite without reviewing them first. CI excludes them. Hardware and performance test folders contain no substantive cases.

## Data and database

The manager uses `database/seds.db` relative to the current working directory. The database is ignored by Git and initialized by `DatabaseManager` with `PRAGMA user_version` set to schema version 1. `insert_detections()` writes a nonempty same-event group in one transaction and rejects an event ID already present when called through that API. This duplicate guard does not cover direct SQL or legacy `insert_detection()` calls. Detection image paths are stored as strings; `EvidenceManager` writes JSON metadata under date-based `captures/YYYY/MM/DD/` folders when called. The detection service does not automatically save images or metadata. See [Database](docs/Database.md).

## Limitations and deployment status

- The application entry point does not orchestrate detection.
- The rules engine, detector, evidence manager, and persistence service are separate components.
- The detection service does not yet orchestrate the detector, rules, event IDs, batch persistence, and evidence metadata into one image-processing operation.
- Automated pytest coverage is limited to database reliability and dependency injection. YOLO inference, the dashboard and the older manual scripts are not covered.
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
