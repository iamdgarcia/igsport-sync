"""Generate synthetic .FIT fixtures for the test suite.

No real activity data is used: fixed, clearly fake values on fixed dates.
Run from the repo root::

    python tests/make_fixtures.py

The writer builds a minimal valid FIT file: 14-byte header, one session
definition + message, one record definition + a few record messages, and
the file CRC. Values are already scaled the way the FIT profile expects
(distance in 1/100 m, speed in 1/1000 m/s, times in 1/1000 s).
"""

from __future__ import annotations

import datetime
import os
import struct

FIT_EPOCH = 631065600  # 1989-12-31 00:00:00 UTC as a Unix timestamp
OUT_DIR = os.path.join(os.path.dirname(__file__), "fixtures")

# FIT base types, exactly as fitparse (and the FIT spec) encodes them in
# definition messages: 1-byte types use the bare number, multi-byte types
# carry the 0x80 bit. uint8 = 0x02, uint16 = 0x84, uint32 = 0x86.
# Anything else falls back to the byte type and misparses.
UINT8, UINT16, UINT32 = 0x02, 0x84, 0x86
INVALID_U8, INVALID_U16 = 0xFF, 0xFFFF


def _crc16(data, crc=0):
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc & 0xFFFF


def _definition(local_msg, global_msg, fields):
    out = bytearray([0x40 | local_msg, 0x00, 0x00])
    out += struct.pack("<H", global_msg)
    out.append(len(fields))
    for number, size, base_type in fields:
        out += bytes([number, size, base_type])
    return bytes(out)


def _fit_timestamp(moment):
    return int(moment.replace(tzinfo=datetime.timezone.utc).timestamp()) - FIT_EPOCH


def write_fit(path, *, start, duration_s, distance_m, calories, avg_speed_ms,
              avg_hr=None, max_hr=None, avg_cadence=None, avg_power=None,
              max_power=None, normalized_power=None, records=()):
    """Write one minimal FIT file.

    ``records`` is a list of dicts with keys timestamp, heart_rate, cadence,
    distance_m, speed_ms, power. Heart-rate fields are omitted entirely when
    ``avg_hr`` is None, mirroring a ride recorded without a heart-rate strap.
    """
    # Field numbers from the FIT profile (fitparse, SDK 20.8): 14 avg_speed,
    # 16 avg_heart_rate, 17 max_heart_rate, 18 avg_cadence, 20 avg_power,
    # 21 max_power, 34 normalized_power. (13 is total_fat_calories and 28
    # is trigger — not the fields their names might suggest.)
    data = bytearray()
    session_fields = [(253, 4, UINT32), (2, 4, UINT32), (7, 4, UINT32),
                      (8, 4, UINT32), (9, 4, UINT32), (11, 2, UINT16),
                      (14, 2, UINT16)]
    if avg_hr is not None:
        session_fields += [(16, 1, UINT8), (17, 1, UINT8)]
    session_fields += [(18, 1, UINT8), (20, 2, UINT16), (21, 2, UINT16),
                       (34, 2, UINT16)]
    data += _definition(0, 18, session_fields)
    ts = _fit_timestamp(start)
    values = [struct.pack("<I", ts), struct.pack("<I", ts),
              struct.pack("<I", duration_s * 1000),
              struct.pack("<I", duration_s * 1000),
              struct.pack("<I", distance_m * 100),
              struct.pack("<H", calories),
              struct.pack("<H", round(avg_speed_ms * 1000))]
    if avg_hr is not None:
        values += [struct.pack("<B", avg_hr), struct.pack("<B", max_hr)]
    values += [struct.pack("<B", avg_cadence or 0),
               struct.pack("<H", avg_power or 0),
               struct.pack("<H", max_power or 0),
               struct.pack("<H", normalized_power or 0)]
    data += bytes([0x00]) + b"".join(values)

    record_fields = [(253, 4, UINT32)]
    if avg_hr is not None:
        record_fields.append((3, 1, UINT8))
    record_fields += [(4, 1, UINT8), (5, 4, UINT32), (6, 2, UINT16),
                      (7, 2, UINT16)]
    data += _definition(1, 20, record_fields)
    for record in records:
        values = [struct.pack("<I", _fit_timestamp(record["timestamp"]))]
        if avg_hr is not None:
            values.append(struct.pack("<B", record.get("heart_rate", 0)))
        values += [struct.pack("<B", record.get("cadence", 0)),
                   struct.pack("<I", round(record.get("distance_m", 0) * 100)),
                   struct.pack("<H", round(record.get("speed_ms", 0) * 1000)),
                   struct.pack("<H", record.get("power", 0))]
        data += bytes([0x01]) + b"".join(values)

    header = bytearray([14, 0x20, 0x54, 0x08])
    header += struct.pack("<I", len(data))
    header += b".FIT"
    header += struct.pack("<H", _crc16(bytes(header)))
    blob = bytes(header) + bytes(data)
    blob += struct.pack("<H", _crc16(bytes(data)))
    with open(path, "wb") as handle:
        handle.write(blob)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    start = datetime.datetime(2026, 1, 1, 8, 0)
    records = [
        {"timestamp": start + datetime.timedelta(minutes=m),
         "heart_rate": 135 + m, "cadence": 85,
         "distance_m": 8000 * (i + 1), "speed_ms": 7.4, "power": 200}
        for i, m in enumerate((0, 20, 40, 60, 80))
    ]
    write_fit(os.path.join(OUT_DIR, "ride_full.fit"),
              start=start, duration_s=5400, distance_m=40000, calories=1200,
              avg_speed_ms=7.41, avg_hr=140, max_hr=165, avg_cadence=85,
              avg_power=200, max_power=450, normalized_power=210,
              records=records)
    start2 = datetime.datetime(2026, 1, 2, 9, 30)
    records2 = [
        {"timestamp": start2 + datetime.timedelta(minutes=m), "cadence": 80,
         "distance_m": 8000 * (i + 1), "speed_ms": 6.9, "power": 180}
        for i, m in enumerate((0, 20, 40))
    ]
    write_fit(os.path.join(OUT_DIR, "ride_no_hr.fit"),
              start=start2, duration_s=3600, distance_m=25000, calories=800,
              avg_speed_ms=6.94, avg_hr=None, max_hr=None, avg_cadence=80,
              avg_power=180, max_power=400, normalized_power=185,
              records=records2)
    print(f"wrote fixtures to {OUT_DIR}")


if __name__ == "__main__":
    main()
