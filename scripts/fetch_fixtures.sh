#!/usr/bin/env bash
# One-time copy of the real Celery and Django files named in SPEC.md section 11.
# Clones both projects from their official repositories into a temporary folder,
# reads the files with `git show` only, and never runs or imports their code.
set -euo pipefail

root=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

clone() {
    git clone --quiet --filter=blob:none --no-checkout "https://github.com/$1.git" "$work/$2"
}

# Writes <short>.py and one line "<short> <full hash> <author date> <committer date>".
copy_version() {
    local project=$1 commit=$2 path=$3 out=$4 short=$5
    local full
    full=$(git -C "$work/$project" rev-parse --verify "$commit^{commit}")
    git -C "$work/$project" show "$full:$path" > "$out/$short.py"
    git -C "$work/$project" log -1 --format="$short %H %aI %cI" "$full" >> "$out/versions.txt"
}

clone celery/celery celery
clone django/django django

celery="$root/tests/fixtures/celery"
django="$root/tests/fixtures/django"
rm -rf "$celery" "$django"
mkdir -p "$celery" "$django"

# Oldest first, the order in which the tests commit them.
for commit in 37afd26c3 6946fb74b 791a39d87 767e6b994; do
    copy_version celery "$commit" celery/app/amqp.py "$celery" "$commit"
done
git -C "$work/celery" show "767e6b994:LICENSE" > "$celery/LICENSE"

copy_version django 4996eaa7b5^ django/db/models/query.py "$django" before
copy_version django 4996eaa7b5 django/db/models/query.py "$django" after
git -C "$work/django" show "4996eaa7b5:LICENSE" > "$django/LICENSE"

echo "fixtures written to $root/tests/fixtures"
