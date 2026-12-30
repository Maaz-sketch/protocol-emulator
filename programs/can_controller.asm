; CAN 2.0A/B node at 500 kbit/s using the CAN block. Load into core 1.
; TXD = output 0, RXD = input 3. See docs/info.md for the 13-byte frame record.
; For other rates change the number: clock cycles per bit (50 = 1 Mbit/s).
        split
        can 100
        stop
