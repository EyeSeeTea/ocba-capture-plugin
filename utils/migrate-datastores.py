#!/usr/bin/env python3
"""Copy the OCBA Capture Customize Layout Plugin datastore configuration
between DHIS2 instances and/or JSON files.

Managed datastore entries:

    - ocba-capture-customise-layout-plugin/settings
    - capture/enrollmentEventEditLayout
    - capture/enrollmentEventNewLayout
    - capture/enrollmentOverviewLayout

--source and --dest are each either a DHIS2 base URL (starts with http:// or
https://) or a path to a JSON file. The same command covers every case:

    # migrate: instance -> instance
    migrate-datastores.py \\
        --source https://src --source-auth admin:district \\
        --dest https://dst --dest-auth admin:district

    # export: instance -> file
    migrate-datastores.py \\
        --source https://src --source-auth admin:district \\
        --dest datastore-export.json

    # import: file -> instance(s)   (when src and dst can't reach each other)
    migrate-datastores.py \\
        --source datastore-export.json \\
        --dest https://dst --dest-auth admin:district

Several destinations (same credentials) can be given by repeating --dest, or via
--dest-file with one URL or path per line ('#' comments allowed).

--install-zip PATH uploads an app/plugin build ZIP to each URL destination
(POST /api/apps) before the datastore entries are written, so the plugin app is
in place before the config that references it.

Writing a datastore key creates it if missing and overwrites it otherwise; the
capture namespace needs a superuser account. The capture layout entries
reference the plugin by an absolute URL whose host is rewritten to each
destination instance's host on write.
"""

import argparse
import base64
import copy
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
import uuid

DATASTORE_ENTRIES = [
    ("ocba-capture-customise-layout-plugin", "settings"),
    ("capture", "enrollmentEventEditLayout"),
    ("capture", "enrollmentEventNewLayout"),
    ("capture", "enrollmentOverviewLayout"),
]

MANAGED_LABELS = [f"{namespace}/{key}" for namespace, key in DATASTORE_ENTRIES]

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
        "--source", required=True, metavar="URL_OR_FILE",
        help="DHIS2 base URL or JSON file to read the datastore entries from",
    )
    parser.add_argument(
        "--source-auth", type=parse_auth, metavar="USERNAME:PASSWORD",
        help="Credentials for --source (required when it is a URL)",
    )
    dest_group = parser.add_mutually_exclusive_group(required=True)
    dest_group.add_argument(
        "--dest", action="append", dest="dests", metavar="URL_OR_FILE",
        help="DHIS2 base URL or JSON file to write to (repeat for several)",
    )
    dest_group.add_argument(
        "--dest-file", metavar="FILE",
        help="File with one destination URL or path per line ('#' comments allowed)",
    )
    parser.add_argument(
        "--dest-auth", type=parse_auth, metavar="USERNAME:PASSWORD",
        help="Credentials for URL destinations (required when any --dest is a URL)",
    )
    parser.add_argument(
        "--install-zip", metavar="PATH",
        help="App/plugin build ZIP to install on each URL destination before writing the datastore",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="For URL destinations, report what would be written without touching them",
    )
    return parser.parse_args()


def is_url(value):
    return value.startswith(("http://", "https://"))


# --- HTTP -------------------------------------------------------------------

def auth_header(auth):
    username, password = auth
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Basic {token}"


def build_request(url, auth, method, data=None):
    headers = {
        "Authorization": auth_header(auth),
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
    }
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    return urllib.request.Request(url, data=body, headers=headers, method=method)


def multipart_file_body(field_name, filename, content, content_type="application/octet-stream"):
    """Encode a single-file multipart/form-data body. Returns (content_type_header, body)."""
    boundary = "----migrate-datastores-" + uuid.uuid4().hex
    body = b"".join([
        f"--{boundary}\r\n".encode(),
        f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'.encode(),
        f"Content-Type: {content_type}\r\n\r\n".encode(),
        content,
        f"\r\n--{boundary}--\r\n".encode(),
    ])
    return f"multipart/form-data; boundary={boundary}", body


def send(request):
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, decode_body(response.read())
    except urllib.error.HTTPError as error:
        return error.code, decode_body(error.read())
    except urllib.error.URLError as error:
        return 0, f"could not reach {request.full_url}: {error.reason}"


def decode_body(raw):
    text = raw.decode(errors="replace")
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return text


def datastore_url(base_url, namespace, key):
    return f"{base_url.rstrip('/')}/api/dataStore/{namespace}/{key}"


# --- reading --------------------------------------------------------------

def read_source(source, auth):
    """Read the managed entries from an instance URL or a JSON file.

    Returns (entries, exit_code) where entries maps "namespace/key" to its
    value."""
    if is_url(source):
        return read_from_instance(source, auth)
    return read_from_file(source), 0


def read_from_instance(base_url, auth):
    entries = {}
    exit_code = 0
    for namespace, key in DATASTORE_ENTRIES:
        label = f"{namespace}/{key}"
        status, payload = send(build_request(datastore_url(base_url, namespace, key), auth, "GET"))
        if status == 200:
            entries[label] = payload
            print(f"[OK]    {label}: read from {base_url}")
        elif status == 404:
            print(f"[SKIP]  {label}: not found on source")
        else:
            print(f"[ERROR] {label}: failed to read (HTTP {status}): {payload}", file=sys.stderr)
            exit_code = 1
    return entries, exit_code


