import json
import unittest
from unittest import mock

import httpx

from bkt_web.services import gemini


def reply(text, status=200):
    if status != 200:
        return httpx.Response(status, json={"error": {"message": "busy"}})
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}}]})


class GeminiServiceTest(unittest.TestCase):
    def client(self, script):
        """script: list of (model, status, text) theo thứ tự lời gọi mong đợi."""
        self.calls = []

        def handler(request):
            model = request.url.path.rsplit("/", 1)[-1].split(":")[0]
            self.calls.append(model)
            assert request.headers["x-goog-api-key"] == "k"
            assert "key" not in request.url.params  # khoá không nằm trên URL/log
            want_model, status, text = script[len(self.calls) - 1]
            assert model == want_model, (model, want_model)
            return reply(text, status)
        return httpx.Client(transport=httpx.MockTransport(handler))

    def test_falls_through_busy_models_in_order(self):
        c = self.client([("a", 503, ""), ("b", 429, ""), ("c", 200, "ok")])
        self.assertEqual(gemini.generate("hi", models=["a", "b", "c"], key="k", client=c), "ok")
        self.assertEqual(self.calls, ["a", "b", "c"])

    def test_retries_5xx_on_same_model_before_moving_on(self):
        c = self.client([("a", 503, ""), ("a", 200, "ok")])
        with mock.patch("time.sleep"):
            self.assertEqual(gemini.generate("hi", models=["a", "b"], key="k", client=c, attempts=2), "ok")

    def test_client_error_stops_immediately(self):
        c = self.client([("a", 400, "")])
        with self.assertRaises(gemini.GeminiError):
            gemini.generate("hi", models=["a", "b"], key="k", client=c)
        self.assertEqual(self.calls, ["a"])

    def test_rounds_repeat_the_whole_chain(self):
        c = self.client([("a", 503, ""), ("b", 503, ""), ("a", 200, "ok")])
        with mock.patch("time.sleep"):
            self.assertEqual(gemini.generate("hi", models=["a", "b"], key="k", client=c, rounds=2), "ok")

    def test_generate_json_parses_fenced_and_moves_on_after_bad_json(self):
        c = self.client([("a", 200, "not json at all"), ("b", 200, '```json\n{"x": 1}\n```')])
        self.assertEqual(gemini.generate_json("hi", models=["a", "b"], key="k", client=c), {"x": 1})

    def test_request_body_carries_config_and_parts(self):
        seen = {}

        def handler(request):
            seen.update(json.loads(request.content))
            return reply("ok")
        c = httpx.Client(transport=httpx.MockTransport(handler))
        gemini.generate([gemini.text("a"), gemini.inline(b"\x00", "image/png")], models=["m"], key="k", client=c,
                        json_mode=True, temperature=0.2, max_tokens=10, thinking_budget=0)
        cfg = seen["generationConfig"]
        self.assertEqual(cfg["responseMimeType"], "application/json")
        self.assertEqual((cfg["temperature"], cfg["maxOutputTokens"], cfg["thinkingConfig"]["thinkingBudget"]), (0.2, 10, 0))
        self.assertEqual(seen["contents"][0]["parts"][1]["inline_data"]["mime_type"], "image/png")

    def test_missing_key_is_a_clear_error(self):
        with mock.patch.object(gemini, "api_key", return_value=""):
            with self.assertRaises(gemini.GeminiError):
                gemini.generate("hi")

    def test_vector_learner_switches_to_gemini_web_on_429(self):
        from bkt_web import chatgpt_web, source_remake, vector_learner
        vector_learner._api_quota_cooldown_until = 0.0
        parts = [{"text": "Pick rig for water"}, {"inline_data": {"mime_type": "image/png", "data": "AA=="}}]
        err_429 = gemini.GeminiError("Gemini lỗi — gemini-3.5-flash: HTTP 429 You exceeded your current quota")
        with mock.patch.object(gemini, "generate_json", side_effect=err_429) as api_mock, \
             mock.patch.object(chatgpt_web, "ask_parts_json", return_value={"asset": "water_drop"}) as web_mock:
            out1 = vector_learner._gemini(parts)
            self.assertEqual(out1, {"asset": "water_drop"})
            self.assertEqual(vector_learner._state["engine"], "gemini_web")
            self.assertEqual(api_mock.call_count, 1)
            self.assertEqual(web_mock.call_count, 1)

            # Lần gọi kế tiếp trong thời gian cooldown 429 chuyển thẳng sang Gemini web, không gọi lại API đang hết quota
            out2 = vector_learner._gemini(parts)
            self.assertEqual(out2, {"asset": "water_drop"})
            self.assertEqual(api_mock.call_count, 1)
            self.assertEqual(web_mock.call_count, 2)

            # source_remake cũng tự chuyển sang Gemini web khi API 429
            out3 = source_remake._gemini(parts)
            self.assertEqual(out3, {"asset": "water_drop"})
            self.assertEqual(web_mock.call_count, 3)
        vector_learner._api_quota_cooldown_until = 0.0


if __name__ == "__main__":
    unittest.main()
