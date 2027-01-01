# SEDS_V2 project guide

## What SEDS_V2 does

SEDS_V2 (Smart Elephant Intrusion Detection System V2) finds elephants in a photo, saves each sighting in a local database, and shows the totals on a dashboard. It is a prototype: you start it by hand, and it handles one photo at a time.

The long-term aim is a Raspberry Pi that watches a camera and sends an alert when elephants approach people or crops. Most of that is still to be built. This guide describes the code at commit `84e8aef` (1 January 2027).

| Capability | State | Detail |
| --- | --- | --- |
| Detect animals in one image file | Works | `python -m app.main --image FILE`, using the YOLOv8n model |
| Filter by animal and confidence | Works | Set to elephants at 0.85 confidence or higher |
| Save sightings | Works | Database rows, plus one JSON file per photo. The photo itself is not copied. |
| Dashboard | Works | Total, average confidence, history and a confidence chart. Each page says so when nothing has been saved yet. |
| Live camera, video and tracking | Not built | `tracking/` is an empty placeholder |
| Alerts, cloud sync and active learning | Not built | `alerts/` and `cloud/` are empty placeholders |
| Running on a Raspberry Pi | Not tested | No speed, memory or camera check has been done |
| Detection accuracy | Not tested | No accuracy figure exists, so do not rely on it for safety |

## How it works

One command takes a photo through detection, rules and saving, in that order.

```mermaid
flowchart LR
    P[Photo file] --> C[File check]
    C --> D[YOLO detector]
    D --> R{Rules}
    R -- accepted --> DB[(Database)]
    R -- rejected --> N[Shown, not saved]
    DB -- then --> E[JSON evidence file]
    DB -- read by --> H[Dashboard]
```

Every accepted animal in a photo shares one event ID, such as `EVT-845af76d-e64c-4e58-a6b9-a9b46d703d18`. The evidence file is written only after the database save succeeds, so a failed file never loses a sighting.

| Folder | Job |
| --- | --- |
| `app/` | The command line (`main.py`), shared data types (`models.py`) and the log file setup |
| `config/` | `config.yaml` and the code that reads it |
| `detection/` | Image loading, the YOLO detector, a fake detector for development, and `DetectionService`, which runs the whole path |
| `decision/` | The rules and the event IDs |
| `database/` | Saving, schema upgrades and the dashboard's queries |
| `storage/` | The JSON evidence files |
| `dashboard/` | The Streamlit pages: Home, Analytics and History |
| `tests/` | The automated tests in `tests/unit/`, mixed with older manual scripts |
| `alerts/`, `cloud/`, `tracking/` | Empty placeholders |

Other Python code can call `DetectionService().process_image(path)` directly. It returns the status, the event ID, and the accepted and rejected detections.

## Set up on a new machine

You need Git, Python 3.11 and an internet connection. Setup is confirmed on an Apple Silicon Mac and on Ubuntu. In a terminal:

```bash
git clone https://github.com/sadique786/SEDS_V2.git
cd SEDS_V2
python3.11 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

On Linux without an NVIDIA graphics card, add `--extra-index-url https://download.pytorch.org/whl/cpu` to the last line to avoid downloading several gigabytes of GPU packages.

The model file `yolov8n.pt` comes with the repository. No passwords, keys or `.env` settings are needed.

Each time you open a new terminal, go to the project folder and activate the environment again:

```bash
cd SEDS_V2
source venv/bin/activate
```

Run every command from the project folder. The program looks for its settings, model and database relative to where you start it.

Ultralytics, the library behind YOLO, sends anonymous usage data to Google Analytics when the computer is online. To turn that off, run this once:

```bash
yolo settings sync=False
```

## Use it

### Try it on the sample photo

This trial run keeps its results in a temporary folder, away from your real records:

```bash
python -m app.main --image test_images/elephant.jpg --db /tmp/seds-trial/test.db --evidence-dir /tmp/seds-trial/evidence
```

After two progress lines from YOLO, it prints:

```text
Saved 2 detections as EVT-845af76d-e64c-4e58-a6b9-a9b46d703d18
  accepted  elephant     0.932
  accepted  elephant     0.918
  rejected  sports ball  0.585
Rule: elephant at 0.85 or higher
Metadata: /tmp/seds-trial/evidence/2027/01/01/EVT-845af76d-e64c-4e58-a6b9-a9b46d703d18.json
```

The model found three objects. Two passed the rule and were saved. The third is not a target animal, so it is shown but not saved. Your event ID and date will differ.

### Process your own photo

```bash
python -m app.main --image path/to/photo.jpg
```

