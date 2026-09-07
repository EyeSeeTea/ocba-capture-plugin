#!/usr/bin/env python3
"""Migrate the OCBA Capture Customize Layout Plugin datastore configuration
between DHIS2 instances.

It handles these datastore entries:

    - ocba-capture-customise-layout-plugin/settings
    - capture/enrollmentEventEditLayout
    - capture/enrollmentEventNewLayout
    - capture/enrollmentOverviewLayout

Writing a key creates it if missing and overwrites it otherwise. Note that the
capture datastore needs a superuser account to be able to write to it.

Three subcommands:

    export    Read the entries from an instance into a JSON file.
    import    Write the entries from a JSON file into an instance.
    migrate   Read from a source instance and write to a destination instance
              in one step (no file involved).

Use export + import when the source and the destination cannot reach each other
directly (behind a VPN, not exposed to the internet, ...): run export where the
source is reachable, move the JSON file, then run import where the destination
is reachable.

The capture layout entries reference the plugin by an absolute URL whose host is
the instance the config was created on. On 'import' and 'migrate' that host is
rewritten to the destination host.

Examples:

    python3 migrate-datastores.py export \\
        --url https://source.instance.org --auth admin:district \\
        --output datastore-export.json

    python3 migrate-datastores.py import \\
        --input datastore-export.json \\
        --url https://dest.instance.org --auth admin:district

    python3 migrate-datastores.py migrate \\
        --source-url https://source.instance.org --source-auth admin:district \\
        --dest-url https://dest.instance.org --dest-auth admin:district

'import' and 'migrate' can target several destinations at once (same
credentials for all): repeat --url / --dest-url, or point --urls-file /
--dest-urls-file at a file with one base URL per line (# comments allowed).
"""

import argparse
import base64
import copy
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

DATASTORE_ENTRIES = [
    ("ocba-capture-customise-layout-plugin", "settings"),
    ("capture", "enrollmentEventEditLayout"),
    ("capture", "enrollmentEventNewLayout"),
    ("capture", "enrollmentOverviewLayout"),
]

CAPTURE_DATA_ENTRY_FORMS_KEY = ("capture", "dataEntryForms")

DEFAULT_EXPORT_FILE = "datastore-export.json"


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
    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser(
        "export", help="Read the entries from an instance into a JSON file"
    )
    export_parser.add_argument(
        "--url", required=True, help="Base URL of the source DHIS2 server"
    )
    export_parser.add_argument(
        "--auth", required=True, type=parse_auth, metavar="USERNAME:PASSWORD",
        help="Credentials for the source server",
    )
    export_parser.add_argument(
        "--output", default=DEFAULT_EXPORT_FILE,
        help="Path of the JSON file to write (default: %(default)s)",
    )
    export_parser.set_defaults(func=cmd_export)

    import_parser = subparsers.add_parser(
        "import", help="Write the entries from a JSON file into an instance"
    )
    import_parser.add_argument(
        "--input", required=True, help="Path of the JSON file to read (as written by 'export')"
    )
    import_dest = import_parser.add_mutually_exclusive_group(required=True)
    import_dest.add_argument(
        "--url", action="append", dest="urls", metavar="URL",
        help="Base URL of a destination DHIS2 server (repeat for several)",
    )
    import_dest.add_argument(
        "--urls-file",
        help="File with one destination base URL per line (# comments allowed)",
    )
    import_parser.add_argument(
        "--auth", required=True, type=parse_auth, metavar="USERNAME:PASSWORD",
        help="Credentials for the destination server(s)",
    )
    import_parser.add_argument(
        "--dry-run", action="store_true",
        help="Report which namespace/key entries would be written, without touching the destination",
    )
    import_parser.set_defaults(func=cmd_import)

    migrate_parser = subparsers.add_parser(
        "migrate", help="Read from a source instance and write to a destination instance"
    )
    migrate_parser.add_argument(
        "--source-url", required=True, help="Base URL of the source DHIS2 server"
    )
    migrate_parser.add_argument(
        "--source-auth", required=True, type=parse_auth, metavar="USERNAME:PASSWORD",
        help="Credentials for the source server",
    )
    migrate_dest = migrate_parser.add_mutually_exclusive_group(required=True)
    migrate_dest.add_argument(
        "--dest-url", action="append", dest="dest_urls", metavar="URL",
        help="Base URL of a destination DHIS2 server (repeat for several)",
    )
    migrate_dest.add_argument(
        "--dest-urls-file",
        help="File with one destination base URL per line (# comments allowed)",
    )
    migrate_parser.add_argument(
        "--dest-auth", required=True, type=parse_auth, metavar="USERNAME:PASSWORD",
        help="Credentials for the destination server(s)",
    )
    migrate_parser.add_argument(
        "--dry-run", action="store_true",
        help="Report which namespace/key entries would be written, without touching the destination",
    )
    migrate_parser.set_defaults(func=cmd_migrate)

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
    except urllib.error.URLError as error:
        return 0, f"could not reach {request.full_url}: {error.reason}"


