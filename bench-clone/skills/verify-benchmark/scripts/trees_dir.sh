# Sourced by verify_sharded.sh and release_chain.sh. trees_dir PROJ prints the private directory for PROJ's
# git-archive trees (they hold a copy of the personal-data file), or an error and returns 2. Base: $BENCH_CLONE_TREES,
# else $TMPDIR/bench-clone-trees, else ${XDG_CACHE_HOME:-$HOME/.cache}/bench-clone-trees (never a shared /tmp path).
# Both levels are mode 700 and refused when a symlink or not owned by the current user; never inside the project.
trees_dir() {
  local proj=$1 base d x
  if [ -n "${BENCH_CLONE_TREES:-}" ]; then base=$BENCH_CLONE_TREES
  elif [ -n "${TMPDIR:-}" ]; then base=${TMPDIR%/}/bench-clone-trees
  else base=${XDG_CACHE_HOME:-$HOME/.cache}/bench-clone-trees; fi
  d=$base/$(basename "$proj")-$(printf %s "$proj" | cksum | cut -d' ' -f 1)
  case "$d/" in "$proj"/*) echo "tree dir $d is inside the project: put BENCH_CLONE_TREES outside it"; return 2;; esac
  for pass in 1 2; do
    for x in "$base" "$d"; do
      if [ -L "$x" ] || { [ -e "$x" ] && [ ! -O "$x" ]; }; then
        echo "tree dir $x is a symlink or not owned by $(id -un): refusing (it would hold personal data)"; return 2
      fi
    done
    [ $pass = 1 ] && { (umask 077; mkdir -p "$d") && chmod 700 "$base" "$d" || { echo "cannot create $d"; return 2; }; }
  done
  d=$(cd "$d" && pwd)
  case "$d/" in "$proj"/*) echo "tree dir $d is inside the project: put BENCH_CLONE_TREES outside it"; return 2;; esac
  echo "$d"
}
