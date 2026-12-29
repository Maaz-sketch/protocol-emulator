; SPI controller, mode 0, 1 MHz at 50 MHz, sends and receives together
; SCK = output 1, MOSI = output 2, CS = output 3, send = input 2, MISO = input 3
        set 3 1
        set 1 0
idle:
        wait 2 0
        wait 2 1
        pull
        count 8
        set 3 0         ; select the device
bit:
        out 2 msb
        delay 23
        set 1 1         ; device reads here
        in 3 msb        ; and we read the device
        delay 22
        set 1 0
        loop bit
        set 3 1
        jmp idle