def datastore_url(base_url, namespace, key):
    return f"{base_url.rstrip('/')}/api/dataStore/{namespace}/{key}"


def fetch_entry(base_url, auth, namespace, key):
    url = datastore_url(base_url, namespace, key)
    status, payload = send(build_request(url, auth, "GET"))
    if status == 200:
        return payload
    if status == 404:
        return None
    raise RuntimeError(f"failed to read {namespace}/{key} (HTTP {status}): {payload}")


def ensure_capture_data_entry_forms(base_url, auth, dry_run):
    """Replicate the Tracker Plugin Configurator start-up call that creates the
    "capture/dataEntryForms" key, but only when it is missing. The plugin does
    not use this key, but the Configurator app expects it to exist."""
    namespace, key = CAPTURE_DATA_ENTRY_FORMS_KEY
    label = f"{namespace}/{key}"

    if dry_run:
        print(f"[DRY]   {label}: would be created if missing (PUT empty object)")
        return

    check_url = datastore_url(base_url, namespace, key)
    status, payload = send(build_request(check_url, auth, "GET"))
    if status == 200:
        print(f"[OK]    {label}: already present on destination")
        return
    if status != 404:
        raise RuntimeError(f"failed to check {label} on destination (HTTP {status}): {payload}")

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


def rewrite_plugin_sources(value, base_url):
    """Point every plugin "source" URL at base_url's host.

    The capture layout entries reference the plugin as, e.g.:

        {"type": "plugin",
         "source": "http://origin-host/api/apps/OCBA-.../plugin.html"}

    The host in that URL is the instance the config was created on, so it has to
    be swapped for the destination host on every import/migrate.
    Returns the number of URLs rewritten."""
    target = urllib.parse.urlsplit(base_url)
    count = 0

    def walk(node):
        nonlocal count
        if isinstance(node, dict):
            for node_key, node_value in node.items():
                if node_key == "source" and isinstance(node_value, str) and "://" in node_value:
                    parts = urllib.parse.urlsplit(node_value)
                    rewritten = urllib.parse.urlunsplit(
                        (target.scheme, target.netloc, parts.path, parts.query, parts.fragment)
                    )
                    if rewritten != node_value:
                        node[node_key] = rewritten
                        count += 1
                else:
                    walk(node_value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(value)
    return count


def collect_from_instance(base_url, auth):
    """Read every configured entry from an instance.

    Returns (entries, exit_code) where entries maps "namespace/key" to its
    value; keys missing on the instance are skipped."""
    entries = {}
    exit_code = 0
    for namespace, key in DATASTORE_ENTRIES:
        label = f"{namespace}/{key}"
        try:
            value = fetch_entry(base_url, auth, namespace, key)
        except RuntimeError as error:
            print(f"[ERROR] {label}: {error}", file=sys.stderr)
            exit_code = 1
            continue
        if value is None:
            print(f"[SKIP]  {label}: not found on source")
            continue
        entries[label] = value
        print(f"[OK]    {label}: read from source")
    return entries, exit_code


def collect_from_file(path):
    with open(path, encoding="utf-8") as dump_file:
        data = json.load(dump_file)
    if not isinstance(data, dict):
        raise RuntimeError(f"{path}: expected a JSON object keyed by 'namespace/key'")
    known = {f"{namespace}/{key}" for namespace, key in DATASTORE_ENTRIES}
    entries = {}
    for label, value in data.items():
        if label not in known:
            print(f"[SKIP]  {label}: not a managed datastore entry")
            continue
        entries[label] = value
    return entries


def read_urls_file(path):
    urls = []
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if line and not line.startswith("#"):
                urls.append(line)
    return urls


def resolve_destinations(urls, urls_file):
    """Return the list of destination base URLs from either --url (repeated) or
    a --urls-file, raising RuntimeError if the result is empty."""
    destinations = read_urls_file(urls_file) if urls_file else list(urls or [])
    if not destinations:
        source = urls_file if urls_file else "the given --url option(s)"
        raise RuntimeError(f"no destination URLs found in {source}")
    return destinations


def apply_to_destinations(destinations, auth, entries, dry_run):
    exit_code = 0
    for index, base_url in enumerate(destinations):
        if len(destinations) > 1:
            if index > 0:
                print()
            print(f"=== destination: {base_url} ===")
        # Each destination gets its own copy: the plugin "source" rewrite mutates
        # the entry values in place, and the host differs per destination.
        exit_code |= apply_to_instance(base_url, auth, copy.deepcopy(entries), dry_run)
    return exit_code


def apply_to_instance(base_url, auth, entries, dry_run):
    exit_code = 0

    if any(label.split("/", 1)[0] == "capture" for label in entries):
        try:
            ensure_capture_data_entry_forms(base_url, auth, dry_run)
        except RuntimeError as error:
            print(f"[ERROR] {error}", file=sys.stderr)
            exit_code = 1

    for label, value in entries.items():
        namespace, key = label.split("/", 1)
        rewritten = rewrite_plugin_sources(value, base_url)
        if rewritten:
            host = urllib.parse.urlsplit(base_url)
            print(
                f"[INFO]  {label}: pointed {rewritten} plugin source URL(s) "
                f"at {host.scheme}://{host.netloc}"
            )
        if dry_run:
            print(f"[DRY]   {label}: would be written to destination")
            continue
        try:
            action = write_entry(base_url, auth, namespace, key, value)
            print(f"[OK]    {label}: {action} on destination")
        except RuntimeError as error:
            print(f"[ERROR] {label}: {error}", file=sys.stderr)
            exit_code = 1

    return exit_code


def cmd_export(args):
    entries, exit_code = collect_from_instance(args.url, args.auth)
    with open(args.output, "w", encoding="utf-8") as dump_file:
        json.dump(entries, dump_file, indent=2, ensure_ascii=False)
        dump_file.write("\n")
    print(f"[OK]    wrote {len(entries)} entries to {args.output}")
    return exit_code


def cmd_import(args):
    try:
        destinations = resolve_destinations(args.urls, args.urls_file)
        entries = collect_from_file(args.input)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1
    if not entries:
        print("[ERROR] no managed datastore entries found in the input file", file=sys.stderr)
        return 1
    return apply_to_destinations(destinations, args.auth, entries, args.dry_run)


def cmd_migrate(args):
    try:
        destinations = resolve_destinations(args.dest_urls, args.dest_urls_file)
    except (OSError, RuntimeError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1
    entries, exit_code = collect_from_instance(args.source_url, args.source_auth)
    exit_code |= apply_to_destinations(destinations, args.dest_auth, entries, args.dry_run)
    return exit_code


def main():
    args = parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
