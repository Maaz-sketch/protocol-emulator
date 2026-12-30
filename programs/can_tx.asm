; CAN 2.0A transmit at 500 kbit/s with acknowledge check and arbitration.
; TXD = output 0, RXD = input 3 (both to a CAN transceiver), start = input 2.
; Make 16 bytes with tools/can_frame.py, queue all 16, then raise input 2.
; Results: output 3 = finished, output 1 = acknowledged, output 2 = gave up
; because another device drove the bus (queue the 16 bytes again to retry).
        set 1 0
        set 2 0
        set 3 0
start:
        wait 2 0
        wait 2 1
        set 1 0
        set 2 0
        set 3 0
idle:
        count 11        ; need 11 idle bit times before sending
quiet:
        jif 3 0 idle
        delay 98
        loop quiet
        count2 16
next:
        pull queue
        count 7
bit:
        out 0 msb
        delay 68
        jlost 3 abort   ; sample 70% into the bit
        delay 29
        loop bit
        out 0 msb
        delay 68
        jlost 3 abort
        delay 27
        loop2 next
        delay 71        ; the frame ends at the CRC delimiter: now the ACK slot
        jif 3 0 acked
        jmp done
acked:
        set 1 1
done:
        set 3 1
        jmp start
abort:
        loop2 drain     ; throw away the bytes not sent yet
        set 2 1
        jmp done
drain:
        pull queue
        jmp abort
