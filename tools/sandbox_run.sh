#!/bin/sh
# Run a practice problem's public tests inside WSL, isolated from everything that matters:
#   - a throwaway copy of the problem folder in /tmp (hidden tests are not copied)
#   - no network (own network namespace with only a downed loopback)
#   - /mnt (all Windows drives) and /home hidden behind empty tmpfs mounts
#   - time, memory, file-size and process limits
# usage: sandbox_run.sh <problem dir as /mnt/c/...> <pylib dir as /mnt/c/...> <test command> [hidden]
#   pass "hidden" to keep the .tests/ folder (marking only)
set -eu
SRC="$1"; PYLIB="$2"; CMD="$3"
WORK=$(mktemp -d /tmp/sbx.XXXXXX)
trap 'rm -rf "$WORK"' EXIT
cp -r "$SRC"/. "$WORK"/
[ "${4:-}" = hidden ] || rm -rf "$WORK/.tests"
rm -rf "$WORK/.pytest_cache" "$WORK/__pycache__" "$WORK/.runs.log"
cp -r "$PYLIB" "$WORK/.pylib"
export WORK CMD
unshare -rnm sh -c '
  mount -t tmpfs -o size=1m none /mnt
  mount -t tmpfs -o size=1m none /home 2>/dev/null || true
  cd "$WORK"
  PYTHONPATH="$WORK/.pylib" PYTHONDONTWRITEBYTECODE=1 HOME="$WORK" \
    timeout -k 2 30 prlimit --as=2000000000 --fsize=50000000 --nproc=256 --cpu=25 sh -c "$CMD"
'
