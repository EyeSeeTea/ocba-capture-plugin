#!/usr/bin/env python3
"""Copy a DHIS2 plugin's datastore configuration and/or app build between instances/files.

--source is a DHIS2 instance URL (+ --source-auth) or a previously exported JSON
file; it is read using the plugin block --plugin selects from --config (config.json
next to this script by default, or --config PATH; --plugin is optional when the
file defines only one block). --source (and therefore --config/--plugin) is only
needed to migrate datastore entries and/or apply bootstrapKeys — omit all three for
an --install-plugin-only run.

--dest-urls is a file listing destination instance URLs, one per line ('#'
comments allowed) (+ --dest-auth). --export-file writes --source's entries to a
local JSON file instead of (or alongside) --dest-urls. --install-plugin uploads an
app/plugin build ZIP to each --dest-urls instance before writing the datastore.

At least one of --source / --install-plugin is required, and at least one of
--dest-urls / --export-file is required.

See README.md in this folder for the config.json format and usage examples.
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

DEFAULT_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "config.json"
)

REQUEST_TIMEOUT_SECONDS = 30


def is_url(value):
    return value.startswith(("http://", "https://"))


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
        "--config", default=DEFAULT_CONFIG_PATH, metavar="PATH",
        help="Plugin datastore config file, only read when --source is given "
             "(default: ./config.json)",
    )
    parser.add_argument(
        "--plugin", metavar="ID",
        help="Which plugin block from --config to use (optional if it defines only one; "
             "requires --source)",
    )
    parser.add_argument(
        "--source", metavar="URL_OR_FILE",
        help="DHIS2 base URL or JSON file to read the datastore entries from "
             "(required unless --install-plugin is used)",
    )
    parser.add_argument(
        "--source-auth", type=parse_auth, metavar="USERNAME:PASSWORD",
        help="Credentials for --source (required when it is a URL)",
    )
    parser.add_argument(
        "--dest-urls", metavar="FILE",
        help="File with destination DHIS2 base URLs, one per line ('#' comments allowed)",
    )
    parser.add_argument(
        "--dest-auth", type=parse_auth, metavar="USERNAME:PASSWORD",
        help="Credentials for the --dest-urls instances (required when --dest-urls is given)",
    )
    parser.add_argument(
        "--export-file", metavar="FILE",
        help="Write --source's entries to this local JSON file (usable with or without --dest-urls)",
    )
    parser.add_argument(
        "--install-plugin", dest="install_zip", metavar="PATH",
        help="App/plugin build ZIP to install on each --dest-urls instance before writing the datastore",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Report what would be written/installed without touching any destination or file",
    )
    args = parser.parse_args()

    if args.install_zip and not args.dest_urls:
        parser.error("--install-plugin requires --dest-urls")
    if args.export_file and not args.source:
        parser.error("--export-file requires --source")
    if args.dest_urls and args.dest_auth is None:
        parser.error("--dest-urls requires --dest-auth")
    if args.dest_auth is not None and not args.dest_urls:
        parser.error("--dest-auth requires --dest-urls")
    if args.plugin and not args.source:
        parser.error("--plugin requires --source")
    if not args.source and not args.install_zip:
        parser.error("at least one of --source or --install-plugin is required")
    if not args.dest_urls and not args.export_file:
        parser.error("at least one of --dest-urls or --export-file is required")
    if args.install_zip and not os.path.isfile(args.install_zip):
        parser.error(f"--install-plugin: file not found: {args.install_zip}")
    if args.source:
        if is_url(args.source) and args.source_auth is None:
            parser.error("--source-auth is required when --source is a URL")
        if args.source_auth is not None and not is_url(args.source):
            parser.error(
                "--source-auth used but --source is not a URL "
                f"('{args.source}') — (Hint: is 'http(s)://' missing?)"
            )
    elif args.source_auth is not None:
        parser.error("--source-auth was given but --source was not")

    return args


def split_label(label):
    namespace, _, key = label.partition("/")
    return namespace, key


# --- plugin config -------------------------------------------------------

def load_plugin(config_path, plugin_name):
    """Load and validate one plugin block from the JSON config file."""
    with open(config_path, encoding="utf-8") as handle:
        config = json.load(handle)

    plugins = config.get("plugins") if isinstance(config, dict) else None
    if not isinstance(plugins, dict) or not plugins:
        raise RuntimeError(f"{config_path}: no 'plugins' object defined")

    if plugin_name is None:
        if len(plugins) != 1:
            raise RuntimeError(
                f"--plugin is required; {config_path} defines: {', '.join(sorted(plugins))}"
            )
        plugin_name = next(iter(plugins))
    elif plugin_name not in plugins:
        raise RuntimeError(
            f"unknown plugin '{plugin_name}'; {config_path} defines: {', '.join(sorted(plugins))}"
        )

    spec = plugins[plugin_name]
    if not isinstance(spec, dict) or not spec.get("name"):
        raise RuntimeError(f"plugin '{plugin_name}': block must be an object with a 'name'")

    entries = spec.get("entries") or []
    for label in entries:
        if not isinstance(label, str) or "/" not in label:
            raise RuntimeError(f"plugin '{plugin_name}': entry {label!r} must be 'namespace/key'")

    bootstrap_keys = spec.get("bootstrapKeys") or []
    for bootstrap in bootstrap_keys:
        if "/" not in bootstrap.get("key", ""):
            raise RuntimeError(
                f"plugin '{plugin_name}': bootstrapKeys entry {bootstrap!r} needs a 'namespace/key'"
            )

    if not entries and not bootstrap_keys:
        raise RuntimeError(
            f"plugin '{plugin_name}': has no entries or bootstrapKeys to migrate "
            "— if you only need --install-plugin, omit --source"
        )

    return {
        "id": plugin_name,
        "name": spec["name"],
        "entries": list(entries),
        "bootstrapKeys": list(bootstrap_keys),
    }


# --- HTTP ---------------------------------------------------------------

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
    """Encode a single-file multipart/form-data body (the stdlib equivalent of
    `curl -F field=@file`). Returns (content_type_header, body)."""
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
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SECONDS) as response:
            return response.status, decode_body(response.read())
    except urllib.error.HTTPError as error:
        return error.code, decode_body(error.read())
    except (urllib.error.URLError, TimeoutError) as error:
        reason = getattr(error, "reason", error)
        return 0, f"could not reach {request.full_url}: {reason}"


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


# --- reading -----------------------------------------------------------

def read_source(source, auth, plugin):
    """Read the plugin's entries from an instance URL or a JSON file.

    Returns entries mapping "namespace/key" to its value. Raises RuntimeError
    if any required entry could not be read."""
    if is_url(source):
        return read_from_instance(source, auth, plugin)
    return read_from_file(source, plugin)


def read_from_instance(base_url, auth, plugin):
    entries = {}
    failed = []
    for label in plugin["entries"]:
        namespace, key = split_label(label)
        status, payload = send(build_request(datastore_url(base_url, namespace, key), auth, "GET"))
        if status == 200:
            entries[label] = payload
            print(f"[OK]    {label}: read from {base_url}")
        else:
            print(f"[ERROR] {label}: failed to read (HTTP {status}): {payload}", file=sys.stderr)
            failed.append(label)
    if failed:
        raise RuntimeError(f"failed to read required entries: {', '.join(failed)}")
    return entries


def read_from_file(path, plugin):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise RuntimeError(f"{path}: expected a JSON object keyed by 'namespace/key'")
    entries = {}
    for label, value in data.items():
        if label in plugin["entries"]:
            entries[label] = value
        else:
            print(f"[SKIP]  {label}: not an entry of plugin '{plugin['id']}'")

    missing = [label for label in plugin["entries"] if label not in entries]
    if missing:
        raise RuntimeError(f"{path}: missing required entries: {', '.join(missing)}")

    return entries


# --- destinations --------------------------------------------------------

def read_dest_urls(path):
    """Read destination instance URLs from --dest-urls: one per line, '#'
    comments and blank lines skipped. Every remaining line must be a URL."""
    with open(path, encoding="utf-8") as handle:
        lines = (line.strip() for line in handle)
        urls = [line for line in lines if line and not line.startswith("#")]
    if not urls:
        raise RuntimeError(f"no destination URLs found in {path}")
    for url in urls:
        if not is_url(url):
            raise RuntimeError(
                f"{path}: '{url}' is not a URL (must start with 'http://' or 'https://')"
            )
    return urls


def export_entries(path, entries, dry_run):
    if dry_run:
        print(f"[DRY]   would write {len(entries)} entries to {path}")
        return
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(entries, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    print(f"[OK]    wrote {len(entries)} entries to {path}")


def apply_to_destinations(destinations, auth, entries, bootstrap_keys, dry_run, install_zip=None):
    exit_code = 0
    for index, dest in enumerate(destinations):
        if len(destinations) > 1:
            if index:
                print()
            print(f"=== destination: {dest} ===")
        try:
            exit_code |= write_dest(
                dest, auth, copy.deepcopy(entries), bootstrap_keys, dry_run, install_zip
            )
        except (OSError, RuntimeError) as error:
            print(f"[ERROR] {error}", file=sys.stderr)
            exit_code = 1
    return exit_code


def write_dest(dest, auth, entries, bootstrap_keys, dry_run, install_zip=None):
    exit_code = 0
    if install_zip:
        exit_code |= install_app(dest, auth, install_zip, dry_run)

    for bootstrap in bootstrap_keys:
        exit_code |= ensure_key(dest, auth, bootstrap, dry_run)

    for label, value in entries.items():
        namespace, key = split_label(label)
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


def ensure_key(base_url, auth, bootstrap, dry_run):
    """Create a datastore key with a default value if it is missing, leaving it
    untouched otherwise."""
    namespace, key = split_label(bootstrap["key"])
    label = f"{namespace}/{key}"
    value = bootstrap.get("value", {})

    if dry_run:
        print(f"[DRY]   {label}: would be created if missing")
        return 0

    url = datastore_url(base_url, namespace, key)
    status, payload = send(build_request(url, auth, "GET"))
    if status == 200:
        print(f"[OK]    {label}: already present on destination")
        return 0
    if status != 404:
        print(f"[ERROR] {label}: check failed (HTTP {status}): {payload}", file=sys.stderr)
        return 1

    status, payload = send(build_request(url, auth, "PUT", value))
    if status in (200, 201):
        print(f"[OK]    {label}: created on destination")
        return 0
    print(f"[ERROR] {label}: create failed (HTTP {status}): {payload}", file=sys.stderr)
    return 1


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
    """Repoint every plugin reference at base_url's host.

    The Tracker Plugin Configurator stores the plugin it embeds by absolute URL, e.g.:

        {"type": "plugin",
         "source": "http://origin-host/api/apps/My-Plugin/plugin.html"}

    That is a limitation of the Tracker Plugin Configurator.
    Returns the number of URLs rewritten."""
    target = urllib.parse.urlsplit(base_url)
    count = 0

    def walk(node):
        nonlocal count
        if isinstance(node, dict):
            source = node.get("source")
            if node.get("type") == "plugin" and isinstance(source, str) and "://" in source:
                parts = urllib.parse.urlsplit(source)
                rewritten = urllib.parse.urlunsplit(
                    (target.scheme, target.netloc, parts.path, parts.query, parts.fragment)
                )
                if rewritten != source:
                    node["source"] = rewritten
                    count += 1
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(value)
    return count


def main():
    args = parse_args()

    try:
        destinations = read_dest_urls(args.dest_urls) if args.dest_urls else []
    except (OSError, ValueError, RuntimeError) as error:
        print(f"[ERROR] {error}", file=sys.stderr)
        return 1

    entries = {}
    bootstrap_keys = []
    exit_code = 0

    if args.source:
        try:
            plugin = load_plugin(args.config, args.plugin)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"[ERROR] {error}", file=sys.stderr)
            return 1

        print(f"[INFO]  plugin: {plugin['name']} ({plugin['id']})")
        bootstrap_keys = plugin["bootstrapKeys"]

        try:
            entries = read_source(args.source, args.source_auth, plugin)
        except (OSError, ValueError, RuntimeError) as error:
            print(f"[ERROR] {error}", file=sys.stderr)
            return 1

        if args.export_file:
            try:
                export_entries(args.export_file, entries, args.dry_run)
            except OSError as error:
                print(f"[ERROR] {error}", file=sys.stderr)
                return 1

    if destinations:
        exit_code |= apply_to_destinations(
            destinations, args.dest_auth, entries, bootstrap_keys, args.dry_run, args.install_zip
        )
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
