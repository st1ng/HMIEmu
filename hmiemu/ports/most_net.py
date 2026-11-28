"""The MOST network side of an F-series cluster, without a guidance of its own (docs/INTERFACE.md, `bridge idemu --raw-most --most-network`).

A cluster with a HUD terminal (the MINI F5x, the 6WB) does not take terminal calls until its network is up: the network master (FBlock 02) says
the configuration is OK, answers the cluster's questions to the central registry (A01) for the navigation (52/00) and the picture-format request
52/CFF (hmiemu/most_guidance.py plays both for `probe <family> guidance`). This is the same session, but it never draws: the terminal's set-up and
the drawing calls come from a real head unit's software (IDEmu's CarPlay plugin), which the bridge hands over unchanged. Same family settings
(`guidance` section of the controls file: master address, registry)."""
from hmiemu import most_guidance


class NetworkOnly(most_guidance.Session):
    def _start(self, now, why='the cluster asked for the navigation'):
        self.state = 'session'
        return [('session', why + '; the head unit draws (nothing is sent from here)')]

    def stop_calls(self):
        return []
