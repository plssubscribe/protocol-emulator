# SPDX-License-Identifier: Apache-2.0
# Run once per (constraint set, corner) in a fresh OpenSTA process.
set_cmd_units -time ns -capacitance pF -current mA -voltage V -resistance kOhm -distance um
set sta_report_default_digits 6
set top tt_um_plssubscribe_pinrelay
read_liberty $::env(PINRELAY_STD)
read_liberty $::env(PINRELAY_IO)
read_verilog "$top.v"
link_design $top
read_sdc $::env(PINRELAY_SDC)
read_spef "$top.nom.spef"

if {![check_setup -verbose]} { error "Check constraints before interpreting slack" }
if {![get_property [get_clocks clk] is_propagated]} { error "Ideal clock" }
report_clock_properties
report_parasitic_annotation -report_unannotated
report_check_types -max_slew -max_capacitance -max_fanout -violators
foreach kind {max min} {
    report_checks -path_delay $kind -format full_clock_expanded
    if {[sta::endpoint_violation_count $kind] > 0} {
        report_checks -path_delay $kind -slack_max 0 -group_path_count 4000 \
            -endpoint_path_count 1 -sort_by_slack -format summary
    }
}
puts "RESULT [sta::worst_slack -max] [sta::worst_slack -min] [sta::endpoint_violation_count max] [sta::endpoint_violation_count min]"
