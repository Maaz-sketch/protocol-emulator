; PS/2 keyboard receive. CLOCK = input 3, DATA = input 2, ready = output 4
; The keyboard makes the clock; data is read as the clock falls.
idle:
        wait 3 1
        wait 3 0        ; start bit
        set 4 0
        count 8
bit:
        wait 3 1
        wait 3 0
        in 2
        loop bit
        wait 3 1
        wait 3 0        ; parity bit (not checked)
        wait 3 1
        wait 3 0        ; stop bit
        set 4 1
        jmp idle
