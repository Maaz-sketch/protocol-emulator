/*
 * Copyright (c) 2026 Md Maaz Nabeel
 * SPDX-License-Identifier: Apache-2.0
 *
 * A dual-core protocol emulator. Each core has 256 instructions of 16 bits in
 * its own SRAM macro and runs one instruction per clock cycle (DELAY and WAIT
 * take longer). Both cores share the pins, and one core can take the byte the
 * other has received.
 */

`default_nettype none

module tt_um_maaz_sketch_protocol_emulator (
    input  wire [7:0] ui_in,    // program byte when loading, data byte when running
    output wire [7:0] uo_out,   // program pins, or a received byte
    input  wire [7:0] uio_in,   // [0] load, [1] strobe, [6] core select, [7] read
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n     // low to reset
);

  // Reset acts at once and is released in step with the clock.
  reg [1:0] reset_sync;
  wire      reset_n = reset_sync[1];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) reset_sync <= 2'b00;
    else        reset_sync <= {reset_sync[0], 1'b1};
  end

  // outside signals go through two flip-flops
  reg [7:0] pins_1, pins;
  reg       strobe_old;

  always @(posedge clk or negedge reset_n) begin
    if (!reset_n) begin
      pins_1     <= 8'd0;
      pins       <= 8'd0;
      strobe_old <= 1'b0;
    end else begin
      pins_1     <= uio_in;
      pins       <= pins_1;
      strobe_old <= pins[1];
    end
  end

  wire load   = pins[0];
  wire strobe = pins[1] & ~strobe_old;
  wire select = pins[6];          // which core to load or read
  wire reading = pins[7];

  // While running, a strobe talks to the chosen core's queues: with read low
  // it adds ui_in to the send queue, with read high it removes the oldest
  // received byte.
  wire host_push = strobe & ~load & ~reading;

  wire [7:0] out0, out1, od0, od1, rx0, rx1, head0, head1;
  wire [3:0] status0, status1;
  wire       split0, split1;
  // A pin is low if either core drives it low. An unused core leaves all high.
  wire [7:0] bus = out0 & out1 & {7'h7F, can_txd};

  // CAN block, switched on by "can n" on core 1. It takes frames from core 0's
  // send queue and puts received frames in core 1's receive queue.
  wire        can_on0, can_on1, can_txd, can_pending, can_passive, can_bus_off, can_overrun;
  wire        can_take, can_put, can_room0, can_room1, empty0, empty1;
  wire [11:0] can_len0, can_len1;
  wire [7:0]  can_data, host_head0, host_head1;

  can_unit can0 (
      .clk(clk), .reset_n(reset_n), .on(can_on1), .len(can_len1), .rxd(pins[3]),
      .tx_head(host_head0), .tx_empty(empty0), .tx_take(can_take), .rx_room(can_room1),
      .rx_put(can_put), .rx_byte(can_data), .txd(can_txd), .pending(can_pending),
      .passive(can_passive), .bus_off(can_bus_off), .overrun(can_overrun));

  // Reading normally shows the whole byte. If the chosen core has run "split",
  // outputs 0 to 3 keep following the programs and outputs 4 to 7 show the
  // queue flags, then the low half, then the high half. Each strobe moves on.
  wire [7:0] shown = select ? head1 : head0;
  wire [3:0] flags = select ? status1 : status0;
  wire       split = select ? split1 : split0;
  reg  [1:0] step;

  always @(posedge clk or negedge reset_n) begin
    if (!reset_n)     step <= 2'd0;
    else if (!reading) step <= 2'd0;
    else if (strobe)  step <= (step == 2'd2) ? 2'd0 : step + 2'd1;
  end

  wire [3:0] half = (step == 2'd0) ? flags : (step == 2'd1) ? shown[3:0] : shown[7:4];

  // In split mode a byte is removed only after its high half has been shown.
  wire host_pop  = strobe & ~load & reading & (~split | (step == 2'd2));

  pe_core core0 (
      .clk(clk), .reset_n(reset_n), .load(load), .load_me(load & ~select),
      .strobe(strobe), .host_byte(ui_in), .pins(pins), .bus(bus),
      .other_rx(rx1), .out_pins(out0), .od_low(od0), .rx(rx0),
      .host_push(host_push & ~select), .host_pop(host_pop & ~select), .rx_head(head0), .status(status0), .split(split0),
      .can_take(can_take), .can_put(1'b0), .can_byte(8'd0), .can_on(can_on0), .can_len(can_len0),
      .tx_head(host_head0), .tx_empty(empty0), .rx_room(can_room0));

  pe_core core1 (
      .clk(clk), .reset_n(reset_n), .load(load), .load_me(load & select),
      .strobe(strobe), .host_byte(ui_in), .pins(pins), .bus(bus),
      .other_rx(rx0), .out_pins(out1), .od_low(od1), .rx(rx1),
      .host_push(host_push & select), .host_pop(host_pop & select), .rx_head(head1), .status(status1), .split(split1),
      .can_take(1'b0), .can_put(can_put), .can_byte(can_data), .can_on(can_on1), .can_len(can_len1),
      .tx_head(host_head1), .tx_empty(empty1), .rx_room(can_room1));

  // with CAN on, outputs 1 to 4 report it
  wire [7:0] shown_bus = can_on1 ? {bus[7:5], can_overrun, can_bus_off, can_passive, can_pending, bus[0]} : bus;

  assign uo_out  = !reading ? shown_bus : split ? {half, shown_bus[3:0]} : shown;
  // Open-drain: pins 4 and 5 are only ever pulled low or left floating.
  assign uio_out = 8'b0;
  assign uio_oe  = (od0 | od1) & 8'b0011_0000;

  wire _unused = &{ena, can_on0, can_len0, host_head1, empty1, can_room0, 1'b0};

endmodule


module pe_core (
    input  wire       clk,
    input  wire       reset_n,
    input  wire       load,       // hold the core
    input  wire       load_me,    // this core is being programmed
    input  wire       strobe,
    input  wire [7:0] host_byte,
    input  wire [7:0] pins,       // synchronised inputs
    input  wire [7:0] bus,        // combined outputs of both cores
    input  wire [7:0] other_rx,
    output reg  [7:0] out_pins,
    output reg  [7:0] od_low,    // 1 = pull that open-drain pin low
    output reg  [7:0] rx,        // bits collected by IN
    input  wire       host_push, // host adds host_byte to the send queue
    input  wire       host_pop,  // host removes the oldest received byte
    output wire [7:0] rx_head,   // oldest queued byte, or rx if the queue is empty
    output wire [3:0] status,    // send full, send empty, receive full, byte waiting
    output reg        split,     // host reads this core in half bytes
    input  wire       can_take,  // CAN block removes a byte from the send queue
    input  wire       can_put,   // CAN block adds a byte to the receive queue
    input  wire [7:0] can_byte,
    output reg        can_on,
    output reg [11:0] can_len,   // clock cycles per CAN bit
    output wire [7:0] tx_head,
    output wire       tx_empty,
    output wire       rx_room    // at least 13 free places
);

  localparam [3:0] SET = 4'd1, OUT = 4'd2, WAIT = 4'd3, DELAY = 4'd4,
                   COUNT = 4'd5, LOOP = 4'd6, JMP = 4'd7, PULL = 4'd8,
                   IN = 4'd9,
                   COUNT2 = 4'd10, LOOP2 = 4'd11,
                   PUSH = 4'd12, SPLIT = 4'd13,
                   CAN = 4'd14,
                   GOTO = 4'd15;  // any other opcode stops the core

  reg [7:0]  load_addr;
  reg [8:0]  length;     // words written by the last load of this core
  reg        settle;     // the cycle after a strobe during load
  reg        low_byte_next;
  reg [7:0]  high_byte;

  reg [7:0]  pc;       // which instruction is running
  reg [7:0]  next_pc;
  reg [7:0]  data;     // byte being sent
  reg [7:0]  count;    // loop counter
  reg [7:0]  count2;   // second loop counter, for nested loops
  reg [11:0] timer;    // for DELAY

  // The SRAM reads on the clock edge, so it is given the address of the next
  // instruction. Its output then matches pc, and jumps cost no extra cycle.
  // SRAM has no reset: words that were never loaded read as STOP.
  wire        halt      = load | settle;
  wire        write     = load_me & strobe & low_byte_next;
  wire [7:0]  mem_addr  = write ? load_addr : next_pc;
  wire [15:0] mem_out;
  wire [15:0] instr     = ({1'b0, pc} < length) ? mem_out : 16'd0;
  wire [3:0]  opcode = instr[15:12];
  wire [2:0]  pin    = instr[11:9];
  wire [11:0] number = instr[11:0];

  // JMP (jif) jumps if the pin equals bit 8. GOTO jumps always, or with bit 8
  // set (jlost) if output 0 is high but the input pin reads low, which on a
  // shared bus means another device is driving it.
  wire jif_taken  = pins[pin] == instr[8];
  wire goto_taken = ~instr[8] | (bus[0] & ~pins[pin]);
  // WAIT: bit 1 watches an output pin, so one core can signal the other
  wire watched   = instr[1] ? bus[pin] : pins[pin];
  wire next_bit  = instr[0] ? data[7] : data[0];

  // Two queues of 16 bytes: host to core (tx) and core to host (rx)
  reg [7:0] txq [0:15];
  reg [7:0] rxq [0:15];
  reg [3:0] tx_first, tx_next, rx_first, rx_next;
  reg [4:0] tx_used, rx_used;

  wire running = reset_n & ~halt;
  // PULL with bit 1 set takes from the send queue, and waits while it is empty
  wire tx_take = running & (opcode == PULL) & instr[1] & (tx_used != 5'd0);
  wire tx_remove = tx_take | (can_take & (tx_used != 5'd0));
  wire tx_add  = host_push & ((tx_used != 5'd16) | tx_remove);
  wire rx_take = host_pop & (rx_used != 5'd0);
  // PUSH never waits, so timing stays fixed. A byte is dropped if full.
  wire rx_add  = running & ((opcode == PUSH) | can_put) & ((rx_used != 5'd16) | rx_take);
  assign tx_head  = txq[tx_first];
  assign tx_empty = tx_used == 5'd0;
  assign rx_room  = rx_used <= 5'd3;

  assign rx_head = (rx_used == 5'd0) ? rx : rxq[rx_first];

  assign status = {tx_used == 5'd16, tx_used == 5'd0, rx_used == 5'd16, rx_used != 5'd0};

  integer q;

  always @(posedge clk or negedge reset_n) begin
    if (!reset_n) begin
      for (q = 0; q < 16; q = q + 1) begin
        txq[q] <= 8'd0;
        rxq[q] <= 8'd0;
      end
      {tx_first, tx_next, rx_first, rx_next} <= 16'd0;
      {tx_used, rx_used} <= 10'd0;
    end else if (load) begin             // loading empties both queues
      {tx_first, tx_next, rx_first, rx_next} <= 16'd0;
      {tx_used, rx_used} <= 10'd0;
    end else begin
      if (tx_add) begin
        txq[tx_next] <= host_byte;
        tx_next      <= tx_next + 4'd1;
      end
      if (tx_remove) tx_first <= tx_first + 4'd1;
      tx_used <= tx_used + {4'd0, tx_add} - {4'd0, tx_remove};
      if (rx_add) begin
        rxq[rx_next] <= can_put ? can_byte : rx;
        rx_next      <= rx_next + 4'd1;
      end
      if (rx_take) rx_first <= rx_first + 4'd1;
      rx_used <= rx_used + {4'd0, rx_add} - {4'd0, rx_take};
    end
  end

  // where the core goes on the next clock edge
  always @* begin
    next_pc = pc + 8'd1;  // normally move to the next one
    case (opcode)
      SET, OUT, IN, COUNT, COUNT2, PUSH, SPLIT, CAN: ;
      WAIT:  if (watched != instr[0]) next_pc = pc;
      DELAY: if ({1'b0, timer} + 13'd1 < {1'b0, number}) next_pc = pc;
      LOOP:  if (count != 8'd1) next_pc = instr[7:0];
      LOOP2: if (count2 != 8'd1) next_pc = instr[7:0];
      JMP:   if (jif_taken) next_pc = instr[7:0];
      GOTO:  if (goto_taken) next_pc = instr[7:0];
      PULL:  if (instr[1] & ~tx_take) next_pc = pc;
      default: next_pc = pc;  // STOP
    endcase
    if (halt) next_pc = 8'd0;
  end

  // This core's program memory: 256 x 16, single port
  RM_IHPSG13_1P_256x16_c2_bm_bist mem (
      .A_CLK      (clk),
      .A_MEN      (1'b1),
      .A_WEN      (write),
      .A_REN      (~write),
      .A_ADDR     (mem_addr),
      .A_DIN      ({high_byte, host_byte}),
      .A_DLY      (1'b1),               // must be tied high (macro datasheet)
      .A_DOUT     (mem_out),
      .A_BM       (16'hFFFF),
      .A_BIST_CLK (1'b0),
      .A_BIST_EN  (1'b0),
      .A_BIST_MEN (1'b0),
      .A_BIST_WEN (1'b0),
      .A_BIST_REN (1'b0),
      .A_BIST_ADDR(8'd0),
      .A_BIST_DIN (16'd0),
      .A_BIST_BM  (16'd0)
  );

  always @(posedge clk or negedge reset_n) begin
    if (!reset_n) begin
      load_addr     <= 8'd0;
      length        <= 9'd0;
      settle        <= 1'b0;
      low_byte_next <= 1'b0;
      high_byte     <= 8'd0;
      pc            <= 8'd0;
      data          <= 8'd0;
      rx            <= 8'd0;
      od_low        <= 8'd0;
      count         <= 8'd0;
      count2        <= 8'd0;
      split         <= 1'b0;
      can_on        <= 1'b0;
      can_len       <= 12'd100;
      timer         <= 12'd0;
      out_pins      <= 8'hFF;
    end else if (halt) begin
      settle <= load & strobe;
      pc    <= next_pc;               // 0
      timer <= 12'd0;
      split <= 1'b0;
      can_on <= 1'b0;
      if (load_me) begin
        out_pins <= 8'hFF;
        od_low   <= 8'd0;
        if (strobe) begin
          if (low_byte_next) begin
            load_addr <= load_addr + 8'd1;     // the SRAM takes the word
            length    <= {1'b0, load_addr} + 9'd1;
          end else begin
            high_byte <= host_byte;
          end
          low_byte_next <= ~low_byte_next;
        end
      end
    end else begin
      load_addr     <= 8'd0;
      low_byte_next <= 1'b0;
      pc            <= next_pc;

      case (opcode)
        SET: begin
          if (instr[1]) od_low[pin]   <= ~instr[0];  // 0 pulls low, 1 lets go
          else          out_pins[pin] <= instr[0];
        end
        OUT: begin
          if (instr[1]) od_low[pin]   <= ~next_bit;
          else          out_pins[pin] <= next_bit;
          if (instr[0]) data <= {data[6:0], 1'b0};   // biggest bit first
          else          data <= {1'b0, data[7:1]};   // smallest bit first
        end
        DELAY: begin
          if ({1'b0, timer} + 13'd1 >= {1'b0, number}) begin
            timer <= 12'd0;
          end else begin
            timer <= timer + 12'd1;
          end
        end
        COUNT: count <= instr[7:0];
        LOOP: count <= count - 8'd1;
        COUNT2: count2 <= instr[7:0];
        LOOP2: count2 <= count2 - 8'd1;
        PULL: if (!instr[1])   data <= instr[0] ? other_rx : host_byte;
              else if (tx_take) data <= txq[tx_first];
        PUSH: ;                              // handled with the queues above
        SPLIT: split <= 1'b1;
        CAN: begin
          can_on  <= 1'b1;
          can_len <= number;
        end
        IN: begin
          if (instr[0]) rx <= {rx[6:0], pins[pin]};  // biggest bit first
          else          rx <= {pins[pin], rx[7:1]};  // smallest bit first
        end
        default: ;                  // STOP and jumps: see next_pc
      endcase
    end
  end

endmodule


// CAN 2.0A/B controller. A frame is a 13-byte record in both directions:
//   byte 0      bit 7 extended, bit 6 remote, bits 3..0 data length code
//   bytes 1..4  identifier, highest byte first
//   bytes 5..12 data, unused bytes zero
module can_unit (
    input  wire        clk,
    input  wire        reset_n,
    input  wire        on,
    input  wire [11:0] len,       // clock cycles per bit (100 = 500 kbit/s)
    input  wire        rxd,       // synchronised bus level
    input  wire [7:0]  tx_head,   // next byte from the host
    input  wire        tx_empty,
    output wire        tx_take,
    input  wire        rx_room,   // 13 bytes fit in the receive queue
    output wire        rx_put,
    output wire [7:0]  rx_byte,
    output reg         txd,
    output reg         pending,   // a frame is waiting to be acknowledged
    output wire        passive,
    output reg         bus_off,
    output reg         overrun    // a received frame was dropped
);
  // the order matters: ID_A to CRCDEL can hold stuff bits
  localparam [4:0] JOIN = 5'd0, IDLE = 5'd1, ID_A = 5'd2, SRR = 5'd3, IDE = 5'd4,
                   ID_B = 5'd5, RTR = 5'd6, R1 = 5'd7, R0 = 5'd8, DLC = 5'd9,
                   DATA = 5'd10, CRC = 5'd11, CRCDEL = 5'd12, ACK = 5'd13,
                   ACKDEL = 5'd14, EOF = 5'd15, INTER = 5'd16, FLAG = 5'd17,
                   DWAIT = 5'd18, DELIM = 5'd19;

  reg [4:0]   state;
  reg [6:0]   idx;               // bit number inside the field
  reg [11:0]  phase;             // clock cycles into the bit
  reg         synced, rxd_old, last_sample;
  reg         sending;           // this node is the transmitter of this frame
  reg         last_bit, overload;
  reg         was_tx;            // the frame that failed was ours
  reg [2:0]   run;               // equal bits in a row
  reg [14:0]  crc;
  reg         r_ide, r_rtr;
  reg [3:0]   r_dlc;
  reg [28:0]  r_id;
  reg [63:0]  r_data;
  reg [103:0] outgoing, txrec;
  reg [3:0]   out_left, loaded;
  reg [8:0]   tec;               // transmit error counter
  reg [7:0]   rec;               // receive error counter
  reg [6:0]   recovered;
  reg [3:0]   suspend;

  wire [11:0] sample_at = len - (len >> 2);       // 75 percent
  wire [11:0] sjw = len >> 3;                     // largest correction
  wire        falling = rxd_old & ~rxd;
  wire        hard = falling & ((state == IDLE) | ((state == INTER) & (idx != 7'd0)));
  wire        resync = falling & ~hard & ~synced & last_sample;
  wire        late = resync & (phase < sample_at) & txd;
  wire        early = resync & (phase > sample_at);
  wire        boundary = (phase >= len - 12'd1) | (early & (len - phase <= sjw));
  // A start edge that lands on the sample point restarts the bit instead, or the
  // start bit would be counted twice.
  wire        sample = (phase == sample_at) & ~hard;

  wire        t_ide = txrec[103];
  wire        t_rtr = txrec[102];
  wire [3:0]  t_dlc = txrec[99:96];
  wire [6:0]  t_bits = t_rtr ? 7'd0 : t_dlc[3] ? 7'd64 : {1'b0, t_dlc[2:0], 3'b000};
  wire [6:0]  r_bits = r_rtr ? 7'd0 : r_dlc[3] ? 7'd64 : {1'b0, r_dlc[2:0], 3'b000};
  wire [3:0]  dlc_now = {r_dlc[2:0], rxd};
  wire        no_data = r_rtr | (dlc_now == 4'd0);

  wire        stuffing = (state >= ID_A) & (state <= CRCDEL);
  wire        stuff_now = stuffing & (run == 3'd5);
  wire        crc_ok = crc == 15'd0;              // the CRC bits run through too
  wire        arbitrating = (state >= ID_A) & (state <= RTR);
  assign      passive = (tec >= 9'd128) | (rec >= 8'd128);

  // the bit to drive during the coming bit time
  wire field_bit =
      (state == ID_A) ? (t_ide ? txrec[7'd92 - idx] : txrec[7'd74 - idx]) :
      (state == SRR)  ? (t_ide | t_rtr) :
      (state == IDE)  ? t_ide :
      (state == ID_B) ? txrec[7'd81 - idx] :
      (state == RTR)  ? t_rtr :
      ((state == R1) | (state == R0)) ? 1'b0 :
      (state == DLC)  ? txrec[7'd99 - idx] :
      (state == DATA) ? txrec[7'd63 - idx] :
      (state == CRC)  ? crc[14] : 1'b1;
  wire start_frame = (state == IDLE) & pending & (suspend == 4'd0) & ~bus_off;
  wire next_tx =
      (state == FLAG) ? (passive & ~overload) :
      (state == ACK)  ? (sending | ~crc_ok) :
      stuff_now       ? (sending ? ~last_bit : 1'b1) :
      start_frame     ? 1'b0 :
      sending         ? field_bit : 1'b1;

  wire lost = sending & arbitrating & txd & ~rxd & ~stuff_now;
  wire bit_error = sending & (txd != rxd) & ~lost & (state >= ID_A) & (state <= EOF) & (state != ACK);

  assign tx_take = on & ~pending & ~tx_empty;
  assign rx_put = out_left != 4'd0;
  assign rx_byte = outgoing[103:96];

  // what went wrong in the bit being sampled
  wire stuff_error = stuff_now & (rxd == last_bit);
  wire ack_error = (state == ACK) & sending & rxd;
  wire form_error =
      (((state == CRCDEL) & ~stuff_now) & ~rxd) |
      ((state == ACKDEL) & (~rxd | (~sending & ~crc_ok))) |
      ((state == EOF) & ~rxd & (sending | (idx != 7'd6))) |
      ((state == DELIM) & ~rxd & (idx != 7'd6));
  // we drive a start bit or an error flag but the bus stays recessive: without
  // this, a broken RXD wire would leave TXD low for good
  wire sof_error = (state == IDLE) & ~txd & rxd;
  wire flag_error = (state == FLAG) & ~txd & rxd;
  wire error = stuff_error | bit_error | ack_error | form_error | sof_error | flag_error;
  wire ours = sending | sof_error | (flag_error & was_tx);
  wire overload_seen =
      ((state == EOF) & ~rxd & ~sending & (idx == 7'd6)) |
      ((state == INTER) & ~rxd & (idx != 7'd2)) |
      ((state == DELIM) & ~rxd & (idx == 7'd6));
  wire sof_seen = ~rxd & ((state == IDLE) | ((state == INTER) & (idx == 7'd2)));
  wire deliver = (state == EOF) & rxd & ~sending & (idx == 7'd5);

  always @(posedge clk or negedge reset_n) begin
    if (!reset_n) begin
      state <= JOIN;  idx <= 7'd0;  phase <= 12'd0;  txd <= 1'b1;
      synced <= 1'b0;  rxd_old <= 1'b1;  last_sample <= 1'b1;
      sending <= 1'b0;  last_bit <= 1'b1;  overload <= 1'b0;  run <= 3'd0;
      was_tx <= 1'b0;
      crc <= 15'd0;  r_ide <= 1'b0;  r_rtr <= 1'b0;  r_dlc <= 4'd0;
      r_id <= 29'd0;  r_data <= 64'd0;  outgoing <= 104'd0;  txrec <= 104'd0;
      out_left <= 4'd0;  loaded <= 4'd0;  pending <= 1'b0;  overrun <= 1'b0;
      tec <= 9'd0;  rec <= 8'd0;  recovered <= 7'd0;  suspend <= 4'd0;
      bus_off <= 1'b0;
    end else if (!on) begin
      state <= JOIN;  idx <= 7'd0;  phase <= 12'd0;  txd <= 1'b1;
      synced <= 1'b0;  rxd_old <= 1'b1;  last_sample <= 1'b1;
      sending <= 1'b0;  out_left <= 4'd0;  loaded <= 4'd0;  pending <= 1'b0;
      overrun <= 1'b0;  tec <= 9'd0;  rec <= 8'd0;  recovered <= 7'd0;
      suspend <= 4'd0;  bus_off <= 1'b0;
    end else begin
      rxd_old <= rxd;

      // host to transmit record, one byte a cycle
      if (tx_take) begin
        txrec <= {txrec[95:0], tx_head};
        if (loaded == 4'd12) begin
          loaded <= 4'd0;
          pending <= 1'b1;
        end else loaded <= loaded + 4'd1;
      end
      // received record to the queue
      if (rx_put) begin
        outgoing <= {outgoing[95:0], 8'd0};
        out_left <= out_left - 4'd1;
      end

      // bit timing
      if (hard) begin
        phase <= 12'd3;                  // the edge is already 3 cycles old
        synced <= 1'b1;
        if (start_frame) txd <= 1'b0;    // someone else started: join in
      end else if (boundary) begin
        phase <= 12'd0;
        synced <= early;
        txd <= next_tx;
      end else if (late) begin
        phase <= (phase > sjw) ? phase + 12'd1 - sjw : 12'd1;
        synced <= 1'b1;
      end else if (early) begin
        phase <= phase + 12'd1 + sjw;
        synced <= 1'b1;
      end else phase <= phase + 12'd1;

      if (sample) begin
        last_sample <= rxd;
        if (lost) sending <= 1'b0;

        if (error) begin
          state <= FLAG;
          idx <= 7'd0;
          overload <= 1'b0;
          sending <= 1'b0;
          was_tx <= ours;
          if (ours) begin
            // a lone, error-passive sender must not go bus off for lack of ACK
            // nor for a recessive stuff bit overwritten during arbitration
            if (!(ack_error & passive) & !(arbitrating & stuff_error & txd))
              tec <= tec + 9'd8;
            if (passive) suspend <= 4'd8;
          end else if (rec < 8'd128) rec <= rec + (flag_error ? 8'd8 : 8'd1);
        end else if (overload_seen) begin
          state <= FLAG;
          idx <= 7'd0;
          overload <= 1'b1;
          was_tx <= 1'b0;
        end else if (sof_seen) begin
          state <= ID_A;
          idx <= 7'd0;
          sending <= pending & (suspend == 4'd0) & ~bus_off;
          crc <= 15'd0;
          run <= 3'd1;
          last_bit <= 1'b0;
          r_ide <= 1'b0;  r_rtr <= 1'b0;  r_dlc <= 4'd0;
          r_id <= 29'd0;  r_data <= 64'd0;
        end else if (stuff_now) begin
          run <= 3'd1;
          last_bit <= rxd;
        end else begin
          if ((state >= ID_A) & (state <= CRC)) begin
            run <= (rxd == last_bit) ? run + 3'd1 : 3'd1;
            last_bit <= rxd;
            crc <= {crc[13:0], 1'b0} ^ ((rxd ^ crc[14]) ? 15'h4599 : 15'd0);
          end
          idx <= idx + 7'd1;
          case (state)
            JOIN: begin                  // wait for 11 recessive bits
              if (!rxd) idx <= 7'd0;
              else if (idx == 7'd10) begin
                idx <= 7'd0;
                if (!bus_off) state <= IDLE;
                else if (recovered == 7'd127) begin
                  bus_off <= 1'b0;  tec <= 9'd0;  rec <= 8'd0;
                  state <= IDLE;                 // listen at once
                end else recovered <= recovered + 7'd1;
              end
            end
            IDLE: begin
              idx <= 7'd0;
              if (suspend != 4'd0) suspend <= suspend - 4'd1;
            end
            ID_A: begin
              r_id <= {r_id[27:0], rxd};
              if (idx == 7'd10) state <= SRR;
            end
            SRR: begin r_rtr <= rxd;  state <= IDE; end
            IDE: begin
              r_ide <= rxd;
              idx <= 7'd0;
              state <= rxd ? ID_B : R0;
            end
            ID_B: begin
              r_id <= {r_id[27:0], rxd};
              if (idx == 7'd17) state <= RTR;
            end
            RTR: begin r_rtr <= rxd;  state <= R1; end
            R1: state <= R0;
            R0: begin state <= DLC;  idx <= 7'd0; end
            DLC: begin
              r_dlc <= dlc_now;
              if (idx == 7'd3) begin
                idx <= 7'd0;
                state <= no_data ? CRC : DATA;
              end
            end
            DATA: begin
              r_data[~idx[5:0]] <= rxd;
              if (idx + 7'd1 == (sending ? t_bits : r_bits)) begin
                idx <= 7'd0;
                state <= CRC;
              end
            end
            CRC: if (idx == 7'd14) state <= CRCDEL;
            CRCDEL: state <= ACK;
            ACK: begin state <= ACKDEL;  idx <= 7'd0; end
            ACKDEL: begin state <= EOF;  idx <= 7'd0; end
            EOF: begin
              if (deliver) begin
                if (rec[7]) rec <= 8'd127;          // leave error passive
                else if (rec != 8'd0) rec <= rec - 8'd1;
                if (rx_room & (out_left == 4'd0)) begin
                  outgoing <= {r_ide, r_rtr, 2'b00, r_dlc, 3'b000, r_id, r_data};
                  out_left <= 4'd13;
                end else overrun <= 1'b1;
              end
              if (idx == 7'd6) begin
                state <= INTER;
                idx <= 7'd0;
                if (sending) begin
                  pending <= 1'b0;
                  sending <= 1'b0;
                  if (tec != 9'd0) tec <= tec - 9'd1;
                  if (passive) suspend <= 4'd8;
                end
              end
            end
            INTER: if (idx == 7'd2) begin state <= IDLE;  idx <= 7'd0; end
            FLAG: if (idx == 7'd5) begin state <= DWAIT;  idx <= 7'd0; end
            DWAIT: begin                 // idx is 0 on the first bit only
              idx <= 7'd1;
              if (rxd) begin state <= DELIM;  idx <= 7'd0; end
              // others saw no error until we flagged it, so the fault is ours
              else if ((idx == 7'd0) & ~overload & ~was_tx & (rec < 8'd128))
                rec <= rec + 8'd8;
            end
            DELIM: if (idx == 7'd6) begin state <= INTER;  idx <= 7'd0; end
            default: state <= JOIN;
          endcase
        end
      end

      if (tec >= 9'd256 && !bus_off) begin
        bus_off <= 1'b1;  state <= JOIN;  idx <= 7'd0;  recovered <= 7'd0;
        sending <= 1'b0;  txd <= 1'b1;  tec <= 9'd255;
      end
    end
  end
endmodule
