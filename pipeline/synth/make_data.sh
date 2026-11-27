#!/usr/bin/env bash
# Generates every synthetic scan with its ground truth into pipeline/data/.
# Needs Node with Playwright (headless Chromium) and three.js. If three.js is
# not on Node's search path, point THREE_NODE_MODULES at a node_modules
# folder that has it (the mobile app's will do).
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
extra="${THREE_NODE_MODULES:-$here/../../mobile/node_modules}"
export NODE_PATH="${extra}${NODE_PATH:+:$NODE_PATH}"
exec node "$here/generate.cjs" "$@"
