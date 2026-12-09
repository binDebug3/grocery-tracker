#!/usr/bin/env bash
# Deploy origin/main to the live Grocery Tracker on VM 101.
set -euo pipefail

ssh -o BatchMode=yes -o ConnectTimeout=10 dallin@100.90.171.15 'bash -se' <<'REMOTE'
set -euo pipefail

cd /home/dallin/repos/grocery-tracker
if [[ $(git branch --show-current) != main || -n $(git status --porcelain) ]]; then
    echo "The live checkout must be on main with a clean working tree." >&2
    exit 1
fi

git fetch origin main
revision=$(git rev-parse FETCH_HEAD)
if ! git merge-base --is-ancestor HEAD "$revision"; then
    echo "The live checkout cannot fast-forward to origin/main." >&2
    exit 1
fi
git merge --ff-only "$revision"

compose=(sudo -n docker compose -f compose.yml -f compose.auth.yml -f compose.ai.yml)
"${compose[@]}" config -q
"${compose[@]}" up -d --build --wait --wait-timeout 180
"${compose[@]}" ps
printf 'Live Grocery revision %s\n' "$(git rev-parse --short HEAD)"
REMOTE
