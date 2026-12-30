; Core 1, used with jtag_idcode.asm on core 0: send each byte over UART, 115200 baud
; TX = output 0, byte ready = output 4 (from core 0), byte sent = output 5
        set 5 0
idle:
        waitout 4 1
        pull other
        count 8
        set 0 0         ; start bit
        delay 433
bit:
        out 0
        delay 432
        loop bit
        set 0 1         ; stop bit
        delay 433
        set 5 1
        waitout 4 0
        set 5 0
        jmp idle
