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
foreach port [get_ports *] {
    set n [get_property $port name]
    if {$n == "clk" || $n == "ena"} {continue}
    set dir [get_property $port direction]
    foreach kind {min max} {
        puts "PORT $n $dir $kind"
        if {$dir == "input"} {
            report_checks -from $port -path_delay $kind -format summary
        } else {
            report_checks -to $port -path_delay $kind -format summary
        }
    }
}
puts "RESULT [sta::worst_slack -max] [sta::worst_slack -min] [sta::endpoint_violation_count max] [sta::endpoint_violation_count min]"
