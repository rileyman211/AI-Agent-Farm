import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CommanderUiPresetTests(unittest.TestCase):
    def test_three_money_making_prompt_presets_are_wired(self):
        text = (ROOT / 'frontend' / 'app.js').read_text(encoding='utf-8')
        self.assertIn('const commanderPresets={', text)
        self.assertIn('PASSIVE INCOME COMMANDER', text)
        self.assertIn('DIGITAL PRODUCT FACTORY', text)
        self.assertIn('TRAFFIC + AFFILIATE FLYWHEEL', text)
        self.assertIn('commanderPreset.onchange', text)
        self.assertIn('commanderPresets.passive', text)


if __name__ == '__main__':
    unittest.main()
