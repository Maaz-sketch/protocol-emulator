"""Check that VPWR and VGND reach everything, including the SRAMs.

The SRAM's LEF blocks a band of Metal4 where its layout has no metal, which
makes the power check report false shorts. This step removes that block from
an in-memory copy of the design, runs the check, and saves nothing.
"""
import os

from librelane.state import DesignFormat
from librelane.steps import Step

SCRIPT = """
import odb
from openroad import Tech, Design

design = Design(Tech())
design.readDb({path!r})
removed = 0
for lib in design.getTech().getDB().getLibs():
    for master in lib.getMasters():
        if not master.getName().startswith("RM_IHPSG13_"):
            continue
        for box in list(master.getObstructions()):
            if box.getTechLayer().getName() == "Metal4":
                odb.dbBox.destroy(box)
                removed += 1
print("Ignored", removed, "SRAM Metal4 blockage shapes for this check")
if removed == 0:
    raise RuntimeError("No SRAM blockage found: check did not run as intended")
for net in ("VPWR", "VGND"):
    design.evalTcl("check_power_grid -net " + net)
    print("POWER CHECK PASSED:", net)
"""


@Step.factory.register()
class CheckSramPower(Step):
    id = "Project.CheckSramPower"
    name = "Check power reaches the SRAMs"
    inputs = [DesignFormat.ODB]
    outputs = []

    def run(self, state_in, **kwargs):
        script = os.path.join(self.step_dir, "check_sram_power.py")
        with open(script, "w") as f:
            f.write(SCRIPT.format(path=str(state_in[DesignFormat.ODB])))
        self.run_subprocess(["openroad", "-exit", "-no_splash", "-python", script])
        return {}, {}
