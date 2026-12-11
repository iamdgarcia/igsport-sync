"""Command-line interface for igpsport-sync.

Credentials are taken from ``--email`` / ``--password`` flags, from the
``IGPSPORT_EMAIL`` / ``IGPSPORT_PASSWORD`` environment variables, or from an
interactive prompt. They are never written to disk or printed.
``summary`` works offline on local .FIT files and needs no credentials.
"""

from __future__ import annotations

import argparse
import csv
import datetime
import getpass
import json
import os
import sys

from . import __version__
from .api import AuthError, IgpsportClient, IgpsportError
from .fit import summarize_directory

SUMMARY_FIELDS = [
    "file", "ride_id", "date", "start", "duration_min", "distance_km",
    "avg_hr", "max_hr", "avg_power", "max_power", "normalized_power",
    "avg_cadence", "calories", "avg_speed_kmh", "tss",
]


def _parse_date(value, name):
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(
            f"{name} must be YYYY-MM-DD, got {value!r}") from None


def _check_range(start, end):
    if start and end and end < start:
        raise SystemExit("--end must not be before --start")


def resolve_credentials(args):
    """Email/password from flags, environment, or an interactive prompt."""
    email = args.email or os.environ.get("IGPSPORT_EMAIL")
    password = args.password or os.environ.get("IGPSPORT_PASSWORD")
    if not email and sys.stdin.isatty():
        email = input("iGPSPORT email: ").strip()
    if not password and sys.stdin.isatty():
        password = getpass.getpass("iGPSPORT password: ")
    if not email or not password:
        raise SystemExit(
            "Missing credentials: pass --email/--password, set "
            "IGPSPORT_EMAIL/IGPSPORT_PASSWORD, or run interactively.")
    return email, password


def _client(args):
    return IgpsportClient(region=args.region, auth_url=args.auth_url,
                          api_base=args.base_url)


def _login_client(args):
    email, password = resolve_credentials(args)
    client = _client(args)
    client.login(email, password)
    return client


def _fmt(value, width):
    text = "" if value is None else str(value)
    return text.ljust(width)


def _print_table(rows, columns):
    widths = [max(len(col), *(len(str(r.get(col) or "")) for r in rows))
              for col in columns]
    header = "  ".join(_fmt(col, w) for col, w in zip(columns, widths))
    print(header)
    print("  ".join("-" * w for w in widths))
    for row in rows:
        print("  ".join(_fmt(row.get(col), w)
                        for col, w in zip(columns, widths)))


def cmd_login(args):
    _login_client(args)
    print(f"Login OK ({args.region}). Token valid.")
    return 0


def cmd_list(args):
    _check_range(args.start, args.end)
    client = _login_client(args)
    activities = client.list_activities(start=args.start, end=args.end,
                                        limit=args.limit)
    if args.json:
        print(json.dumps(activities, indent=2))
        return 0
    if not activities:
        print("No activities found in the given range.")
        return 0
    _print_table(activities, ["date", "ride_id", "title", "distance_km",
                              "start_time"])
    print(f"{len(activities)} activities")
    return 0


def cmd_download(args):
    _check_range(args.start, args.end)
    client = _login_client(args)
    activities = client.list_activities(start=args.start, end=args.end,
                                        limit=args.limit)
    if not activities:
        print("No activities found in the given range.")
        return 0
    os.makedirs(args.out, exist_ok=True)
    downloaded, skipped, failed = [], [], []
    for activity in activities:
        filename = (f"igpsport_{activity['ride_id']}_{activity['date']}.fit"
                    if activity["date"]
                    else f"igpsport_{activity['ride_id']}.fit")
        dest = os.path.join(args.out, filename)
        if os.path.exists(dest) and not args.force:
            skipped.append(filename)
            continue
        try:
            client.download_fit(activity["ride_id"], dest)
            downloaded.append(filename)
            print(f"downloaded {filename}")
        except IgpsportError as exc:
            failed.append((filename, str(exc)))
            print(f"FAILED {filename}: {exc}", file=sys.stderr)
    print(f"downloaded: {len(downloaded)}, skipped (already present): "
          f"{len(skipped)}, failed: {len(failed)}")
    return 1 if failed else 0


