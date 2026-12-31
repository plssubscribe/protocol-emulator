// SPDX-License-Identifier: Apache-2.0
// PinRelay. Every protocol runs as a program loaded through the same five-byte port.
`default_nettype none
module tt_um_plssubscribe_pinrelay (
    input wire [7:0] ui_in, output wire [7:0] uo_out,
    input wire [7:0] uio_in, output wire [7:0] uio_out, output wire [7:0] uio_oe,
    input wire ena, input wire clk, input wire rst_n
);
    (* async_reg = "true" *) reg [15:0] meta, sync;
    reg cs_d, sck_d;
    wire cs = sync[0], sck = sync[1], mosi = sync[2];
    wire abort_all = sync[7];
    always @(posedge clk) begin
        if (!rst_n) begin
            meta <= 16'h0001;
            sync <= 16'h0001;
            cs_d <= 1;
            sck_d <= 0;
        end else begin
            meta <= {uio_in,ui_in};
            sync <= meta;
            cs_d <= cs;
            sck_d <= sck;
        end
    end

    // Mode 0, MSB first. Snapshot on header, commit only on a complete frame.
    reg [5:0] nbits;
    reg [39:0] frame;
    reg [31:0] reply;
    reg snap_valid;
    wire [3:0] op = frame[39:36];
    wire [1:0] dest = frame[35:34];
    wire [1:0] sel = frame[2:1]; // header bits 3:2 before eighth rising edge
    wire [3:0] query = frame[6:3];
    wire finish = cs && !cs_d;
    wire commit = finish && nbits == 40 && frame[33:32] == 0;
    wire clear = commit && op == 10;
    wire reset_all = !rst_n || clear;
    reg host_error, collision;
    reg [15:0] now;
    wire [3:0] active, failed, ready, errors, gets, full;
    wire [7:0] mail [0:3];
    wire [23:0] head [0:3];
    wire [23:0] info [0:3];
    wire [3:0] drive [0:3], enable [0:3];
    wire [31:0] status = {ready[sel],info[sel][23],active[sel],failed[sel],
                          host_error,collision,info[sel][22:0],3'b101};
    wire [31:0] answer = query == 4 ? {ready[sel],7'd0,head[sel]} :
                         query == 8 ? {16'h4c31,now} : status;
    always @(posedge clk) begin
        if (!rst_n || cs) begin
            nbits <= 0;
            frame <= 0;
            reply <= 0;
            snap_valid <= 0;
        end else if (sck && !sck_d) begin
            if (nbits < 41) nbits <= nbits + 1'b1;
            frame <= {frame[38:0],mosi};
            if (nbits == 7) begin
                reply <= answer;
                snap_valid <= ready[sel];
            end
        end else if (!sck && sck_d && nbits > 8) begin
            reply <= {reply[30:0],1'b0};
        end
    end

    wire [9:0] ring_pins = {sync[9:8],sync[15:8]};
    wire [7:0] collide;
    genvar i;
    generate for (i=0;i<4;i=i+1) begin: lanes
        localparam PREV = (i+3)%4;
        localparam NEXT = (i+1)%4;
        wire addressed = commit && dest == i;
        wire stop = abort_all || (commit && op == 6 && frame[i]);
        wire start = commit && op == 5 && frame[i];
        pinrelay_lane engine (
            .clk(clk), .reset_all(reset_all), .now(now),
            .wipe(addressed && op == 1), .load(addressed && op == 2),
            .enqueue(addressed && op == 3), .dequeue(addressed && op == 4 && snap_valid),
            .watch(addressed && op == 7), .data(frame[15:0]),
            .start(start), .stop(stop), .error(errors[i]),
            .pins(ring_pins[2*i+:4]), .trig(sync[3+i]),
            .drive(drive[i]), .enable(enable[i]), .running(active[i]), .fault(failed[i]),
            .ready(ready[i]), .head(head[i]), .info(info[i]),
            .incoming(full[PREV]), .inbox(mail[PREV]), .take(gets[i]),
            .full(full[i]), .mail(mail[i]), .taken(gets[NEXT])
        );
        // Each physical pin has exactly two potential owners. On double claim
        // float just that pin, even if both drivers agree on the level.
        wire [1:0] a = enable[i][1:0], b = enable[PREV][3:2];
        assign collide[2*i+:2] = a & b;
        assign uio_oe[2*i+:2] = a ^ b;
        assign uio_out[2*i+:2] = (drive[i][1:0] & a) | (drive[PREV][3:2] & b);
    end endgenerate

    always @(posedge clk) begin
        if (reset_all) begin
            now <= 0;
            collision <= 0;
            host_error <= 0;
        end else begin
            now <= now + 1'b1;
            if (commit && op == 9) begin
                collision <= 0;
                host_error <= 0;
            end
            if (|collide) collision <= 1;
            if ((finish && (!commit || op > 10)) || |errors ||
                (commit && op == 5 && abort_all)) host_error <= 1;
        end
    end
    assign uo_out = {|active, host_error | (|failed), collision, ready, !cs && reply[31]};
    wire _unused = &{ena,1'b0};
endmodule

module pinrelay_lane (
    input wire clk, reset_all, input wire [15:0] now,
    input wire wipe, load, enqueue, dequeue, watch, input wire [15:0] data,
    input wire start, stop, output wire error,
    input wire [3:0] pins, input wire trig,
    output reg [3:0] drive, enable, output reg running, fault,
    output wire ready, output wire [23:0] head, info,
    input wire incoming, input wire [7:0] inbox, output wire take,
    output reg full, output reg [7:0] mail, input wire taken
);
    // Write only a stopped lane. length bounds all fetches, so the 512 store
    // bits need neither power-up values nor a high fan-out reset network.
    reg [15:0] code [0:31];
    reg [5:0] length;
    reg [4:0] pc;
    wire [15:0] ins = code[pc];
    wire [3:0] op = ins[15:12];
    wire [7:0] imm = ins[7:0];
    wire [1:0] pin = ins[1:0];
    reg [7:0] tx, rx, x;
    reg [11:0] delay_left;
    reg [15:0] timeout, stalled;
    reg [7:0] txq [0:3];
    reg [23:0] rxq [0:3];
    reg [1:0] tw, tr, rw, rr;
    reg [2:0] nt, nr;
    wire tx_full = nt == 4;
    wire rx_space = nr != 4;
    wire tx_data = nt != 0;
    assign ready = nr != 0;
    assign head = ready ? rxq[rr] : 24'b0;
    assign info = {tx_full,incoming,full,length,pc,nt,nr,4'b0};
    assign error = (load && (running || length == 32)) || (enqueue && tx_full) ||
                   (watch && running) || (start && (running || length == 0));
    wire init = reset_all || wipe;
    wire launch = start && !running && length != 0;
    always @(posedge clk) begin
        if (init) begin
            length <= 0;
            timeout <= 0;
        end else begin
            if (load && !running && length < 32) begin
                code[length[4:0]] <= data;
                length <= length + 1'b1;
            end
            if (watch && !running) timeout <= data;
        end
    end

    wire [15:0] cond = {1'b1, x == 0, tx == 0, rx == 0, rx[7], rx[0],
                        tx[7], tx[0], incoming, rx_space, tx_data, trig, pins};
    wire block_op = (op == 3 && cond[{1'b0,ins[2:0]}] != ins[3]) ||
                    (op == 7 && !tx_data) || (op == 8 && !rx_space) ||
                    (op == 11 && full) || (op == 12 && !incoming);
    wire bad = {1'b0,pc} >= length || op == 15 || (op == 14 && ins[11:8] > 8);
    wire issue = running && !stop && !init && delay_left == 0 && !bad && !block_op;
    wire pull = issue && op == 7;
    wire push = issue && op == 8;
    wire send = issue && op == 11;
    assign take = issue && op == 12;
    wire [7:0] payload = ins[8] ? imm : rx;

    // Both ends test occupancy at the start of the tick. A full-to-pop
    // transition frees space for the *following* tick. No bypass path.
    always @(posedge clk) begin
        if (init) begin
            tw <= 0; tr <= 0; rw <= 0; rr <= 0;
            nt <= 0; nr <= 0;
        end else begin
            if (enqueue && !tx_full) begin
                txq[tw] <= data[7:0];
                tw <= tw + 1'b1;
            end
            if (pull) tr <= tr + 1'b1;
            if (push) begin
                rxq[rw] <= {now,payload};
                rw <= rw + 1'b1;
            end
            if (dequeue) rr <= rr + 1'b1;
            case ({enqueue && !tx_full,pull})
                2'b10: nt <= nt + 1'b1;
                2'b01: nt <= nt - 1'b1;
                default: ;
            endcase
            case ({push,dequeue})
                2'b10: nr <= nr + 1'b1;
                2'b01: nr <= nr - 1'b1;
                default: ;
            endcase
        end
        // Mail is in transit independently of a lane restart or wipe.
        if (reset_all) begin
            full <= 0;
            mail <= 0;
        end else if (send) begin
            full <= 1;
            mail <= payload;
        end else if (taken) full <= 0;
    end

    wire serial = ins[2] ? tx[7] : tx[0];
    always @(posedge clk) begin
        if (init || stop || launch) begin
            pc <= 0;
            tx <= 0; rx <= 0; x <= 0;
            delay_left <= 0;
            stalled <= 0;
            drive <= 0; enable <= 0;
            running <= launch && !stop && !init;
            fault <= 0;
        end else if (running) begin
            if (delay_left != 0) delay_left <= delay_left - 1'b1;
            else if (bad || (block_op && timeout != 0 && stalled == timeout - 1'b1)) begin
                fault <= 1;
                running <= 0;
                enable <= 0;
            end else if (block_op) stalled <= stalled + 1'b1;
            else begin
                stalled <= 0;
                pc <= pc + 1'b1;
                case (op)
                    0: begin running <= 0; enable <= 0; pc <= pc; end
                    1: begin
                        drive <= ins[3:0]; enable <= ins[7:4];
                        delay_left <= {8'b0,ins[11:8]};
                    end
                    2: delay_left <= ins[11:0];
                    3: delay_left <= {4'b0,ins[11:4]};
                    4: if (cond[ins[8:5]] ^ ins[9]) pc <= ins[4:0];
                    5: x <= imm;
                    6: if (x != 0) begin x <= x - 1'b1; pc <= ins[4:0]; end
                    7: tx <= txq[tr];
                    8, 11: ; // host and ring writes above
                    9: begin
                        enable[pin] <= !ins[3] || !serial;
                        drive[pin] <= !ins[3] && serial;
                        tx <= ins[2] ? {tx[6:0],1'b0} : {1'b0,tx[7:1]};
                        delay_left <= {4'b0,ins[11:4]};
                    end
                    10: begin
                        rx <= ins[2] ? {rx[6:0],pins[pin]} : {pins[pin],rx[7:1]};
                        delay_left <= {4'b0,ins[11:4]};
                    end
                    12: tx <= inbox;
                    13: tx <= imm;
                    14: case (ins[11:8])
                        0: rx <= tx;
                        1: tx <= rx;
                        2: rx <= rx ^ imm;
                        3: tx <= tx ^ imm;
                        4: rx <= imm;
                        5: rx <= rx + imm;
                        6: rx <= now[7:0];
                        7: rx <= now[15:8];
                        8: begin
                            drive[pin] <= ins[2]; enable[pin] <= ins[3];
                            delay_left <= {8'b0,ins[7:4]};
                        end
                        default: ;
                    endcase
                    default: ;
                endcase
            end
        end
    end
endmodule
`default_nettype wire
