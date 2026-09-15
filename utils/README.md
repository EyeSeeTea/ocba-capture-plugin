# Migrate plugin configuration to a new instance

To assist deploying a plugin (and/or its datastore configuration) to multiple instances without repeating the install steps manually use the `migrate-datastores.py` script.

## Plugin config (`config.json`)

What to copy is described per plugin in `config.json`, next to the script by default (`--config PATH` to use another file). It can store multiple configuration blocks. The block can be selected with `--plugin ID` (optional while the file defines only one). Each plugin block has:

- `name` (required): shown in the script's output.
- `entries` (optional): the `namespace/key` datastore paths the plugin owns and other datastore entries it needs to function. For example, for a capture-app plugin these would be the plugin settings keys and the shared `capture/*` layout keys it's configured on. These are read from the `--source`.
- `bootstrapKeys` (optional): keys set up on the destination before `entries` are written, created with the given value if missing or kept as is if they exist in the destination. For example the Tracker Plugin Configurator needs `capture/dataEntryForms` (among others) to exist but the plugin has no configuration on it.

A plugin block must define at least one of `entries` or `bootstrapKeys` — the script rejects a block with neither (there'd be nothing to migrate). For a plugin with no datastore configuration at all, skip `--source`/`--config`/`--plugin` and run the script with just `--install-plugin` (see below).

The script always repoints any absolute plugin URL reference inside `entries` (`{"type": "plugin", "source": "http://origin-host/api/apps/..."}`) at each destination's host. The Tracker Plugin Configurator stores that reference as an absolute URL instead of a relative one, so left as-is the destination would try loading the plugin from the origin instance.

## Usage

`--source` is a DHIS2 base URL (+ `--source-auth`) or a path to a previously created JSON with `--export-file`. The data is read using the `--config`/`--plugin` block.

Where to write is two independent, combinable options:

- `--dest-urls FILE`: destination instance(s) to write to directly. `FILE` has one DHIS2 base URL per line (`#` comments and blank lines allowed). Requires `--dest-auth`.
- `--export-file FILE`: write `--source`'s datastore entries to this local JSON file instead of (or alongside) `--dest-urls`. Requires `--source`. Use examples include: keeping a backup of the plugin related datastore config, using the export as the deploy template to avoid inconsistencies due to unintended datastore updates, or cases where the source and destination instances can't be reached at the same time (VPNs, etc).

At least one of `--source` / `--install-plugin` is required, and at least one of `--dest-urls` / `--export-file` is required; giving both `--dest-urls` and `--export-file` migrates to the instances *and* keeps a local copy in one run.

For an `--install-plugin` only run omit `--source`/`--config`/`--plugin` options.

Please note that:

- The plugin is not installed by default; use `--install-plugin` (see below) if it needs installing on the destination(s).
- The Tracker Plugin Configurator app is not installed by the script, if its needed in the destination(s) this needs to be done by hand. Its possible to migrate this app datastore data as described in the config section.
- The script does not update the namespace sharing settings.
- `--dry-run` reports what would be written/installed, touching neither the destination instances nor `--export-file`.
- Any `entries` listed in the plugin's `config.json` block are overwritten on the destination(s) without confirmation, use `--dry-run` to confirm that the changes are correct before committing to a real run.
- `--install-plugin PATH` uploads a plugin build ZIP to each `--dest-urls` instance (`POST /api/apps`) before writing the datastore, so the plugin app is in place before the config that references it. Requires `--dest-urls` (nothing to install it on otherwise) and the destination credentials need the authority to manage apps.
- The script has a `--help` option explaining the options: `python3 migrate-datastores.py --help`.

## Examples

```sh
# Migrate: instance -> instance(s)
echo https://dest.instance.org > destinations.txt
python3 migrate-datastores.py \
    --source https://source.instance.org --source-auth admin:district \
    --dest-urls destinations.txt --dest-auth admin:district
```

```sh
# Export: instance -> file
python3 migrate-datastores.py \
    --source https://source.instance.org --source-auth admin:district \
    --export-file datastore-export.json

# Import: file -> instance(s)
python3 migrate-datastores.py \
    --source datastore-export.json \
    --dest-urls destinations.txt --dest-auth admin:district
```

```sh
# Migrate and also install the plugin build on the destination(s)
python3 migrate-datastores.py \
    --source https://source.instance.org --source-auth admin:district \
    --dest-urls destinations.txt --dest-auth admin:district \
    --install-plugin "build/bundle/plugin-build.zip"
```

```sh
# Install the plugin build only, no datastore migration (no --source, no config.json needed)
python3 migrate-datastores.py \
    --dest-urls destinations.txt --dest-auth admin:district \
    --install-plugin "build/bundle/plugin-build.zip"
```
