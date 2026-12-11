# igpsport-sync

Download your cycling activities from iGPSPORT and summarise their FIT
files — from the command line, with no cloud service in between.

iGPSPORT bike computers (iGS series — iGS620, iGS630, iGS800 and the rest
of the range) record rides in the iGPSPORT app, but there is no official
public API and no bulk export in the app. This tool talks to the same
endpoints the community tools use, downloads the original `.FIT` files for
a date range, and prints a summary table (duration, distance, heart rate,
power, cadence, calories, and TSS when you give it your FTP).

If you want your iGPSPORT rides out of the app — into Garmin Connect,
intervals.icu, a spreadsheet, or just a local backup — this is the way to
get the original FIT files in bulk, with the full power and heart-rate
streams.

## Why this exists

Strava used to be the easy way to get rides out of iGPSPORT, but since
1 June 2026 creating a Strava API app requires a paid Strava subscription,
so there is no free API route for your own activities any more. Going
straight to iGPSPORT avoids that entirely — and it also gives you the
original FIT files, with full power and heart-rate streams.

## Install

Python 3.10 or newer.

```sh
pipx install git+https://github.com/iamdgarcia/igsport-sync.git
# or, from a checkout:
pip install .
```

## Quick start

```sh
# 1. Check your credentials work (prompts for the password)
igpsport-sync login

# 2. See what you rode in a date range
igpsport-sync list --start 2026-09-01 --end 2026-12-10

# 3. Download the FIT files
igpsport-sync download --start 2026-09-01 --end 2026-12-10 --out rides

# 4. Summarise them (works offline, no login needed)
igpsport-sync summary rides --ftp 270 --csv rides.csv --json rides.json
```

## Authentication

iGPSPORT logs in with email + password (there is no API key or OAuth
flow). Credentials are taken, in order, from:

1. `--email` / `--password` flags,
2. the `IGPSPORT_EMAIL` / `IGPSPORT_PASSWORD` environment variables,
3. an interactive prompt (`getpass`, so the password is not echoed).

They are never written to disk or printed. Every command except `summary`
needs them.

Two regions are supported (default: international):

```sh
igpsport-sync --region china login   # accounts on app.igpsport.cn
```

If iGPSPORT moves an endpoint, `--base-url` and `--auth-url` override the
defaults for the region.

## Commands

### `login`

Verifies your credentials and that the token works.

```sh
igpsport-sync login
igpsport-sync --region china login
```

### `list`

Lists activities in a date range. Dates are `YYYY-MM-DD`, inclusive.

```sh
igpsport-sync list --start 2026-09-01 --end 2026-12-10
igpsport-sync list --start 2026-09-01 --json > activities.json
```

### `download`

Downloads one `.FIT` file per activity into `--out` (default
`igpsport-fit`). Files are named `igpsport_<rideId>_<date>.fit` and are
skipped when already present, unless `--force` is given.

```sh
igpsport-sync download --start 2026-09-01 --end 2026-12-10 --out rides
```

### `summary`

Parses the `.FIT` files in a folder. Needs no login and works offline.

```sh
igpsport-sync summary rides --ftp 270
igpsport-sync summary rides --ftp 270 --csv rides.csv --json rides.json
```

Output columns:

| Column | Meaning |
|---|---|
| `file` | FIT file name |
| `ride_id` | iGPSPORT activity id (from the file name, when present) |
| `date`, `start` | local start date/time of the ride |
| `duration_min` | moving time, minutes |
| `distance_km` | distance, km |
| `avg_hr`, `max_hr` | average / max heart rate, bpm (empty when no strap) |
| `avg_power`, `max_power`, `normalized_power` | power, watts |
| `avg_cadence` | cadence, rpm |
| `calories` | kcal |
| `avg_speed_kmh` | average speed, km/h |
| `tss` | Training Stress Score, only with `--ftp` |

## TSS

With `--ftp`, each ride gets a TSS:

```
TSS = hours × (normalized_power / FTP)² × 100
```

Pass the FTP from your Garmin account to get values comparable to the
TSS Garmin itself computes for your rides (Garmin's cycling TSS uses the
FTP set there). Without `--ftp` there is no TSS column.

## Avoiding duplicates with Garmin

If you record a ride on both your Garmin watch and your iGPSPORT computer
(same day, same duration and distance), it is the same ride twice. Before
importing iGPSPORT rides anywhere that already has your Garmin activities,
match on date + duration + distance and keep only one copy.

## Limitations

- **Unofficial API.** iGPSPORT does not publish or support this API; it
  can change or break without notice. The endpoints used here are the ones
  documented by the community tools (see below).
- **Cycling only.** The activity list covers rides recorded on iGPSPORT
  head units. There is no sleep, HRV, resting heart rate or step data —
  iGPSPORT does not record any of that.
- **FIT files only.** Download gives you the original `.FIT` per ride;
  there is no GPX/TCX export in this tool.
- **Login is the least-tested step.** The list/detail/download paths were
  verified to exist behind authentication; the full login flow needs a real
  account. If login fails, check your credentials first, then open an
  issue with the (redacted) error message.

## How it was verified

- `summary` was run against 29 real downloaded rides: 29 parsed, 0 errors
  (28 from September–December 2026, plus one from 10 December 2026 fetched
  to load a real ride into a training log: 51.1 km, TSS 126).
- The TSS formula was cross-checked against the TSS Garmin itself computes
  for power-based rides: mean absolute error around 5 TSS points.
- The international list, detail and download paths answer with an
  authentication error (not 404) when called without a token, confirming
  the routes exist.
- The test suite uses only synthetic FIT files (see `tests/fixtures`,
  generated by `tests/make_fixtures.py`); no real activity data is in this
  repo.

## Development

```sh
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
python tests/make_fixtures.py   # regenerate tests/fixtures/*.fit
```

## Prior art

This tool builds on the endpoints documented by the community:

- [intervalssync](https://github.com/KirillSugonyakin/intervalssync)
  (iGPSPORT → intervals.icu, including the international `Auth/Login`
  flow and the `Activity/ActivityList` endpoint)
- [running_page](https://github.com/yihong0618/running_page)
  (`igpsport_sync.py`: China login, `queryMyActivity`, `getDownloadUrl`)
- [igpsport_sync](https://github.com/NenoSann/igpsport_sync) (Go port of
  the above)

## License

MIT. See [LICENSE](LICENSE).
