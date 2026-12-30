; JTAG: reset the TAP, enter Shift-DR and read the data register (IDCODE after reset)
; TCK = output 1, TMS = output 2, TDI = output 3 (stays high), TDO = input 3
; Core 0. Pulse input 2 to start. Load jtag_uart.asm on core 1: it sends each byte,
; lowest first, over UART on output 0, so the JTAG pins are never disturbed.
; output 4 = byte ready (to core 1), output 5 = byte sent (from core 1)
        set 1 0
        set 4 0
        wait 2 1
        wait 2 0
        set 2 1         ; TMS high for 5 clocks: Test-Logic-Reset
        count 5
reset:
        set 1 1
        delay 10
        set 1 0
        loop reset
        set 2 0         ; Run-Test/Idle
        set 1 1
        delay 10
        set 1 0
        set 2 1         ; Select-DR
        set 1 1
        delay 10
        set 1 0
        set 2 0         ; Capture-DR, then Shift-DR
        set 1 1
        delay 10
        set 1 0
        set 1 1
        delay 10
        set 1 0
byte:
        count 8
bit:
        delay 10
        set 1 1
        in 3            ; TDO as it was before the rising edge
        delay 10
        set 1 0
        loop bit
        set 4 1
        waitout 5 1
        set 4 0
        waitout 5 0
        jmp byte
