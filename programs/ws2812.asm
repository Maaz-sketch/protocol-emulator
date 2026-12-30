; WS2812 LED strip (800 kHz) at 50 MHz. The chip was not designed for this.
; DATA = output 0, send = input 2. Send 3 bytes per LED (green, red, blue).
        set 0 0
idle:
        wait 2 0
        wait 2 1
        pull
        count 8
bit:
        set 0 1         ; every bit starts high
        delay 19
        out 0 msb       ; 0 falls here (0.4 us), 1 stays high (0.8 us)
        delay 19
        set 0 0
        delay 20
        loop bit
        jmp idle
