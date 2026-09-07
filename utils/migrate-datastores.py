#!/usr/bin/env python3
"""Migrate the OCBA Capture Customize Layout Plugin datastore configuration
from one DHIS2 instance to another.

It copies these datastore entries:

    - ocba-capture-customise-layout-plugin/settings
    - capture/enrollmentEventEditLayout
    - capture/enrollmentEventNewLayout
    - capture/enrollmentOverviewLayout

reading them from the source instance and writing them to the destination
instance (creating the key if missing, overwriting it otherwise).
Note that the capture datastore needs a superuser account to be able to write to it.

Example:

    python3 migrate-datastores.py \\
        --source-url https://source.instance.org \\
        --source-auth admin:district \\
        --dest-url https://dest.instance.org \\
        --dest-auth admin:district
"""

import argparse
import base64
import json
import sys
import urllib.error
import urllib.request

DATASTORE_ENTRIES = [
    ("ocba-capture-customise-layout-plugin", "settings"),
    ("capture", "enrollmentEventEditLayout"),
    ("capture", "enrollmentEventNewLayout"),
    ("capture", "enrollmentOverviewLayout"),
]

CAPTURE_DATA_ENTRY_FORMS_KEY = ("capture", "dataEntryForms")


def parse_auth(value):
    if ":" not in value:
        raise argparse.ArgumentTypeError("credentials must be in 'username:password' format")
    username, password = value.split(":", 1)
    if not username:
        raise argparse.ArgumentTypeError("username must not be empty")
    return username, password


def parse_args():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--source-url",
        required=True,
        help="Base URL of the configured (source) DHIS2 server, e.g. https://source.instance.org",
    )
    parser.add_argument(
        "--source-auth",
        required=True,
        type=parse_auth,
        metavar="USERNAME:PASSWORD",
        help="Credentials for the source server",
    )
    parser.add_argument(
        "--dest-url",
        required=True,
        help="Base URL of the receiving (destination) DHIS2 server, e.g. https://dest.instance.org",
    )
    parser.add_argument(
        "--dest-auth",
        required=True,
        type=parse_auth,
        metavar="USERNAME:PASSWORD",
        help="Credentials for the destination server",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help=(
            "Fetch from the source and report which namespace/key entries would be "
            "updated, writing their contents to the dry-run file instead of touching "
            "the destination"
        ),
    )
    parser.add_argument(
        "--dry-run-file",
        default="migrate-datastores.dry-run.json",
        help="Path of the JSON file written by --dry-run (default: %(default)s)",
    )
    return parser.parse_args()


def build_request(url, auth, method, data=None):
    username, password = auth
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    headers = {
        "Authorization": f"Basic {token}",
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
    }
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    return urllib.request.Request(url, data=body, headers=headers, method=method)


def send(request):
    try:
        with urllib.request.urlopen(request) as response:
            raw = response.read().decode()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as error:
        raw = error.read().decode()
        return error.code, raw


def datastore_url(base_url, namespace, key):
    return f"{base_url.rstrip('/')}/api/dataStore/{namespace}/{key}"


def fetch_entry(base_url, auth, namespace, key):
    url = datastore_url(base_url, namespace, key)
    status, payload = send(build_request(url, auth, "GET"))
    if status == 200:
        return payload
    if status == 404:
        return None
    raise RuntimeError(f"failed to read {namespace}/{key} from source (HTTP {status}): {payload}")


def ensure_capture_data_entry_forms(base_url, auth, dry_run):
    """Replicate the Tracker Plugin Configurator start-up call that creates the
    "capture/dataEntryForms" key, but only when it is missing. The plugin does
    not use this key, but the Configurator app expects it to exist."""
    namespace, key = CAPTURE_DATA_ENTRY_FORMS_KEY
    label = f"{namespace}/{key}"
    check_url = datastore_url(base_url, namespace, key)
    status, payload = send(build_request(check_url, auth, "GET"))
    if status == 200:
        print(f"[OK]    {label}: already present on destination")
        return
    if status != 404:
        raise RuntimeError(f"failed to check {label} on destination (HTTP {status}): {payload}")

    if dry_run:
        print(f"[DRY]   {label}: would be created (PUT empty object)")
        return

    put_url = f"{base_url.rstrip('/')}/api/40/dataStore/{namespace}/{key}"
    status, payload = send(build_request(put_url, auth, "PUT", {}))
    if status in (200, 201):
        print(f"[OK]    {label}: created on destination")
        return
    raise RuntimeError(f"failed to create {label} on destination (HTTP {status}): {payload}")


def write_entry(base_url, auth, namespace, key, value):
    url = datastore_url(base_url, namespace, key)
    status, payload = send(build_request(url, auth, "POST", value))
    if status in (200, 201):
        return "created"
    if status == 409:
        status, payload = send(build_request(url, auth, "PUT", value))
        if status in (200, 201):
            return "updated"
    raise RuntimeError(f"failed to write {namespace}/{key} to destination (HTTP {status}): {payload}")


def main():
    args = parse_args()

    exit_code = 0
    dry_run_dump = {}

    if any(namespace == "capture" for namespace, _ in DATASTORE_ENTRIES):
        try:
            ensure_capture_data_entry_forms(args.dest_url, args.dest_auth, args.dry_run)
        except RuntimeError as error:
            print(f"[ERROR] {error}", file=sys.stderr)
            exit_code = 1

    for namespace, key in DATASTORE_ENTRIES:
        label = f"{namespace}/{key}"
        try:
            value = fetch_entry(args.source_url, args.source_auth, namespace, key)
        except RuntimeError as error:
            print(f"[ERROR] {label}: {error}", file=sys.stderr)
            exit_code = 1
            continue

        if value is None:
            print(f"[SKIP]  {label}: not found on source")
            continue

        if args.dry_run:
            print(f"[DRY]   {label}: would be updated on destination")
            dry_run_dump[label] = value
            continue

        try:
            action = write_entry(args.dest_url, args.dest_auth, namespace, key, value)
            print(f"[OK]    {label}: {action} on destination")
        except RuntimeError as error:
            print(f"[ERROR] {label}: {error}", file=sys.stderr)
            exit_code = 1

    if args.dry_run and dry_run_dump:
        with open(args.dry_run_file, "w", encoding="utf-8") as dump_file:
            json.dump(dry_run_dump, dump_file, indent=2, ensure_ascii=False)
            dump_file.write("\n")
        print(f"[DRY]   wrote datastore contents for {len(dry_run_dump)} entries to {args.dry_run_file}")

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
