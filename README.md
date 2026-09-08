# OCBA Capture Plugins

## OCBA Capture Customize Layout Plugin

This plugin hides the Incomplete and Transfer enrollment actions in DHIS2 Capture for users who are not explicitly allowed to perform them. This allowance is represented as membership to specific user roles and configured in the datastore.

### Prerequisites

- Node.js >= v24
- Yarn 4

### Setup

#### Build the ZIP

```sh
nvm use
yarn install
yarn build
```

#### Install in DHIS2

1. Build the plugin (`yarn build`) and upload `./build/bundle/OCBA Capture Customize Layout Plugin-VERSION.zip` to your DHIS2 instance (App Management -> Manual Install).
2. Open **Tracker Plugin Configurator** (install from the App Hub, if not already installed).
3. Go to **Dashboard -> Enrollment overview plugins**.
4. Click **Add configuration** (repeat for each applicable program):
    - **Program**: select the program
    - Click **Next**

5. Add the plugin for **Overview**, **New event** and **Edit event** (repeat for each view).
    - Select the view to edit on the top center buttons.
    - Click **Start**.
    - In the right hand column click **Add** and select the plugin.
    - Click **Save**.

6. Add Datastore configuration.
    - Identify and get the UID(s) of user roles allowed to:
        - **Incomplete** enrollments.
        - **Transfer** enrollments.
        - Keep in mind that its possible to only set roles for one of the actions and left the other empty if this fits your case.

    - Open **Datastore Management**.
    - Click **New Namespace**, for Namespace use "ocba-capture-customise-layout-plugin" and "settings" as the key.
    - Add a JSON object like this for "settings":
        ```json
        {
            "allowedReopenRoles": ["userRoleId1",...],
            "allowedTransferRoles": ["userRoleId2",...]
        }
        ```
    - Optionally, you can limit the sharing settings of the namespace for "All users" to read only to avoid unintended users changing the allowed roles.


    Note that if the "settings" configuration is left empty, all users will have the **Incomplete** and **Transfer** buttons hidden. 
    The same will happen if the datastore namespace or key is not created.
    Finally, if a user cant read the datastore due to sharing settings restrictions the plugin will also hide the buttons.
    This is done to avoid showing the buttons to potentially restricted users until the configuration is fixed.

7. Add plugin authority.
    - DHIS2 users don't have access to most apps or plugins by default. To allow the plugin to work with all the intended users either:
        - Create a new role and add it to the users
        - Use an existing role for accessing Capture or similar purpose and add it there

        The plugin authority is: "OCBA Capture Customize Layout Plugin app".

#### Migrate Plugin configuration to a new Instance

To assist deploying the plugin to multiple instances without repeating the **Tracker Plugin Configurator** and **Datastore Management** steps manually use the `migrate-datastores.py` script in the utils folder.

`--source` and `--dest` are each either a DHIS2 base URL or a path to a JSON file, so a single command covers every case:
- Migrate (instance -> instance(s)): read from the configured instance and post to the destination instance(s).
- Export (instance -> file) then Import (file -> instance(s)): use this when the source and destination cannot reach each other directly (behind a VPN, not exposed to the internet, ...).

Please note that:
- The user still needs to install the Tracker Plugin Configurator app (the plugin itself can be installed with `--install-zip`, see below).
- The script does not update the namespace sharing settings.
- The destination instance(s) Tracker Plugin Configurator settings will be overwritten.
- `--dry-run` reports what would be written to URL destinations without touching them.
- Multiple destinations can be specified either via repeated `--dest` options or via `--dest-file FILE` where `FILE` contains one URL (or file path) per line and allows skipping lines by adding a `#` at the start.
- `--source-auth` / `--dest-auth` (`username:password`) are only required when the corresponding side is a URL.
- `--install-zip PATH` uploads a plugin build ZIP to each URL destination (`POST /api/apps`) before writing the datastore, so the plugin app is in place before the config that references it. The destination credentials need the authority to manage apps.
- The script has a `--help` option explaining how to use it: `python3 migrate-datastores.py --help`.


```sh
# Migrate: instance -> instance(s)
python3 migrate-datastores.py \
    --source https://source.instance.org --source-auth admin:district \
    --dest https://dest.instance.org --dest-auth admin:district
```

```sh
# Export: instance -> file
python3 migrate-datastores.py \
    --source https://source.instance.org --source-auth admin:district \
    --dest datastore-export.json

# Import: file -> instance(s)
python3 migrate-datastores.py \
    --source datastore-export.json \
    --dest https://dest.instance.org --dest-auth admin:district
```

```sh
# Migrate and also install the plugin build on the destination(s)
python3 migrate-datastores.py \
    --source https://source.instance.org --source-auth admin:district \
    --dest https://dest.instance.org --dest-auth admin:district \
    --install-zip "build/bundle/OCBA Capture Customize Layout Plugin-1.0.0.zip"
```

### Development

Use: `D2_PASSWORD={password} yarn deploy {instance_url} -u {user}` to build and deploy the plugin to the test DHIS2 instance.

There is a issue with using Capture with non localhost http instances (no https causes a WebCrypto API issue). For testing use:`chromium --unsafely-treat-insecure-origin-as-secure=http://....` or setup a local proxy.
