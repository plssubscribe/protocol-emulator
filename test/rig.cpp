// Expose only the package pins. No design internals are read or forced.
#include "Vtt_um_plssubscribe_pinrelay.h"
extern "C" Vtt_um_plssubscribe_pinrelay *create() { return new Vtt_um_plssubscribe_pinrelay; }
extern "C" void destroy(Vtt_um_plssubscribe_pinrelay *d) { d->final(); delete d; }
extern "C" unsigned tick(Vtt_um_plssubscribe_pinrelay *d, unsigned ui, unsigned pins, unsigned rst_n) {
    d->ena = 1;
    d->rst_n = rst_n;
    d->ui_in = ui;
    d->uio_in = pins;
    d->clk = 0;
    d->eval();
    d->clk = 1;
    d->eval();
    return d->uo_out << 16 | d->uio_oe << 8 | d->uio_out;
}
