; Bridge, core 0: every byte that core 1 receives goes out again over SPI.
; Load uart_rx.asm into core 1. No host is needed once both are running.
; SCK = output 1, MOSI = output 2, CS = output 3
        set 3 1
        set 1 0
idle:
        waitout 4 0     ; core 1 started receiving
        waitout 4 1     ; core 1 has the whole byte
        pull other
        count 8
        set 3 0
bit:
        out 2 msb
        delay 23
        set 1 1
        delay 23
        set 1 0
        loop bit
        set 3 1
        jmp idle
