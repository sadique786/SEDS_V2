# SEDS_V2 operations runbook

## Before you start

Run every command here from the project folder, with the environment active:

```bash
cd SEDS_V2
source venv/bin/activate
```

This runbook describes the code at commit `84e8aef` (1 January 2027). If the project is not installed yet, follow the setup steps in the [SEDS_V2 project guide](ProjectGuide.md).

| Task | Command | What it does to your data |
| --- | --- | --- |
| Process a photo | `python -m app.main --image FILE` | Adds the accepted sightings |
| Start-up check | `python -m app.main` | Creates a missing database, or upgrades an older one without asking |
| Open the dashboard | `streamlit run dashboard/Home.py --server.address localhost` | Creates a missing database, or upgrades an older one without asking |
| Look inside the database | `sqlite3 -readonly database/seds.db` | Nothing |

Three rules protect your records:

- Never run plain `pytest`. Some old scripts in `tests/` add fake sightings to the real database.
- Never delete a `database/seds.db-journal` file. SQLite needs it to undo an interrupted save.
- Never use `git add .` in this project. It would stage your evidence files for a public repository.

## Process photos

### One photo

```bash
python -m app.main --image path/to/photo.jpg
```

Sightings go to `database/seds.db` and `captures/`. To leave your records alone, name other locations:

```bash
python -m app.main --image path/to/photo.jpg --db /tmp/seds-trial/test.db --evidence-dir /tmp/seds-trial/evidence
```

### A folder of photos

The program takes one file at a time, so repeat it for each photo. This example handles the `.jpg` files in `~/photos` and lists any that fail:

```bash
for f in ~/photos/*.jpg; do
  python -m app.main --image "$f" || echo "Exit code $?: $f"
done
```

### Check the result

Run `echo $?` straight after the command to see its exit code.

| Exit code | Meaning | What to do |
| --- | --- | --- |
| 0 | It worked. Either sightings were saved, or nothing passed the rules. | Read the printed summary |
| 1 | An error. Nothing was saved. | Use the troubleshooting table below, then run it again |
| 2 | The options were wrong. Nothing was saved. | Correct the command |
| 3 | The sightings are in the database, but the evidence file is missing | Do not run the photo again. Fix the cause, such as a full disk or folder permissions, before the next photo. |

Running a photo again always adds a new event, even if the photo is already saved. No command deletes a sighting or rebuilds a missing evidence file. To undo a mistaken run, restore a backup.

## Check that everything is healthy

None of these checks changes your records. They use `sqlite3`, which macOS includes. On Ubuntu, install it with `sudo apt install sqlite3`.

**Database.** Expect `ok`, then schema version `1`, then the number of saved rows:

```bash
sqlite3 -readonly database/seds.db "PRAGMA integrity_check; PRAGMA user_version; SELECT COUNT(*) FROM detections;"
```

**Detection.** Expect two accepted elephants and one rejected sports ball:

```bash
python -m app.main --image test_images/elephant.jpg --db /tmp/seds-trial/test.db --evidence-dir /tmp/seds-trial/evidence
```

**Recent sightings.** This lists the last ten events. Rows saved before event IDs existed share one line with a blank ID.

```bash
sqlite3 -readonly -header -column database/seds.db "SELECT event_id, MIN(timestamp) AS saved_at, COUNT(*) AS animals, ROUND(MAX(confidence), 3) AS best FROM detections GROUP BY event_id ORDER BY saved_at DESC LIMIT 10;"
```

**Recent errors.** No output means none were logged:

```bash
grep ERROR logs/application.log | tail -5
```

**Evidence files.** This lists events that have no evidence file. Events from older test scripts can appear here, because those scripts never wrote one.

```bash
sqlite3 -readonly database/seds.db "SELECT DISTINCT event_id FROM detections WHERE event_id <> '';" | while read -r id; do
  [ -n "$(find captures -name "$id.json")" ] || echo "No evidence file: $id"
done
```

## Back up and restore

Back up before every upgrade, and after any session whose sightings you want to keep. Nothing backs up automatically.

### Back up

Stop the dashboard and any running detection first. This copies the database, evidence files and settings to a dated folder outside the project:

```bash
BACKUP=~/SEDS_backups/$(date +%Y-%m-%d_%H%M%S)
mkdir -p "$BACKUP"
cp -p database/seds.db* "$BACKUP"/
cp -Rp captures config/config.yaml "$BACKUP"/
echo "$BACKUP"
```

Check the copy in the same terminal. Expect `ok` and the row count you had before:

```bash
sqlite3 -readonly "$BACKUP/seds.db" "PRAGMA integrity_check; SELECT COUNT(*) FROM detections;"
```

If it says `attempt to write a readonly database`, a save was interrupted before the backup. The backup is still complete, because it includes the journal file. See that message under Fix a problem.

Your original photos are not included, because SEDS_V2 stores only their paths. Back them up separately.

### Restore

Stop the dashboard and any running detection. Put the name of your backup folder in the first line. The current files are moved aside, not deleted:

```bash
BACKUP=~/SEDS_backups/2027-01-01_101500
REPLACED=~/SEDS_replaced/$(date +%Y-%m-%d_%H%M%S)
ls "$BACKUP"/seds.db &&
mkdir -p "$REPLACED" &&
find database -name 'seds.db*' -exec mv {} "$REPLACED"/ \; &&
mv captures "$REPLACED"/ &&
cp -p "$BACKUP"/seds.db* database/ &&
cp -Rp "$BACKUP"/captures .
```