def cmd_summary(args):
    if not os.path.isdir(args.directory):
        raise SystemExit(f"not a directory: {args.directory}")
    rides, errors = summarize_directory(args.directory, ftp_w=args.ftp)
    if rides:
        _print_table(rides, ["date", "duration_min", "distance_km", "avg_hr",
                             "avg_power", "normalized_power", "avg_cadence",
                             "tss"])
        total_hours = sum(r["duration_min"] or 0 for r in rides) / 60
        total_km = sum(r["distance_km"] or 0 for r in rides)
        line = (f"{len(rides)} rides, {total_hours:.1f} h, {total_km:.0f} km")
        if args.ftp:
            line += f", TSS total {sum(r['tss'] or 0 for r in rides)}"
        print(line)
    else:
        print("No .FIT files found.")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(rides, handle, indent=2)
        print(f"wrote {args.json}")
    if args.csv:
        with open(args.csv, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=SUMMARY_FIELDS)
            writer.writeheader()
            for ride in rides:
                writer.writerow({key: ride.get(key) for key in SUMMARY_FIELDS})
        print(f"wrote {args.csv}")
    for error in errors:
        print(f"FAILED {error['file']}: {error['error']}", file=sys.stderr)
    if errors:
        print(f"{len(errors)} file(s) failed to parse", file=sys.stderr)
        return 1
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="igpsport-sync",
        description="Download iGPSPORT cycling activities and summarise "
                    "their FIT files.")
    parser.add_argument("--version", action="version",
                        version=f"igpsport-sync {__version__}")
    parser.add_argument("--region", choices=["intl", "china"], default="intl",
                        help="iGPSPORT region (default: intl)")
    parser.add_argument("--base-url",
                        help="override the API base URL for the region")
    parser.add_argument("--auth-url",
                        help="override the login URL for the region")
    sub = parser.add_subparsers(dest="command", required=True)

    auth = argparse.ArgumentParser(add_help=False)
    auth.add_argument("--email",
                      help="iGPSPORT email (or IGPSPORT_EMAIL)")
    auth.add_argument("--password",
                      help="iGPSPORT password (or IGPSPORT_PASSWORD; "
                           "prompted interactively when omitted)")

    dates = argparse.ArgumentParser(add_help=False)
    dates.add_argument("--start", type=lambda v: _parse_date(v, "--start"),
                       help="first date, YYYY-MM-DD")
    dates.add_argument("--end", type=lambda v: _parse_date(v, "--end"),
                       help="last date, YYYY-MM-DD")
    dates.add_argument("--limit", type=int, default=None,
                       help="max activities to fetch")

    sub.add_parser("login", parents=[auth],
                   help="verify credentials and check the token works")

    list_parser = sub.add_parser("list", parents=[auth, dates],
                                 help="list activities in a date range")
    list_parser.add_argument("--json", action="store_true",
                             help="print activities as JSON")

    dl_parser = sub.add_parser("download", parents=[auth, dates],
                               help="download FIT files for a date range")
    dl_parser.add_argument("--out", default="igpsport-fit",
                           help="folder for the .FIT files "
                                "(default: igpsport-fit)")
    dl_parser.add_argument("--force", action="store_true",
                           help="re-download files that already exist")

    sum_parser = sub.add_parser(
        "summary",
        help="parse downloaded .FIT files (offline, no login needed)")
    sum_parser.add_argument("directory", help="folder with .FIT files")
    sum_parser.add_argument("--ftp", type=float, default=None,
                            help="FTP in watts; adds a TSS column")
    sum_parser.add_argument("--json", default=None,
                            help="write the summary as JSON to this file")
    sum_parser.add_argument("--csv", default=None,
                            help="write the summary as CSV to this file")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    # argparse gives date objects for --start/--end; the API wants strings.
    for name in ("start", "end"):
        value = getattr(args, name, None)
        if value is not None:
            setattr(args, name, value.isoformat())
    try:
        if args.command == "login":
            return cmd_login(args)
        if args.command == "list":
            return cmd_list(args)
        if args.command == "download":
            return cmd_download(args)
        if args.command == "summary":
            return cmd_summary(args)
    except (IgpsportError, AuthError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    parser.error(f"unknown command {args.command!r}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
