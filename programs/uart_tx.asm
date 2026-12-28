; UART transmit, 115200 baud at 50 MHz (434 cycles per bit)
; TX = output 0, send = input 2
        set 0 1         ; line rests high
idle:
        wait 2 0
        wait 2 1
        pull            ; take the byte from ui_in
        count 8
        set 0 0         ; start bit
        delay 433
bit:
        out 0
        delay 432
        loop bit
        set 0 1         ; stop bit
        delay 433
        jmp idle
