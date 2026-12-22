#!/bin/sh
set -eu
header=$1
archive=$2
python=$3
dest=$4
mkdir -p "$dest"
python3 -m cython -3 native/adapter/_bof3.pyx -o "$dest/retry.c"
suffix=$("$python" -c 'import sysconfig; print(sysconfig.get_config_var("EXT_SUFFIX"))')
include=$("$python" -c 'import sysconfig; print(sysconfig.get_path("include"))')
cc -O2 -fPIC -shared -fvisibility=hidden -Wl,--exclude-libs,ALL -I"$include" -I"$header" \
    -include tests/adapter_short.h "$dest/retry.c" "$archive" -ldl -lpthread -lm -o "$dest/_bof3$suffix"
