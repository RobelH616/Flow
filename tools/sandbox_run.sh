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
SBX_TIME="${SBX_TIME:-30}"; SBX_MEM="${SBX_MEM:-2000000000}"; SBX_CPU="${SBX_CPU:-25}"
WORK=$(mktemp -d /tmp/sbx.XXXXXX)
trap 'rm -rf "$WORK"' EXIT
cp -r "$SRC"/. "$WORK"/
[ "${4:-}" = hidden ] || rm -rf "$WORK/.tests"
rm -rf "$WORK/.pytest_cache" "$WORK/__pycache__" "$WORK/.runs.log" "$WORK/.git"
# Python libraries: copied once into WSL's own disk (re-copied only when the folder changes), then mounted
# read-only inside the sandbox. Copying 140 MB of NumPy/Matplotlib into every run took ~45 s.
LIB="/var/tmp/sbx-libs/$(basename "$PYLIB")"
STAMP=$(ls -la --time-style=+%s "$PYLIB" | md5sum | cut -c1-12)
if [ ! -f "$LIB/.stamp-$STAMP" ]; then
  rm -rf "$LIB"; mkdir -p "$LIB"; cp -r "$PYLIB"/. "$LIB"/; touch "$LIB/.stamp-$STAMP"
fi
export WORK CMD LIB SBX_TIME SBX_MEM SBX_CPU   # limits: practice defaults; projects pass longer ones
unshare -rnm sh -c '
  mount -t tmpfs -o size=1m none /mnt
  mount -t tmpfs -o size=1m none /home 2>/dev/null || true
  mount --bind "$LIB" "$LIB" && mount -o remount,bind,ro "$LIB"
  cd "$WORK"
  PYTHONPATH="$LIB" PYTHONDONTWRITEBYTECODE=1 HOME="$WORK" MPLBACKEND=Agg \
    timeout -k 2 "${SBX_TIME:-30}" prlimit --as="${SBX_MEM:-2000000000}" --fsize=50000000 --nproc=256 --cpu="${SBX_CPU:-25}" sh -c "$CMD"
' && RC=0 || RC=$?
# projects: copy what the run wrote to outputs/ (plots, results) back into the project, at most 50 MB
if [ -n "${SBX_KEEP:-}" ] && [ -d "$WORK/$SBX_KEEP" ] && [ "$(du -sm "$WORK/$SBX_KEEP" | cut -f1)" -le 50 ]; then
  rm -rf "$SRC/$SBX_KEEP"; cp -r "$WORK/$SBX_KEEP" "$SRC/$SBX_KEEP"
fi
exit $RC
