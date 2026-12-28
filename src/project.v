/*
 * Copyright (c) 2026 Md Maaz Nabeel
 * SPDX-License-Identifier: Apache-2.0
 *
 * Milestone 1: a UART transmitter (8 data bits, no parity, 1 stop bit).
 * 115200 baud from a 50 MHz clock.
 */

`default_nettype none

module tt_um_maaz_sketch_protocol_emulator (
    input  wire [7:0] ui_in,    // byte to send
    output wire [7:0] uo_out,   // [0] = TX, [1] = busy
    input  wire [7:0] uio_in,   // [0] = send
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n     // low to reset
);

  localparam [8:0] LAST_TICK = 9'd433;  // 434 clock cycles per bit

  // "send" comes from outside, so pass it through flip-flops first
  reg send_1, send_2, send_old;
  wire send_pressed = send_2 & ~send_old;  // true for one cycle

  reg [9:0] shifter;     // stop bit, 8 data bits, start bit
  reg [3:0] bits_left;   // 0 means idle
  reg [8:0] tick;        // counts clock cycles within one bit

  wire busy = (bits_left != 4'd0);

  always @(posedge clk) begin
    if (!rst_n) begin
      send_1    <= 1'b0;
      send_2    <= 1'b0;
      send_old  <= 1'b0;
      shifter   <= 10'h3FF;  // the line rests high
      bits_left <= 4'd0;
      tick      <= 9'd0;
    end else begin
      send_1   <= uio_in[0];
      send_2   <= send_1;
      send_old <= send_2;

      if (!busy) begin
        if (send_pressed) begin
          shifter   <= {1'b1, ui_in, 1'b0};
          bits_left <= 4'd10;
          tick      <= 9'd0;
        end
      end else if (tick == LAST_TICK) begin
        tick      <= 9'd0;
        shifter   <= {1'b1, shifter[9:1]};  // next bit, smallest first
        bits_left <= bits_left - 4'd1;
      end else begin
        tick <= tick + 9'd1;
      end
    end
  end

  assign uo_out  = {6'b0, busy, shifter[0]};
  assign uio_out = 8'b0;
  assign uio_oe  = 8'b0;  // all bidirectional pins are inputs

  wire _unused = &{ena, uio_in[7:1], 1'b0};

endmodule
