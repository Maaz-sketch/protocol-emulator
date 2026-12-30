; I2C controller, write one byte, 100 kHz at 50 MHz. Output 5 = no answer
; SCL = uio 5, SDA = uio 4, send = input 2 (needs pull-up resistors)
idle:
        wait 2 0
        wait 2 1
        set 5 0         ; clear the error flag
        odset 4 0       ; start: SDA falls while SCL is high
        delay 249
        odset 5 0
        pull            ; address byte (last bit 0) from ui_in
        count 8
bit:
        odout 4 msb     ; put the next bit on SDA
        delay 247
        odset 5 1       ; SCL rises
        wait 5 1        ; the device may hold SCL low
        delay 246
        odset 5 0
        loop bit
        odset 4 1       ; let go of SDA so the device can answer
        delay 247
        odset 5 1
        wait 5 1
        jif 4 1 nack    ; SDA high: the device did not answer
        delay 245
        odset 5 0
        wait 2 0        ; put the data byte on ui_in, then send again
        wait 2 1
        pull            ; take the byte from ui_in
        count 8
bit2:
        odout 4 msb     ; put the next bit on SDA
        delay 247
        odset 5 1       ; SCL rises
        wait 5 1        ; the device may hold SCL low
        delay 246
        odset 5 0
        loop bit2
        odset 4 1       ; let go of SDA so the device can answer
        delay 247
        odset 5 1
        wait 5 1
        jif 4 1 nack    ; SDA high: the device did not answer
        delay 245
        odset 5 0
stop:
        odset 4 0
        delay 247
        odset 5 1
        wait 5 1
        delay 246
        odset 4 1       ; stop: SDA rises while SCL is high
        delay 249
        jmp idle
nack:
        delay 245
        odset 5 0
        set 5 1         ; report the error, then end cleanly
        jmp stop
