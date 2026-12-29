; UART receive, 115200 baud at 50 MHz (434 cycles per bit)
; RX = input 3, byte ready = output 4
idle:
        wait 3 1        ; line is resting
        wait 3 0        ; start bit begins
        set 4 0         ; no new byte yet
        count 8
        delay 648       ; move to the middle of the first data bit
bit:
        in 3
        delay 432
        loop bit
        set 4 1         ; byte is ready
        jmp idle
