#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")"
build="$(realpath ../../simulation/third_party/ns-3.48/build)"
mkdir -p build
out="$(mktemp build/network.XXXXXX)"
trap 'rm -f "$out"' EXIT
g++ -std=c++23 -O2 network.cc -I"$build/include" -L"$build/lib" -Wl,-rpath,"$build/lib" \
  -lns3.48-nix-vector-routing-optimized -lns3.48-internet-optimized \
  -lns3.48-point-to-point-optimized -lns3.48-traffic-control-optimized \
  -lns3.48-network-optimized -lns3.48-core-optimized -o "$out"
chmod +x "$out"
mv "$out" build/network
