"""The stop and target the desk writes on a hand-opened paper trade from the first locked card on the Active tab."""

import unittest

from futuresfund import book

# The owner's NQV5 (2026-12-23): several inputs say "stop" in their labels before stop_dollars does.
NAMED = '''//@version=5
strategy("Named", overlay=true)
rk_far = input.float(25.0, "Night stop past the band ($)")
stop_dollars = input.int(1000, "Stop ($)")
tp_dollars   = input.int(2000, "Take profit ($)")
'''


def armed(text, instrument="NQ1!", contracts=1, card="NQ1!"):
    held = {"instrument": instrument, "average_price": 27800.0, "contracts": contracts}
    book._arm_levels({"active_strategies": [{"locked": True, "text": text, "instrument": card}], "positions": {"a": held}})
    return held.get("stop"), held.get("take_profit")


class ActiveCardLevelTests(unittest.TestCase):
    def test_the_stop_is_read_by_its_input_name(self):
        self.assertEqual(armed(NAMED), (27750.0, 27900.0))
        self.assertEqual(armed(NAMED, contracts=-2), (27850.0, 27700.0))
        self.assertEqual(armed(NAMED.replace("tp_dollars   = input.int(2000,", "target_mult = input.float(3.0,")), (27750.0, 27950.0))

    def test_the_dollars_of_one_contract_are_not_put_on_another(self):
        self.assertEqual(armed(NAMED, instrument="ES1!"), (None, None))
        self.assertEqual(armed(NAMED, instrument="MNQ1!"), (None, None))

    def test_a_script_without_stop_dollars_is_read_by_its_labels_as_before(self):
        old = 'a = input.float(500, "Take Profit ($)")\nb = input.float(250, "Max Stop ($)")\nc = input.float(20, "Point value")\n'
        self.assertEqual(armed(old), (27787.5, 27825.0))


if __name__ == "__main__":
    unittest.main()
