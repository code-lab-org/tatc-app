#!/bin/sh
set -eu

# Invoked on the EC2 instance via a forced SSH command (see README) so the
# deploy key can only ever run this script. Assumes it lives at
# <repo>/config/deploy/deploy.sh in a checkout that already has a working
# `.env` in place.
cd "$(dirname "$0")/../.."

# check out the latest release (the highest vX.Y.Z tag, skipping pre-releases
# such as vX.Y.Z-rc1), whose images are tagged `latest`
git fetch --tags origin
tag=$(git tag --list 'v*' --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1)
if [ -z "$tag" ]; then
    echo "no release tag (vX.Y.Z) to deploy" >&2
    exit 1
fi
git -c advice.detachedHead=false checkout --detach "$tag"

docker compose -f compose.server.yml pull
docker compose -f compose.server.yml up -d
docker image prune -f
