#!/usr/bin/env bash
set -euo pipefail
cache=$1
root=$HOME/.local/share/cricketarena-mycard
mkdir -p "$root"
cd "$root"
python3 -m venv buildenv
buildenv/bin/pip install --no-index "$cache"/ziglang-0.13.0-*.whl
stage=$(mktemp -d "$root/stage.XXXXXXXX")
for part in core lua script; do
    mkdir "$stage/$part"
    tar xzf "$cache/$part.tar.gz" --strip-components=1 -C "$stage/$part"
done
cp "$cache"/{cards.cdb,lflist.conf} "$stage/"
cd "$stage"
export ZIG_GLOBAL_CACHE_DIR="$root/zig-cache"
shopt -s extglob
sources=(lua/src/!(lua|luac|linit|onelua).c)
taskset -c 0-3 "$root/buildenv/bin/python" -m ziglang c++ -shared -fPIC -O1 -g0 -std=c++14 \
    -DLUA_USE_LINUX -DOCGCORE_EXPORT_FUNCTIONS -Ilua/src core/*.cpp -x c++ "${sources[@]}" -o libocgcore.so
ln -s "$stage" "$stage/active-link"
mv -Tf "$stage/active-link" "$root/current"