Then run the database check above. If it shows schema version `0`, the backup is from before the upgrade, so run `python -m app.main` once to upgrade it again.

This does not bring back your settings. If you need them, copy `config.yaml` from the backup folder into `config/`.

Move the old `seds.db-journal` aside with its database, as this command does. SQLite would otherwise apply it to the restored database and damage it.

## Upgrade

1. Make a backup, as described above.
2. Run `git status`. New files under `captures/` are normal. Any other change is unfinished work to deal with first.
3. Get the new version and its packages:

```bash
git switch main
git pull --ff-only
python -m pip install -r requirements.txt
```

4. Run `python -m app.main`. This opens the database and upgrades it if needed.
5. Run the health checks.

If `git pull` refuses because you edited `config/config.yaml`, your version is safe in the backup. Run `git restore config/config.yaml`, pull again, then make your settings changes again.

### What the database upgrade does

Schema version 1 adds an `event_id` column to databases from before versioning. Existing rows stay as they are, with that column blank. The upgrade either completes or changes nothing.

The photo command refuses to touch an older database, so that you can back it up first. The start-up check and the dashboard upgrade it as soon as they open it.

### Go back to an earlier version

Find the commit you want in the list, and put it in place of `COMMIT`:

```bash
git log --oneline --merges -5
git switch --detach COMMIT
python -m pip install -r requirements.txt
```

Restore the backup too if the newer version upgraded the database. Return to the latest version with `git switch main`.

## Fix a problem

Find the words from your error message in the first column. For a photo that failed, the full details are at the end of `logs/application.log`.

| Message contains | Cause | Fix |
| --- | --- | --- |
| `Image file not found` | The path is wrong | Check the path. Put quotes around it if it has spaces. |
| `File is not a readable image` | The file is damaged, or is not a photo | Open it in an image viewer, then save it again as JPG or PNG |
| `No detections accepted` | Nothing passed the rules. This is not an error. | Compare the rejected lines with the `Rule:` line. If an animal was rejected at high confidence, check the spelling and capitals in `target_classes`. |
| `needs an upgrade first` | The database is from before schema version 1 | Back up, then run `python -m app.main` |
| `cannot be checked without changing it (attempt to write a readonly database)` | A save was cut off, for example by a power failure | Back up, including `seds.db-journal`. Then run `python -m app.main`, which undoes the unfinished save. |
| `file is not a database` | The database file is damaged or is something else | Restore a backup |
| `database is locked` | Another program is writing to the database | Close it, then run the photo again |
| `newer than the supported version` | A newer version of SEDS_V2 upgraded this database | Upgrade the code. Do not edit the database. |
| `Unrecognized detections` or `contains other tables` | The database was not made by SEDS_V2, or was changed by hand | Check that it is the right file, then restore a backup |
| `confidence_threshold must be`, `target_classes must` or `Missing configuration setting` | A value in `config/config.yaml` is missing or wrong | Correct it. The threshold is a number from 0 to 1, such as `0.85`. |
| `ParserError` or `ScannerError` | The layout of `config/config.yaml` is broken | Fix the indentation, or go back to the original with `git restore config/config.yaml` |
| `No module named 'app'`, or `No such file or directory: 'config/config.yaml'` | You are in the wrong folder | Go to the project folder |
| `No module named` with any other name, such as `yaml` or `cv2` | The environment is not active | Run `source venv/bin/activate` |
| `No detections in database/seds.db yet` on the dashboard | Nothing has been saved yet, or the dashboard was started from the wrong folder | Process a photo first. If you expected sightings, stop the dashboard, go to the project folder and start it again. |
| `the metadata file was not written` | The sightings are saved, but the evidence file is not | Free some disk space or fix the permissions of `captures/`. Do not run the photo again. |

If `yolov8n.pt` is missing, the program downloads a new copy from the internet without asking. To get the project's own copy back, run `git restore yolov8n.pt`.

## Test and release a code change

### Run the tests

These commands run only the safe tests, which use temporary files. Expect `158 passed`:

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests/unit/test_database.py tests/unit/test_component_injection.py tests/unit/test_dashboard.py tests/unit/test_evidence_manager.py tests/unit/test_main.py tests/unit/test_process_image.py tests/unit/test_rules_engine_validation.py -v
```

The tests use a fake detector, so also process the sample photo with the detection check above.

### Release it

1. Start a branch from an up-to-date `main` with `git switch -c my-change`.
2. Make the change and run the tests. Update `docs/ProjectGuide.md` and `docs/Runbook.md` if the change affects them.
3. Add each changed file by name with `git add path/to/file`. Check the list with `git status` before you commit.
4. Commit, then push with `git push -u origin my-change`.
5. Open a pull request into `main` on GitHub.
6. Wait for the `Tests` check to turn green. GitHub blocks the merge until it does.
7. Choose **Create a merge commit**, which keeps the history the project already uses.
8. Update each computer with the steps under Upgrade.

If `Tests` fails, open its details on the pull request. The step named **Check that tests left project data alone** fails when a test wrote to a project file or created a database. Use pytest's `tmp_path` in that test.