Without the other two options, sightings go to `database/seds.db`, which the dashboard reads, and evidence files go to `captures/`. Running the same photo twice saves it twice, as two events.

### Open the dashboard

```bash
streamlit run dashboard/Home.py --server.address localhost
```

Your browser opens with three pages: Home (total and average confidence), Analytics (confidence chart) and History (every saved row). Press Ctrl+C in the terminal to stop it. The dashboard has no login, and `--server.address localhost` keeps it private to your computer.

The first time, Streamlit may ask for an email address in the terminal. Press Enter to skip it. Streamlit also collects usage statistics, which you can turn off by adding `--browser.gatherUsageStats false` to the command.

For daily operation, backups, upgrades and error messages, use the [SEDS_V2 operations runbook](Runbook.md).

## Settings

Only two settings in `config/config.yaml` have any effect today. A change applies the next time you process a photo.

| Setting | Current value | What it does |
| --- | --- | --- |
| `detection.confidence_threshold` | `0.85` | The lowest confidence that is accepted, from 0 to 1. Lower it to catch more animals, at the cost of more false sightings. |
| `detection.target_classes` | `elephant` | The list of animals to save |

The `tracking`, `alerts`, `cooldown` and `storage` settings are placeholders. For example, `alerts.telegram: true` sends nothing, and `storage.save_images: true` saves no images.

The model knows 80 kinds of object. The animals are bird, cat, dog, horse, sheep, cow, elephant, bear, zebra and giraffe. To save more than one, list them in lowercase:

```yaml
detection:
  confidence_threshold: 0.85

  target_classes:
    - elephant
    - bear
```

Spelling and capital letters must match exactly. `Elephant` is accepted without a warning, but then every elephant is rejected.

## Where your data lives

Saved sightings stay on your computer, in the project folder. SEDS_V2 has no upload feature.

| Location | Contents | Ignored by Git |
| --- | --- | --- |
| `database/seds.db` | One row per accepted animal (SQLite) | Yes |
| `captures/YYYY/MM/DD/EVT-….json` | One evidence file per photo with an accepted animal | No |
| `logs/application.log` | Saved events and full error details. It grows without limit. | Yes |

The GitHub repository is public and Git does not ignore `captures/`. Evidence files hold photo paths and sighting times, so check `git status` before each commit and leave them out.

The database has one table, `detections`, at schema version 1:

| Column | Contents |
| --- | --- |
| `id` | Row number, assigned automatically |
| `timestamp` | When the photo was processed, in the computer's local time. This is not when it was taken. |
| `object_class` | The animal, such as `elephant` |
| `confidence` | The model's score, from 0 to 1 |
| `image_path` | The path you typed after `--image` |
| `event_id` | Shared by all animals in one photo. Can be blank in rows saved before schema version 1. |

Only the path to the photo is stored. Keep the originals, because moving or deleting one breaks the link.

## Change the code

Every change reaches `main` through a pull request, and GitHub allows the merge only when the `Tests` check is green. Direct pushes to `main` are blocked.

The check compiles every Python file, runs 158 automated tests, and confirms that the tests left the project files alone. The tests use temporary databases and a fake detector, so they cover the saving, rules and command-line code. They also check what the dashboard pages say, but not how they look. They do not cover real YOLO results.

Do not run plain `pytest`. Older scripts in `tests/unit/` and `tests/integration/` run as soon as pytest loads them, and some add fake sightings to your real database. The safe test command is in the [runbook](Runbook.md).

To keep the project consistent:

- Put new automated tests in `tests/unit/`, where the check finds them. Use pytest's `tmp_path` for every file and database.
- Update this guide and the runbook in the same pull request as any change that affects them.
- Change the database schema only with a planned upgrade in `database/database_manager.py`.
- Pass a fake detector, rules or database into `DetectionService(...)` when testing, instead of loading the real ones.

## Limits and next steps

SEDS_V2 is not ready for field use. Before anyone depends on it:

- **Accuracy is unmeasured.** The sample photo worked, but one photo proves little. Night shots, distance, rain and partly hidden animals are untested.
- **Nothing runs on its own.** A person has to start each photo, and no one is notified of a sighting.
- **The model is general-purpose.** It was not trained for this project or its camera positions.
- **The Raspberry Pi is untested.** Speed, memory, heat and camera support are unknown.
- **Licensing is unfinished.** The README says MIT, but `main` has no `LICENSE` file. Ultralytics is AGPL-3.0 unless you buy a commercial licence.

The README also links to several `docs/` pages that are not on `main` yet.

After the core and documentation work, the README's roadmap is, in order: video and tracking, better evidence handling, cloud sync, alerts, Raspberry Pi checks, and active learning. No dates are set.
