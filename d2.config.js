/** @type {import('@dhis2/cli-app-scripts').D2Config} */
const config = {
    type: "app",
    name: "OCBA Capture Customize Layout Plugin",
    pluginType: "CAPTURE",
    entryPoints: {
        plugin: "./src/Plugin.tsx",
    },
    direction: "auto",
    dataStoreNamespace: process.env.DHIS2_APP_DATASTORE_NAMESPACE,
};

module.exports = config;
