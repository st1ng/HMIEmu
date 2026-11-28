"""The MOST interface chip stand-in of the MINI digital cluster (hmiemu/ports/inic_minidig.py): what the unit's NetServices sends (messages
as seen on its MediaLB control channel) and what the stand-in answers."""
import os
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
MODEL = os.path.join(os.path.dirname(HERE), 'hmiemu', 'ports', 'inic_minidig.py')


def load():
    ns = {'__file__': MODEL}
    exec(open(MODEL).read(), ns)
    return ns


def decode(m):
    """(FktID, OpType, data) of an ICM message (FPH 14) or an MCM message"""
    b = bytes(m); body = b[3 + b[2]:]
    return (body[0] << 4) | (body[1] >> 4), body[1] & 15, bytes(body[4:])


class SyncAndStartUp(unittest.TestCase):
    def setUp(self): self.m = load()

    def test_first_command_is_answered_with_its_own_code(self):
        out = self.m['sent'](1, bytes.fromhex('00030218c0'), 1)
        self.assertIn((0, bytes.fromhex('0003021ac0')), [(c, bytes(x)) for c, x in out])

    def test_semi_protected_set_gets_the_report_and_the_network_up(self):
        out = self.m['sent'](1, bytes.fromhex('00080114300000020102'), 1)       # EHCIState Set [01 02]
        got = [decode(x) for c, x in out if bytes(x)[3] == 0x14]
        ids = [f for f, op, d in got]
        for f in (0x200, 0x503, 0x506, 0x50A, 0x304, 0x306):
            self.assertIn(f, ids)
        self.assertEqual([d for f, op, d in got if f == 0x503][-1], b'\x03')       # NetOn last
        self.assertEqual(self.m['props'][0x300], b'\x02')                           # the live messages may come in now

    def test_reports_come_again_on_the_ticks(self):
        self.m['sent'](1, bytes.fromhex('00080114300000020102'), 1)
        n = 0
        for k in range(1, 40):                                                       # ticks 250 ms apart: a report a second
            if self.m['tick'](250000 * k): n += 1
        self.assertEqual(n, 6)                                                       # the layers take them when they wait for them

    def test_register_poll_is_answered_with_address_and_length(self):
        out = self.m['sent'](1, bytes([0, 0x0B, 1, 0x14, 0xE0, 1, 0, 5, 0x10, 0, 0, 0x4E, 1]), 1)       # Memory Get: address 1000004E, length 1
        mem = [bytes(x) for c, x in out if bytes(x)[3] == 0x14 and bytes(x)[4:6] == bytes([0xE0, 0x0C])]
        self.assertEqual(mem, [bytes([0, 0x0C, 1, 0x14, 0xE0, 0x0C, 0, 6, 0x10, 0, 0, 0x4E, 1, 0])])


if __name__ == '__main__':
    unittest.main()
