"""Convert two independent, passing peer experiments into portable pin vectors."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_protocols
from tools.rig import Rig


class Trace(Rig):
    def raw(self, ui, rst_n=1):
        super().raw(ui, rst_n)
        # 48-bit hex record. Reset bit, UI and UIO in, then three output buses.
        vectors.append(f"{rst_n:02x}{ui:02x}{self.pins:02x}{self.status:02x}{self.oe:02x}{self.out:02x}")


if __name__ == "__main__":
    vectors = []
    with patch.object(test_protocols, "Rig", Trace):
        suite = unittest.TestSuite(test_protocols.ProtocolTest(name) for name in [
            "test_four_lanes_one_start",
            "test_bridge_with_full_trace_fifo",
        ])
        if not unittest.TextTestRunner().run(suite).wasSuccessful():
            sys.exit(1)
    Path("build/pins.hex").write_text("\n".join(vectors)+"\n")
    print(f"Recorded {len(vectors):,} clocks")
