import subprocess
import sys
import unittest

from app import media


class MediaRunTests(unittest.TestCase):
    def test_run_honors_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            media._run([sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.2)


class EncoderSelectionTests(unittest.TestCase):
    def test_auto_prefers_usable_hardware(self):
        order = media.encoder_order("auto", ["h264_amf", "h264_nvenc", "libx264"])
        self.assertEqual(order, ["h264_nvenc", "h264_amf", "libx264"])

    def test_explicit_encoder_falls_back_to_cpu(self):
        self.assertEqual(media.encoder_order("qsv", ["h264_qsv", "libx264"]), ["h264_qsv", "libx264"])
        self.assertEqual(media.encoder_order("qsv", ["libx264"]), ["libx264"])
        self.assertEqual(media.encoder_order("cpu", ["h264_nvenc", "libx264"]), ["libx264"])

    def test_nvenc_args_use_preset_and_cq(self):
        args = media._burn_video_args("h264_nvenc", {"preset": "veryfast", "crf": 23})
        self.assertIn("h264_nvenc", args)
        self.assertIn("p2", args)
        self.assertIn("-cq", args)

    def test_burn_style_scales_to_the_preview_reference(self):
        style = media.build_style(
            {"size": 22, "outline": 2, "margin_v": 36, "shadow": 0},
            media.STYLE_SRT_SCALE,
        )
        self.assertIn("FontSize=8.800", style)
        self.assertIn("Outline=0.800", style)
        self.assertIn("MarginV=14.400", style)


if __name__ == "__main__":
    unittest.main()
