# ocba-capture-plugin

## Prerequisites

- Node.js >= v24
- Yarn 4

## Setup

### Build the ZIP

```sh
nvm use
yarn install
yarn build
```

## Development

Use: `D2_PASSWORD={password} yarn deploy {instance_url} -u {user}` to build and deploy the plugin to the test DHIS2 instance.
