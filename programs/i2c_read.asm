; I2C controller, read one byte, 100 kHz at 50 MHz
; SCL = uio 5, SDA = uio 4, send = input 2 (needs pull-up resistors)
idle:
        wait 2 0
        wait 2 1
        odset 4 0       ; start: SDA falls while SCL is high
        delay 249
        odset 5 0
        pull            ; address byte (last bit 1) from ui_in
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
        in 4 msb        ; answer bit: 0 means received
        delay 245
        odset 5 0
        count 8
read:
        delay 248
        odset 5 1
        wait 5 1
        in 4 msb
        delay 245
        odset 5 0
        loop read
        delay 248       ; SDA left high: tells the device we are done
        odset 5 1
        wait 5 1
        delay 246
        odset 5 0
        odset 4 0
        delay 247
        odset 5 1
        wait 5 1
        delay 246
        odset 4 1       ; stop: SDA rises while SCL is high
        delay 249
        jmp idle
