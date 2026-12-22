#!/bin/sh
set -eu
header=${1:?directory containing bof3objects.h}
archive=${2:?path to libbof3objects.a}
python=${3:?matching Python interpreter}
dest=${4:?module output directory}
src=$(dirname "$0")
include=$("$python" -c 'import sysconfig; print(sysconfig.get_path("include"))')
suffix=$("$python" -c 'import sysconfig; print(sysconfig.get_config_var("EXT_SUFFIX"))')
mkdir -p "$dest"
tmp=$(mktemp -d)
trap 'rm -f "$tmp/_bof3.c" "$tmp/extension.so"; rmdir "$tmp"' EXIT
python3 -m cython -3 "$src/_bof3.pyx" -o "$tmp/_bof3.c"
cc -O2 -fPIC -shared -fvisibility=hidden -Wl,--exclude-libs,ALL -I"$include" -I"$header" \
    "$tmp/_bof3.c" "$archive" -ldl -lpthread -lm -o "$tmp/extension.so"
if nm -D --undefined-only "$tmp/extension.so" | grep -q 'bof3objects_'; then
    echo 'Missing BOF3 ABI symbols in the static archive' >&2
    exit 1
fi
mv "$tmp/extension.so" "$dest/_bof3$suffix"
