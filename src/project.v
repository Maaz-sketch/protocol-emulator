/*
 * Copyright (c) 2026 Md Maaz Nabeel
 * SPDX-License-Identifier: Apache-2.0
 *
 * Version 3 of a tiny protocol processor (UART, SPI and I2C).
 * 64 instructions of 16 bits, one instruction per clock cycle
 * (DELAY and WAIT take longer).
 *
 * Instruction: [15:12] opcode, [11:9] pin, [11:0] number, [0] value/flag, [1] open-drain
 */

`default_nettype none

module tt_um_maaz_sketch_protocol_emulator (
    input  wire [7:0] ui_in,    // program byte when loading, data byte when running
    output wire [7:0] uo_out,   // program pins, or the received byte
    input  wire [7:0] uio_in,   // [0] load, [1] strobe, [7:2] pins for WAIT and IN
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n     // low to reset
);

  localparam [3:0] STOP = 4'd0, SET = 4'd1, OUT = 4'd2, WAIT = 4'd3,
                   DELAY = 4'd4, COUNT = 4'd5, LOOP = 4'd6, JMP = 4'd7,
                   PULL = 4'd8, IN = 4'd9;

  // outside signals go through two flip-flops
  reg [7:0] pins_1, pins;
  reg       strobe_old;
  wire      load   = pins[0];
  wire      strobe = pins[1] & ~strobe_old;

  reg [15:0] memory [0:63];
  reg [5:0]  load_addr;
  reg        low_byte_next;
  reg [7:0]  high_byte;

  reg [5:0]  pc;       // which instruction is running
  reg [7:0]  data;     // byte being sent
  reg [7:0]  rx;       // byte being received
  reg [7:0]  out_pins; // pins the program controls
  reg [7:0]  od_low;   // bidirectional pins being pulled low (I2C)
  reg [7:0]  count;    // loop counter
  reg [11:0] timer;    // for DELAY

  wire [15:0] instr  = memory[pc];
  wire [3:0]  opcode = instr[15:12];
  wire [2:0]  pin    = instr[11:9];
  wire [11:0] number = instr[11:0];

  integer i;

  // Reset acts at once and is released in step with the clock. It goes straight
  // to each flip-flop's reset pin, so gate-level simulation starts from known values.
  reg [1:0] reset_sync;
  wire      reset_n = reset_sync[1];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) reset_sync <= 2'b00;
    else        reset_sync <= {reset_sync[0], 1'b1};
  end

  always @(posedge clk or negedge reset_n) begin
    if (!reset_n) begin
      pins_1        <= 8'd0;
      pins          <= 8'd0;
      strobe_old    <= 1'b0;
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
    end else begin
      pins_1     <= uio_in;
      pins       <= pins_1;
      strobe_old <= pins[1];

      if (load) begin
        // the processor is held while a program is loaded
        pc     <= 6'd0;
        timer  <= 12'd0;
        od_low <= 8'd0;
        if (strobe) begin
          if (low_byte_next) begin
            memory[load_addr] <= {high_byte, ui_in};
            load_addr         <= load_addr + 6'd1;
          end else begin
            high_byte <= ui_in;
          end
          low_byte_next <= ~low_byte_next;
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
            if (instr[1]) od_low[pin]   <= ~(instr[0] ? data[7] : data[0]);
            else          out_pins[pin] <= instr[0] ? data[7] : data[0];
            if (instr[0]) data <= {data[6:0], 1'b0};   // biggest bit first
            else          data <= {1'b0, data[7:1]};   // smallest bit first
          end
          WAIT: if (pins[pin] != instr[0]) pc <= pc;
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
          JMP:  pc <= instr[5:0];
          PULL: data <= ui_in;
          IN: begin
            if (instr[0]) rx <= {rx[6:0], pins[pin]};  // biggest bit first
            else          rx <= {pins[pin], rx[7:1]};  // smallest bit first
          end
          default: pc <= pc;          // STOP
        endcase
      end
    end
  end

  // uio_in[7] high shows the received byte on the outputs
  assign uo_out  = pins[7] ? rx : out_pins;
  // Open-drain: pins 4 to 6 are only ever pulled low or left floating.
  // A pull-up resistor makes them high. The other pins are always inputs.
  assign uio_out = 8'b0;
  assign uio_oe  = od_low & 8'b0111_0000;

  wire _unused = &{ena, 1'b0};

endmodule
