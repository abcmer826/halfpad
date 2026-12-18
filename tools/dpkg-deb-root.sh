#!/usr/bin/env bash
# Set archive ownership explicitly; building the tweak never needs sudo.
set -euo pipefail
exec dpkg-deb --root-owner-group "$@"
