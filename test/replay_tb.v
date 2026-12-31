// Feed pin transactions from the Verilator peer tests into a second simulator.
`timescale 1ns/1ps
`default_nettype none
module replay_tb;
    reg clk;
    reg [47:0] v;
    wire [7:0] status, oe, pins;
    tt_um_plssubscribe_pinrelay dut(.clk(clk), .ena(1'b1), .rst_n(v[40]), .ui_in(v[39:32]),
      .uio_in(v[31:24]), .uo_out(status), .uio_oe(oe), .uio_out(pins));
    integer fd, i;
    initial begin
        fd = $fopen("build/pins.hex","r");
        if (!fd) $fatal(1,"no stimulus");
        clk = 0;
        for (i = 0; $fscanf(fd,"%h\n",v) == 1; i = i+1) begin
            #12.5 clk = 1;
            #12.5 clk = 0;
            if ({status,oe,pins} !== v[23:0])
                $fatal(1,"tick %0d, got %h expected %h", i, {status,oe,pins},v[23:0]);
        end
        if (!$feof(fd) || i != `N_VECTORS) $fatal(1,"short or malformed trace");
        $display("PASS: %0d clocks of control, protocol and queue traffic", i);
        $finish;
    end
endmodule
`default_nettype wire
