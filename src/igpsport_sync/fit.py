"""Parse iGPSPORT .FIT files and compute training load (TSS).

The parsing follows the session/record fields an iGPSPORT head unit writes:
duration, distance, heart rate, power (average, max, normalised), cadence
and calories. ``summary`` works fully offline on already-downloaded files.
"""

from __future__ import annotations

import glob
import os
import re

from fitparse import FitFile

_RIDE_ID_RE = re.compile(r"igpsport_(\d+)_")


def compute_tss(duration_min, normalized_power, ftp_w):
    """Training Stress Score: hours * (NP / FTP)^2 * 100.

    Returns None when any input is missing (no power meter data, or no FTP
    given). Garmin's own cycling TSS uses the FTP set in the rider's Garmin
    account, so pass that number as ``ftp_w`` to get comparable values.
    """
    if duration_min is None or normalized_power is None or not ftp_w:
        return None
    if ftp_w <= 0:
        return None
    return round((duration_min / 60) * (normalized_power / ftp_w) ** 2 * 100)


def _ride_id_from_filename(path):
    match = _RIDE_ID_RE.search(os.path.basename(path))
    return int(match.group(1)) if match else None


def parse_fit_file(path):
    """Parse one .FIT file into a summary dict.

    Raises ValueError when the file has no session message, and propagates
    fitparse errors for corrupt files.
    """
    fit = FitFile(str(path))  # fitparse wants a str path, not a Path object
    session = None
    has_hr = has_power = has_cad = False
    for message in fit.get_messages("session"):
        session = {field.name: field.value for field in message.fields}
    for message in fit.get_messages("record"):
        names = {field.name for field in message.fields
                 if field.value is not None}
        if "heart_rate" in names:
            has_hr = True
        if "power" in names:
            has_power = True
        if "cadence" in names:
            has_cad = True
        if has_hr and has_power and has_cad:
            break
    if session is None:
        raise ValueError("no session message in FIT file")
    start = session.get("start_time")
    elapsed = session.get("total_timer_time") or session.get("total_elapsed_time")
    avg_speed = session.get("avg_speed")
    return {
        "file": os.path.basename(path),
        "ride_id": _ride_id_from_filename(path),
        "start": start.isoformat() if start is not None else None,
        "date": start.date().isoformat() if start is not None else None,
        "duration_min": round(elapsed / 60, 1) if elapsed else None,
        "distance_km": round(session.get("total_distance", 0) / 1000, 2),
        "avg_hr": session.get("avg_heart_rate"),
        "max_hr": session.get("max_heart_rate"),
        "avg_power": session.get("avg_power"),
        "max_power": session.get("max_power"),
        "normalized_power": session.get("normalized_power"),
        "avg_cadence": session.get("avg_cadence"),
        "calories": session.get("total_calories"),
        "avg_speed_kmh": round(avg_speed * 3.6, 1) if avg_speed else None,
        "has_hr_stream": has_hr,
        "has_power_stream": has_power,
        "has_cadence_stream": has_cad,
    }


def summarize_directory(directory, ftp_w=None):
    """Parse every .FIT file in ``directory`` (sorted by date).

    Returns ``(rides, errors)``; a file that fails to parse is reported in
    ``errors`` instead of aborting the whole run.
    """
    files = sorted(
        glob.glob(os.path.join(directory, "*.fit"))
        + glob.glob(os.path.join(directory, "*.FIT")))
    rides, errors = [], []
    for path in files:
        try:
            ride = parse_fit_file(path)
            ride["tss"] = (compute_tss(ride["duration_min"],
                                       ride["normalized_power"], ftp_w)
                           if ftp_w else None)
            rides.append(ride)
        except Exception as exc:  # noqa: BLE001 - report per file, keep going
            errors.append({"file": os.path.basename(path), "error": str(exc)})
    rides.sort(key=lambda ride: (ride.get("date") or "", ride.get("start") or ""))
    return rides, errors
