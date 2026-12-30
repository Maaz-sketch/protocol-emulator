; SWD: switch a target from JTAG to SWD and read its ID register (DPIDR)
; SWCLK = output 0, SWDIO = uio 4 (needs a pull-up), start = input 2
; 1. Queue 16 bytes: FF x7, 9E, E7, FF x6, 0F  (reset, switch code, reset, idle)
; 2. Hold A5 (the read request) on ui_in.  3. Raise input 2.
; Read 6 bytes: acknowledge in bits 7..5 (20 hex = OK), 4 data bytes lowest
; first, then parity in bit 7. Only trust the data if the acknowledge is OK.
        set 0 0
        odset 4 1
        wait 2 1
        count2 16
open:
        pull queue
        count 8
sw:
        odout 4
        set 0 1
        delay 10
        set 0 0
        delay 10
        loop sw
        loop2 open
        pull            ; request byte from ui_in
        count 8
req:
        odout 4
        set 0 1
        delay 10
        set 0 0
        delay 10
        loop req
        odset 4 1       ; turnaround
        set 0 1
        delay 10
        set 0 0
        delay 10
        count 3
ack:
        delay 10
        in 4
        set 0 1
        delay 10
        set 0 0
        loop ack
        push
        count2 4
data:
        count 8
bits:
        delay 10
        in 4
        set 0 1
        delay 10
        set 0 0
        loop bits
        push
        loop2 data
        delay 10
        in 4
        set 0 1
        delay 10
        set 0 0
        push            ; parity
        set 0 1         ; turnaround back
        delay 10
        set 0 0
        delay 10
        odset 4 0       ; 8 idle clocks finish the transfer
        count 8
idle:
        set 0 1
        delay 10
        set 0 0
        delay 10
        loop idle
        stop
