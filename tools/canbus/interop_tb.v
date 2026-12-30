// our can_unit and the OpenCores (SJA1000 compatible) controller on one bus
`timescale 1ns/1ps
module tb;
  reg clk = 0, clk2 = 0;
  real half2 = 10.05;                 // the other node's clock is 0.5% slow
  always #10 clk = ~clk;
  always #(half2) clk2 = ~clk2;

  // ---- ours
  reg reset_n = 0, on = 0;
  reg [103:0] txshift = 0, rxshift = 0;
  integer txleft = 0, rxcount = 0, rxframes = 0;
  wire take, put, txd, pending, passive, bus_off, ovr;
  wire [7:0] rb;
  wire their_tx;
  wire bus = txd & their_tx;
  reg s1 = 1, s2 = 1;
  always @(posedge clk) begin s1 <= bus; s2 <= s1; end
  can_unit u (.clk(clk), .reset_n(reset_n), .on(on), .len(12'd100), .rxd(s2),
    .tx_head(txshift[103:96]), .tx_empty(txleft == 0), .tx_take(take), .rx_room(1'b1),
    .rx_put(put), .rx_byte(rb), .txd(txd), .pending(pending), .passive(passive),
    .bus_off(bus_off), .overrun(ovr));
  always @(posedge clk) begin
    if (take) begin txshift <= txshift << 8; txleft <= txleft - 1; end
    if (put) begin
      rxshift <= {rxshift[95:0], rb};
      if (rxcount == 12) begin rxcount <= 0; rxframes <= rxframes + 1; end
      else rxcount <= rxcount + 1;
    end
  end

  // ---- theirs
  reg wb_rst = 1, cyc = 0, stb = 0, we = 0;
  reg [7:0] wdat = 0, adr = 0;
  wire [7:0] rdat;
  wire ack, bus_off_on, irq_on, clkout;
  can_top o (.wb_clk_i(clk2), .wb_rst_i(wb_rst), .wb_dat_i(wdat), .wb_dat_o(rdat),
    .wb_cyc_i(cyc), .wb_stb_i(stb), .wb_we_i(we), .wb_adr_i(adr), .wb_ack_o(ack),
    .clk_i(clk2), .rx_i(bus), .tx_o(their_tx), .bus_off_on(bus_off_on), .irq_on(irq_on),
    .clkout_o(clkout));

  task access(input w, input [7:0] a, input [7:0] d, output [7:0] q);
    begin
      @(posedge clk2); #1 cyc = 1; stb = 1; we = w; adr = a; wdat = d;
      wait (ack); q = rdat;
      @(posedge clk2); #1 cyc = 0; stb = 0; we = 0;
      wait (!ack);
    end
  endtask
  reg [7:0] junk;
  task wr(input [7:0] a, input [7:0] d); access(1, a, d, junk); endtask
  task rd(input [7:0] a, output [7:0] q); access(0, a, 0, q); endtask

  // ---- random frames, as 13-byte records
  integer seed, frames, n, k, errors = 0, mode, nb;
  integer to_them = 0, to_us = 0, both = 0, nstd = 0, next = 0, nrtr = 0;
  reg [103:0] ours, theirs;
  reg [7:0] st, v;

  function [103:0] make(input dummy, input low);
    reg ext, rtr; reg [3:0] dlc; reg [28:0] id; reg [63:0] data; integer j, m, style;
    begin
      ext = $urandom(seed); rtr = ($urandom(seed) % 8) == 0;
      dlc = $urandom(seed) % 10; if (dlc == 9) dlc = 9 + $urandom(seed) % 7;
      id = $urandom(seed) & (ext ? 29'h1FFFFFFF : 29'h7FF);
      if ($urandom(seed) % 4 == 0) id = 0;
      id[0] = low;                      // two senders never share an identifier
      style = $urandom(seed) % 4;
      data = 0;
      m = rtr ? 0 : (dlc > 8 ? 8 : dlc);
      for (j = 0; j < m; j = j + 1)
        data[63 - 8*j -: 8] = style == 0 ? 8'h00 : style == 1 ? 8'hFF : $urandom(seed);
      make = {ext, rtr, 2'b00, dlc, 3'b000, id, data};
    end
  endfunction

  task load_theirs(input [103:0] f);
    integer j, base; reg [28:0] id;
    begin
      id = f[92:64];
      wr(16, {f[103], f[102], 2'b00, f[99:96]});
      if (f[103]) begin
        wr(17, id[28:21]); wr(18, id[20:13]); wr(19, id[12:5]); wr(20, {id[4:0], 3'b000});
        base = 21;
      end else begin
        wr(17, id[10:3]); wr(18, {id[2:0], 5'b00000});
        base = 19;
      end
      for (j = 0; j < 8; j = j + 1) wr(base + j, f[63 - 8*j -: 8]);
    end
  endtask

  task check_theirs(input [103:0] f);
    integer j, base, m; reg [28:0] id; reg [7:0] a, b, c, d;
    begin
      rd(16, a);
      if ({a[7], a[6], a[3:0]} !== {f[103], f[102], f[99:96]}) begin errors++; $display("their header %h want %h", a, f[103:96]); end
      if (a[7]) begin
        rd(17, a); rd(18, b); rd(19, c); rd(20, d); id = {a, b, c, d[7:3]}; base = 21;
      end else begin
        rd(17, a); rd(18, b); id = {18'd0, a, b[7:5]}; base = 19;
      end
      if (id !== f[92:64]) begin errors++; $display("their id %h want %h", id, f[92:64]); end
      m = f[102] ? 0 : (f[99:96] > 8 ? 8 : f[99:96]);
      for (j = 0; j < m; j = j + 1) begin
        rd(base + j, a);
        if (a !== f[63 - 8*j -: 8]) begin errors++; $display("their data %0d: %h want %h", j, a, f[63 - 8*j -: 8]); end
      end
      wr(1, 8'h04);                    // release the receive buffer
    end
  endtask

  initial begin
    if (!$value$plusargs("seed=%d", seed)) seed = 1;
    if (!$value$plusargs("frames=%d", frames)) frames = 100;
    if ($value$plusargs("half2=%f", half2)) ;
    #200 wb_rst = 0; reset_n = 1; #200;
    wr(0, 8'h01);                                 // reset mode
    wr(31, 8'h80);                                // PeliCAN
    wr(6, {2'd1, 6'd4});                          // tq = 10 clocks, SJW = 2 tq
    wr(7, {1'b0, 3'd2, 4'd5});                    // 1 + 6 + 3 tq = 100 clocks
    for (k = 16; k < 20; k = k + 1) wr(k, 8'h00);
    for (k = 20; k < 24; k = k + 1) wr(k, 8'hFF); // accept everything
    wr(0, 8'h08);                                 // run, single filter
    on = 1;
    #100000;
    for (n = 0; n < frames; n = n + 1) begin
      mode = $urandom(seed) % 3;                  // 0: they send, 1: we send, 2: both
      ours = make(0, 1'b0); theirs = make(0, 1'b1);
      k = rxframes;
      if (mode != 1) load_theirs(theirs);
      if (mode != 0) begin @(negedge clk); txshift = ours; txleft = 13; end
      if (mode == 2) begin repeat (13 + $urandom(seed) % 60) @(posedge clk); end
      if (mode != 1) wr(1, 8'h01);
      #1200000;                                   // room for two long frames
      if (mode != 1) begin
        rd(2, st);
        if (!st[3]) begin errors++; $display("%0d: their send did not complete, status %h", n, st); end
        if (rxframes != k + 1) begin errors++; $display("%0d: we received %0d frames", n, rxframes - k); end
        else if (rxshift !== theirs) begin errors++; $display("%0d: we got %h want %h", n, rxshift, theirs); end
      end
      if (mode != 0) begin
        if (pending) begin errors++; $display("%0d: our send did not complete", n); end
        rd(2, st);
        if (!st[0]) begin errors++; $display("%0d: they received nothing, status %h", n, st); end
        else check_theirs(ours);
      end
      to_us += mode != 1; to_them += mode != 0; both += mode == 2;
      if (errors > 8) n = frames;
    end
    rd(14, v); if (v != 0) begin errors++; $display("their receive error counter %0d", v); end
    rd(15, v); if (v != 0) begin errors++; $display("their transmit error counter %0d", v); end
    if (u.tec != 0 || u.rec != 0) begin errors++; $display("our counters tec=%0d rec=%0d", u.tec, u.rec); end
    $display("seed %0d half2 %0.3f: %0d frames to us, %0d to them, %0d simultaneous starts, errors %0d",
             seed, half2, to_us, to_them, both, errors);
    $finish;
  end
endmodule
