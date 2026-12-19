#!/usr/bin/env bash
# Tries Flipline as a new user would: fresh clone, fresh environment, every test,
# then one real run of each command. Stops at the first failure with exit code 1.
#
# Usage: bash scripts/acceptance.sh [REPOSITORY]
# REPOSITORY is what to clone, a folder or a URL; by default the one with this script.
# It tests what is committed there, not files that have only been edited.
# Set PYTHON to choose the interpreter, for example PYTHON=python3.14. Otherwise it
# is `python3` if that runs Python, else `python`.
set -euo pipefail

source=${1:-$(cd "$(dirname "$0")/.." && pwd)}
if [ -n "${PYTHON:-}" ]; then
    python=$PYTHON
# On Windows `python3` can be a Store stub that starts nothing, so it must print.
elif [ "$(python3 -c 'print("ok")' 2>/dev/null | tr -d '\r')" = ok ]; then
    python=python3
else
    python=python
fi
echo "== using $python"
started=$SECONDS
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

fail() {
    echo "ACCEPTANCE FAILED: $1" >&2
    exit 1
}

# Runs `flipline` with the arguments after the first two. The exit code must be the
# first, and the output must contain the lines of the second.
expect() {
    local code=$1 wanted=$2 found=0 printed
    shift 2
    echo "$ flipline $*"
    printed=$(flipline "$@") || found=$?
    printed=$'\n'${printed//$'\r'/}$'\n'
    if [ "$found" != "$code" ] || [[ "$printed" != *$'\n'"$wanted"$'\n'* ]]; then
        echo "$printed"
        fail "exit code $found, expected $code and these lines:"$'\n'"$wanted"
    fi
    echo "$wanted"
}

echo "== fresh clone and environment"
git clone --quiet "$source" "$work/flipline" || fail "git clone"
cd "$work/flipline"
"$python" -m venv "$work/venv" || fail "python -m venv"
if [ -d "$work/venv/Scripts" ]; then
    export PATH="$work/venv/Scripts:$PATH"
else
    export PATH="$work/venv/bin:$PATH"
fi
python -m pip install --quiet --disable-pip-version-check -e ".[dev]" ||
    fail "pip install"

echo "== tests"
python -m pytest -q || fail "tests"

echo "== check"
expect 1 "DIFFERENT (boundary)
  age=18, banned=False
  old: True
  new: False" \
    check "not (age < 18 or banned)" "age > 18 and not banned"

echo "== diff and blame on the real Celery history"
python scripts/celery_history.py "$work/celery" || fail "Celery history"
file=celery/app/amqp.py
expect 1 "$file:524  AMQP._create_task_sender.send_task_message
  old: not exchange or (not routing_key and exchange_type == 'direct')
  new: (not exchange or not routing_key) and exchange_type == 'direct'
  DIFFERENT (boundary)
    exchange=False, routing_key=False, exchange_type=False
    old: True
    new: False" \
    diff HEAD --repo "$work/celery"

names=$(git -C "$work/celery" log --format=%h --abbrev=9)
read -r fourth third second first <<< "${names//$'\n'/ }"
before=$(python -c 'import time; print(time.time())')
expect 1 "2017-07-18  $fourth  False   <- answer flipped
2016-09-07  $third  True    <- answer flipped
2015-12-14  $second  False
2015-11-27  $first  False   introduced" \
    blame "$file:524" --repo "$work/celery" \
    --case 'exchange="", routing_key="xyz", exchange_type="fanout"'
python -c "import time; print(f'blame took {time.time() - $before:.1f} s')"

echo "ACCEPTANCE PASSED in $((SECONDS - started)) s"
