import unittest

from app import subtitles


class SubtitleFormatTests(unittest.TestCase):
    def test_bilingual_srt_uses_real_line_break(self):
        out = subtitles.to_srt(
            [{"start": 1, "end": 2, "text": "Hello", "text2": "Translation"}],
            bilingual=True,
        )
        self.assertNotIn("\\N", out)
        self.assertIn("Hello\nTranslation", out)

    def test_parse_ass_with_tags_and_line_break(self):
        ass = """[Script Info]
ScriptType: v4.00+

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.00,0:00:03.50,Default,,0,0,0,,{\\i1}Hello, world{\\i0}\\NSecond line
Dialogue: 0,0:00:04.00,0:00:05.00,Default,,0,0,0,,Plain text
"""
        cues = subtitles.parse_subtitle(ass)
        self.assertEqual(len(cues), 2)
        self.assertAlmostEqual(cues[0]["start"], 1.0)
        self.assertAlmostEqual(cues[0]["end"], 3.5)
        self.assertEqual(cues[0]["text"], "Hello, world")
        self.assertEqual(cues[0]["text2"], "Second line")
        self.assertEqual(cues[1]["text"], "Plain text")

    def test_ass_export_round_trip(self):
        cues = [{"start": 1, "end": 2, "text": "示例"}]
        ass = subtitles.to_ass(cues, {"font": "Microsoft YaHei", "size": 22})
        parsed = subtitles.parse_subtitle(ass)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["text"], "示例")
        self.assertAlmostEqual(parsed[0]["start"], 1.0)
        self.assertAlmostEqual(parsed[0]["end"], 2.0)


if __name__ == "__main__":
    unittest.main()
