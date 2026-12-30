; CAN 2.0A listen-only receive at 500 kbit/s. RXD = input 3.
; Captures 128 bits from the start of each frame into the receive queue.
; Read 16 bytes in split mode, then decode: tools/can_frame.py --decode <bytes>
; It never drives the bus, so it does not acknowledge.
        split           ; reading must not disturb output 0 (TXD)
start:
        count 11        ; start only from an idle bus
quiet:
        jif 3 0 start
        delay 98
        loop quiet
        count2 16
        wait 3 0        ; start of frame
        delay 68
next:
        count 7
bit:
        in 3 msb
        delay 98
        loop bit
        in 3 msb
        delay 96
        push
        loop2 next
        jmp start