def read_from_file(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise RuntimeError(f"{path}: expected a JSON object keyed by 'namespace/key'")
    entries = {}
    for label, value in data.items():
        if label in MANAGED_LABELS:
            entries[label] = value
        else:
            print(f"[SKIP]  {label}: not a managed datastore entry")
    return entries


# --- writing -------------------------------------------------------------

def resolve_destinations(dests, dest_file):
    """Return the list of destinations from --dest (repeated) or --dest-file."""
    if dest_file:
        with open(dest_file, encoding="utf-8") as handle:
            lines = (line.strip() for line in handle)
            destinations = [line for line in lines if line and not line.startswith("#")]
    else:
        destinations = list(dests or [])
    if not destinations:
        raise RuntimeError(f"no destinations found in {dest_file or 'the given --dest option(s)'}")
    return destinations


def apply_to_destinations(destinations, auth, entries, dry_run, install_zip=None):
    exit_code = 0
    for index, dest in enumerate(destinations):
        if len(destinations) > 1:
            if index:
                print()
            print(f"=== destination: {dest} ===")
        # Each destination gets its own copy: the plugin "source" rewrite mutates
        # the entry values in place and the host differs per destination.
        try:
            exit_code |= write_dest(dest, auth, copy.deepcopy(entries), dry_run, install_zip)
        except (OSError, RuntimeError) as error:
            print(f"[ERROR] {error}", file=sys.stderr)
            exit_code = 1
    return exit_code


def write_dest(dest, auth, entries, dry_run, install_zip=None):
    if not is_url(dest):
        if install_zip:
            print(f"[SKIP]  {os.path.basename(install_zip)}: cannot install an app to a file destination")
        if dry_run:
            print(f"[DRY]   would write {len(entries)} entries to {dest}")
            return 0
        with open(dest, "w", encoding="utf-8") as handle:
            json.dump(entries, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        print(f"[OK]    wrote {len(entries)} entries to {dest}")
        return 0

    exit_code = 0
    if install_zip:
        exit_code |= install_app(dest, auth, install_zip, dry_run)

    if any(label.startswith("capture/") for label in entries):
        try:
            ensure_capture_data_entry_forms(dest, auth, dry_run)
        except RuntimeError as error:
            print(f"[ERROR] {error}", file=sys.stderr)
            exit_code = 1

    for label, value in entries.items():
        namespace, key = label.split("/", 1)
        rewritten = rewrite_plugin_sources(value, dest)
        if rewritten:
            host = urllib.parse.urlsplit(dest)
            print(f"[INFO]  {label}: pointed {rewritten} plugin source URL(s) at "
                  f"{host.scheme}://{host.netloc}")
        if dry_run:
            print(f"[DRY]   {label}: would be written to {dest}")
            continue
        try:
            action = write_entry(dest, auth, namespace, key, value)
            print(f"[OK]    {label}: {action} on {dest}")
        except RuntimeError as error:
            print(f"[ERROR] {label}: {error}", file=sys.stderr)
            exit_code = 1
    return exit_code


def ensure_capture_data_entry_forms(base_url, auth, dry_run):
    """Replicate the Tracker Plugin Configurator start-up call that creates the
    "capture/dataEntryForms" key, but only when it is missing. The plugin does
    not use this key, but the Configurator app expects it to exist."""
    namespace, key = CAPTURE_DATA_ENTRY_FORMS_KEY
    label = f"{namespace}/{key}"

    if dry_run:
        print(f"[DRY]   {label}: would be created if missing (PUT empty object)")
        return

    status, payload = send(build_request(datastore_url(base_url, namespace, key), auth, "GET"))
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


def install_app(base_url, auth, zip_path, dry_run):
    """Upload an app/plugin build ZIP to a DHIS2 instance (POST /api/apps)."""
    name = os.path.basename(zip_path)
    if dry_run:
        print(f"[DRY]   {name}: would be installed on {base_url}")
        return 0

    with open(zip_path, "rb") as handle:
        content = handle.read()
    content_type, body = multipart_file_body("file", name, content, "application/zip")
    request = urllib.request.Request(
        f"{base_url.rstrip('/')}/api/apps",
        data=body,
        headers={
            "Authorization": auth_header(auth),
            "Accept": "application/json",
            "Content-Type": content_type,
        },
        method="POST",
    )
    status, payload = send(request)
    if status in (200, 201, 204):
        print(f"[OK]    {name}: installed on {base_url}")
        return 0
    print(f"[ERROR] {name}: install failed (HTTP {status}): {payload}", file=sys.stderr)
    return 1


def rewrite_plugin_sources(value, base_url):
    """Point every plugin "source" URL at base_url's host.

    The capture layout entries reference the plugin as, e.g.:

        {"type": "plugin",
         "source": "http://origin-host/api/apps/OCBA-.../plugin.html"}

    The host in that URL is the instance the config was created on, so it has to
    be swapped for the destination host on every write to an instance.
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


def main():
    args = parse_args()

    try:
        destinations = resolve_destinations(args.dests, args.dest_file)
    except (OSError, RuntimeError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1

    if is_url(args.source) and args.source_auth is None:
        print("[ERROR] --source-auth is required when --source is a URL", file=sys.stderr)
        return 1
    if any(is_url(dest) for dest in destinations) and args.dest_auth is None:
        print("[ERROR] --dest-auth is required when a destination is a URL", file=sys.stderr)
        return 1
    if args.install_zip and not os.path.isfile(args.install_zip):
        print(f"[ERROR] --install-zip: file not found: {args.install_zip}", file=sys.stderr)
        return 1

    try:
        entries, exit_code = read_source(args.source, args.source_auth)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1
    if not entries and not args.install_zip:
        print("[ERROR] no managed datastore entries found in the source", file=sys.stderr)
        return 1

    exit_code |= apply_to_destinations(
        destinations, args.dest_auth, entries, args.dry_run, args.install_zip
    )
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
