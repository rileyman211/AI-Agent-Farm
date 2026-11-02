"""No-network regression for conservative Ollama stage/mission token admission."""
import unittest
from unittest.mock import patch

from engine.provider_context import (
    ProviderContextError, admit_ollama_prompt, admit_ollama_stage_budget,
)
from engine.providers import OllamaProvider


class OllamaStageBudgetTests(unittest.TestCase):
    def setUp(self):
        self.admission = admit_ollama_prompt("x" * 1000, "qwen3:14b", env={
            "OLLAMA_NUM_CTX": "8192", "OLLAMA_NUM_PREDICT": "4096",
            "OLLAMA_CONTEXT_OVERHEAD": "256", "OLLAMA_MIN_OUTPUT_RESERVE": "1024",
        })

    def test_no_host_budget_keeps_existing_admission(self):
        self.assertIs(admit_ollama_stage_budget(self.admission, {}), self.admission)
        self.assertEqual(self.admission["num_predict"], 4096)

    def test_stage_budget_reduces_generation_cap(self):
        result = admit_ollama_stage_budget(self.admission, {"stage_tokens_remaining": 3000})
        self.assertEqual(result["num_predict"], 1744)
        self.assertEqual(result["effective_num_predict"], 1744)
        self.assertTrue(result["output_cap_reduced"])
        self.assertEqual(self.admission["num_predict"], 4096)

    def test_tighter_mission_budget_wins(self):
        result = admit_ollama_stage_budget(self.admission, {
            "stage_tokens_remaining": 9000, "mission_tokens_remaining": 2500})
        self.assertEqual(result["num_predict"], 1244)
        self.assertEqual(result["host_token_budget_remaining"], 2500)

    def test_prompt_or_reserve_exhausts_budget(self):
        for remaining in (0, 1, 1200, 2279):
            with self.subTest(remaining=remaining):
                with self.assertRaisesRegex(ProviderContextError, "CONTEXT_ADMISSION_BLOCKED"):
                    admit_ollama_stage_budget(self.admission, {"stage_tokens_remaining": remaining})

    def test_minimum_output_reserve_boundary(self):
        result = admit_ollama_stage_budget(self.admission, {"stage_tokens_remaining": 2280})
        self.assertEqual(result["num_predict"], 1024)

    def test_invalid_host_budget_fails_closed(self):
        for bad in (-1, True, False, "3000", 3000.0, [], {}):
            with self.subTest(bad=bad):
                with self.assertRaises(ProviderContextError):
                    admit_ollama_stage_budget(self.admission, {"mission_tokens_remaining": bad})

    def test_provider_rejects_before_any_network_call(self):
        with patch("engine.providers.urlopen") as network:
            with self.assertRaisesRegex(ProviderContextError, "CONTEXT_ADMISSION_BLOCKED"):
                OllamaProvider().generate("hello", context={"stage_tokens_remaining": 1})
            network.assert_not_called()


if __name__ == "__main__":
    unittest.main()
