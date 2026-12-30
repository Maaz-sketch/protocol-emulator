/*
 * Copyright (c) 2026 Md Maaz Nabeel
 * SPDX-License-Identifier: Apache-2.0
 *
 * A dual-core protocol emulator. Each core has 64 instructions of 16 bits and
 * runs one instruction per clock cycle (DELAY and WAIT take longer). Both cores
 * share the pins, and one core can take the byte the other has received.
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

  wire [7:0] out0, out1, od0, od1, rx0, rx1;
  // A pin is low if either core drives it low. An unused core leaves all high.
  wire [7:0] bus = out0 & out1;

  pe_core core0 (
      .clk(clk), .reset_n(reset_n), .load(load), .load_me(load & ~select),
      .strobe(strobe), .host_byte(ui_in), .pins(pins), .bus(bus),
      .other_rx(rx1), .out_pins(out0), .od_low(od0), .rx(rx0));

  pe_core core1 (
      .clk(clk), .reset_n(reset_n), .load(load), .load_me(load & select),
      .strobe(strobe), .host_byte(ui_in), .pins(pins), .bus(bus),
      .other_rx(rx0), .out_pins(out1), .od_low(od1), .rx(rx1));

  assign uo_out  = reading ? (select ? rx1 : rx0) : bus;
  // Open-drain: pins 4 and 5 are only ever pulled low or left floating.
  assign uio_out = 8'b0;
  assign uio_oe  = (od0 | od1) & 8'b0011_0000;

  wire _unused = &{ena, 1'b0};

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
    output reg  [7:0] od_low,
    output reg  [7:0] rx
);

  localparam [3:0] SET = 4'd1, OUT = 4'd2, WAIT = 4'd3, DELAY = 4'd4,
                   COUNT = 4'd5, LOOP = 4'd6, JMP = 4'd7, PULL = 4'd8,
                   IN = 4'd9;     // any other opcode stops the core

  reg [15:0] memory [0:63];
  reg [5:0]  load_addr;
  reg        low_byte_next;
  reg [7:0]  high_byte;

  reg [5:0]  pc;       // which instruction is running
  reg [7:0]  data;     // byte being sent
  reg [7:0]  count;    // loop counter
  reg [11:0] timer;    // for DELAY

  wire [15:0] instr  = memory[pc];
  wire [3:0]  opcode = instr[15:12];
  wire [2:0]  pin    = instr[11:9];
  wire [11:0] number = instr[11:0];

  // JMP: bit 8 makes it conditional, bit 7 is the pin value that jumps
  wire take_jump = ~instr[8] | (pins[pin] == instr[7]);
  // WAIT: bit 1 watches an output pin, so one core can signal the other
  wire watched   = instr[1] ? bus[pin] : pins[pin];
  wire next_bit  = instr[0] ? data[7] : data[0];

  integer i;

  always @(posedge clk or negedge reset_n) begin
    if (!reset_n) begin
      load_addr     <= 6'd0;
      low_byte_next <= 1'b0;
      high_byte     <= 8'd0;
      pc            <= 6'd0;
      data          <= 8'd0;
      rx            <= 8'd0;
      od_low        <= 8'd0;
      count         <= 8'd0;
      timer         <= 12'd0;
      out_pins      <= 8'hFF;
      for (i = 0; i < 64; i = i + 1) memory[i] <= 16'd0;  // all STOP
    end else if (load) begin
      pc    <= 6'd0;
      timer <= 12'd0;
      if (load_me) begin
        out_pins <= 8'hFF;
        od_low   <= 8'd0;
        if (strobe) begin
          if (low_byte_next) begin
            memory[load_addr] <= {high_byte, host_byte};
            load_addr         <= load_addr + 6'd1;
          end else begin
            high_byte <= host_byte;
          end
          low_byte_next <= ~low_byte_next;
        end
      end
    end else begin
      load_addr     <= 6'd0;
      low_byte_next <= 1'b0;
      pc            <= pc + 6'd1;  // normally move to the next one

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
        WAIT: if (watched != instr[0]) pc <= pc;
        DELAY: begin
          if ({1'b0, timer} + 13'd1 >= {1'b0, number}) begin
            timer <= 12'd0;
          end else begin
            timer <= timer + 12'd1;
            pc    <= pc;
          end
        end
        COUNT: count <= instr[7:0];
        LOOP: begin
          count <= count - 8'd1;
          if (count != 8'd1) pc <= instr[5:0];
        end
        JMP:  if (take_jump) pc <= instr[5:0];
        PULL: data <= instr[0] ? other_rx : host_byte;
        IN: begin
          if (instr[0]) rx <= {rx[6:0], pins[pin]};  // biggest bit first
          else          rx <= {pins[pin], rx[7:1]};  // smallest bit first
        end
        default: pc <= pc;          // STOP
      endcase
    end
  end

endmodule
