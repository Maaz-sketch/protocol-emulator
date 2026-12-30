#!/bin/sh
# Bus tests for the CAN block, beyond test/test.py. Run from any folder.
#   run.sh stress    three controllers, mixed bit rates and noise (needs Verilator)
#   run.sh interop   against the OpenCores SJA1000-compatible core (needs Icarus, git)
set -e
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
awk '/^module can_unit/{on=1} on{print} on && /^endmodule/{exit}' "$here/../../src/project.v" > "$work/can_unit.v"
case "$1" in
stress)
  verilator --cc --exe --build -O3 --public-flat-rw -Wno-fatal --top-module can_unit \
    --Mdir "$work/obj" -o stress --prefix Vcan_unit "$work/can_unit.v" "$here/stress.cpp" > "$work/build.log" 2>&1 \
    || { cat "$work/build.log"; exit 1; }
  for args in "100 0 5 0" "100 5 5 0" "100 -5 12 0" "50 5 6 0" "20 5 2 0" \
              "400 5 12 0" "100 5 5 1" "40 3 4 1" "100 5 5 2"; do
    "$work/obj/stress" $args 2000 "${2:-1}" | tail -1
  done ;;
interop)
  git clone -q --depth 1 https://github.com/freecores/can.git "$work/ocan"
  cp -r "$work/ocan/rtl/verilog" "$work/ref"
  # that core uses one net before declaring it, which new compilers reject
  awk '{print} /^wire +go_rx_inter;/{print "wire rx_inter;"}' "$work/ref/can_top.v" > "$work/top" && mv "$work/top" "$work/ref/can_top.v"
  iverilog -g2005 -DCAN_WISHBONE_IF -I"$work/ref" -I"$work/ocan/bench/verilog" -o "$work/sim" \
    "$here/interop_tb.v" "$work/can_unit.v" "$work"/ref/*.v
  vvp "$work/sim" +seed="${2:-1}" +frames=30 +half2="${3:-10.05}" ;;
*) echo "usage: run.sh stress [seed] | interop [seed] [half_period_ns]"; exit 2 ;;
esac
rm -rf "$work"
