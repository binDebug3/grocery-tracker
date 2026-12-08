#!/bin/sh
# Stage, commit, and push the repository's current branch.
set -eu

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
    printf 'Usage: %s "commit message"\n' "$0" >&2
    exit 2
fi

cd "$(dirname "$0")"
if ! branch=$(git symbolic-ref --quiet --short HEAD); then
    printf 'Check out a branch before running this script.\n' >&2
    exit 1
fi

git add .
git commit -m "$1"
git push origin "$branch"
