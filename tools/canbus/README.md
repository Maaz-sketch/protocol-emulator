# Bus tests for the CAN block

    tools/canbus/run.sh stress [seed]     # Verilator
    tools/canbus/run.sh interop [seed]    # Icarus and git

`stress` puts three controllers on one bus and checks that no frame is corrupted
or silently lost. `interop` exchanges frames with the CAN core from
https://github.com/freecores/can, which is downloaded, not included here.
