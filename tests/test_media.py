import subprocess
import sys
import unittest

from app import media


class MediaRunTests(unittest.TestCase):
    def test_run_honors_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            media._run([sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.2)


if __name__ == "__main__":
    unittest.main()
