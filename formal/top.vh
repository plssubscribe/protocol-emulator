// Observers only. Inserted inside tt_um_plssubscribe_pinrelay by prove.py on a temporary copy.
// The two lane-select bits move left with each shift of the host request.
wire [1:0] f_header_lane = frame >> (nbits - 6'd6);
(* keep *) wire f_state = nbits <= 41 &&
    (!snap_valid || nbits == 41 || (nbits >= 8 && ready[f_header_lane])) &&
    info[0][6:4] <= 4 && info[1][6:4] <= 4 &&
    info[2][6:4] <= 4 && info[3][6:4] <= 4;
wire [7:0] f_a = {enable[3][1:0], enable[2][1:0], enable[1][1:0], enable[0][1:0]};
wire [7:0] f_b = {enable[2][3:2], enable[1][3:2], enable[0][3:2], enable[3][3:2]};
wire [7:0] f_a_data = {drive[3][1:0], drive[2][1:0], drive[1][1:0], drive[0][1:0]};
wire [7:0] f_b_data = {drive[2][3:2], drive[1][3:2], drive[0][3:2], drive[3][3:2]};
(* keep *) wire f_owners =
    (uio_oe == ((f_a | f_b) & ~(f_a & f_b))) &&
    (((uio_out ^ f_a_data) & f_a & uio_oe) == 0) &&
    (((uio_out ^ f_b_data) & f_b & uio_oe) == 0);
reg f_conflict, f_release;
always @(posedge clk) begin
    f_conflict <= !reset_all && (|(f_a & f_b));
    f_release <= reset_all || abort_all;
end
(* keep *) wire f_step =
    (!f_conflict || uo_out[5]) &&
    (!f_release || (uio_oe == 0 && !uo_out[7]));
(* keep *) wire f_abort_pin = ui_in[7];
