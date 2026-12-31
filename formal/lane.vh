// Observers only. Inserted inside pinrelay_lane by prove.py on a temporary copy.
// The top-level job proves the only environmental premise of the lane job.
(* keep *) wire f_pop_ok = !dequeue || ready;
`ifdef LANE_JOB
wire [1:0] f_tx_tail = tr + nt[1:0];
wire [1:0] f_rx_tail = rr + nr[1:0];
(* keep *) wire f_state =
    length <= 32 && nt <= 4 && nr <= 4 &&
    tw == f_tx_tail && rw == f_rx_tail &&
    (running || enable == 0) && (!running || (!fault && length != 0)) &&
    (!running || timeout == 0 || stalled < timeout) &&
    (!running || delay_left == 0 || stalled == 0);

// Compare the previous cycle's obligations against the current DUT state.
// The program index is fixed for the two frames, otherwise arbitrary.
(* anyconst *) reg [4:0] f_index;
reg [15:0] f_word, f_age, f_limit;
reg [23:0] f_head, f_regs;
reg [7:0] f_mail, f_inbox, f_payload;
reg [4:0] f_pc;
reg [3:0] f_oe, f_out;
reg [1:0] f_bit;
reg f_hold, f_release, f_illegal, f_blocked, f_done;
reg [5:0] f_length_next;
reg [2:0] f_tx_n, f_rx_n;
reg [1:0] f_tx_r, f_rx_r;
reg [7:0] f_tx_word, f_fetched;
reg [23:0] f_rx_word;
reg [11:0] f_delay;
reg f_pulled, f_waiting, f_timer;
wire f_store = load && !running && length < 32 && !init;
wire f_append = enqueue && nt < 4;
reg f_held_mail, f_taken, f_sent, f_consumed, f_od, f_serial;
wire f_execute = running && !init && !stop && delay_left == 0;
always @(posedge clk) begin
    f_word <= (f_store && length[4:0] == f_index) ? data : code[f_index];
    f_length_next <= init ? 0 : length + f_store;

    // Arbitrary slot and pointer checks cover simultaneous enqueue/dequeue.
    f_tx_n <= init ? 0 : nt + f_append - pull;
    f_rx_n <= init ? 0 : nr + push - dequeue;
    f_tx_r <= init ? 0 : tr + pull;
    f_rx_r <= init ? 0 : rr + dequeue;
    f_tx_word <= (!init && f_append && tw == f_index[1:0]) ?
                 data[7:0] : txq[f_index[1:0]];
    f_rx_word <= (push && rw == f_index[1:0]) ? {now, payload} : rxq[f_index[1:0]];
    f_fetched <= txq[tr];
    f_pulled <= pull;
    f_waiting <= running && !init && !stop && delay_left != 0;
    f_timer <= issue && op == 2;
    f_delay <= delay_left != 0 ? delay_left - 1'b1 : ins[11:0];
    f_hold <= ready && !init && !dequeue;
    f_head <= head;
    f_release <= init || stop || (issue && op == 0);
    f_illegal <= f_execute && ({1'b0, pc} >= length || op == 15 ||
                              (op == 14 && ins[11:8] > 8));
    f_blocked <= f_execute && !bad && block_op;
    f_done <= issue;
    f_age <= stalled;
    f_limit <= timeout;
    f_pc <= pc;
    f_regs <= {x, tx, rx};
    f_out <= drive;
    f_oe <= enable;
    f_mail <= mail;
    f_held_mail <= full && !reset_all;
    f_taken <= taken;
    f_sent <= send;
    f_payload <= payload;
    f_consumed <= take;
    f_inbox <= inbox;
    f_od <= issue && op == 9 && ins[3];
    f_bit <= ins[1:0];
    f_serial <= ins[2] ? tx[7] : tx[0];
end

wire f_expired = f_limit != 0 && (f_age + 16'd1 == f_limit);
wire f_safe_fault = fault && !running && enable == 0;
(* keep *) wire f_step =
    code[f_index] == f_word && length == f_length_next &&
    nt == f_tx_n && nr == f_rx_n && tr == f_tx_r && rr == f_rx_r &&
    txq[f_index[1:0]] == f_tx_word && rxq[f_index[1:0]] == f_rx_word &&
    (!f_pulled || tx == f_fetched) &&
    (!f_timer || delay_left == f_delay) &&
    (!f_waiting || (running && pc == f_pc && delay_left == f_delay &&
                    drive == f_out && enable == f_oe && {x, tx, rx} == f_regs)) &&
    (!f_hold || (ready && head == f_head)) &&
    (!f_release || (!running && enable == 0)) &&
    (!f_illegal || f_safe_fault) &&
    (!f_blocked || (f_expired ? f_safe_fault :
        (running && timeout == f_limit && delay_left == 0 &&
         stalled == f_age + 16'd1 && pc == f_pc &&
         {x, tx, rx} == f_regs && drive == f_out && enable == f_oe))) &&
    (!f_done || stalled == 0) &&
    (!f_held_mail || (mail == f_mail && full == !f_taken)) &&
    (!f_sent || (full && mail == f_payload)) &&
    (!f_consumed || tx == f_inbox) &&
    (!f_od || (!drive[f_bit] && enable[f_bit] == !f_serial));

(* keep *) wire f_local =
    (!push || nr < 4) && (!pull || nt > 0) && (!take || incoming) && (!send || !full) &&
    (!issue || ({1'b0, pc} < length && !block_op && !bad && f_execute)) &&
    (!(push || pull || take || send) || issue) &&
    (!(running && !init && !stop && delay_left == 0 && !bad && !block_op) || issue);
`endif
