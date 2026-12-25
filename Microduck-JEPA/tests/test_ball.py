"""In-memory RGB scenes for experiment 02. No camera or network."""
import json
import sys
import unittest
from pathlib import Path

if __name__ == '__main__' and not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from board.ball import BallDetector, _components


Y, X = np.mgrid[:128, :128] + .5
BLUE = (25, 76, 232)
RED = (226, 45, 24)


def scene(*balls):
    rgb = np.full((128, 128, 3), (112, 100, 80), dtype=np.uint8)
    for x, y, radius, color in balls:
        rgb[(X-x)**2 + (Y-y)**2 <= radius**2] = color
    return rgb


class BallTests(unittest.TestCase):
    def setUp(self):
        self.d = BallDetector()

    def test_runs_merge_diagonals_and_keep_separate_components(self):
        mask = np.zeros((12, 15), dtype=bool)
        mask[0:2, 1:3] = mask[0:2, 6:8] = True
        mask[2, 3:6] = mask[2:4, 12:15] = True
        self.assertEqual(sorted(_components(mask)), [[1, 0, 8, 3, 11], [12, 2, 15, 4, 6]])

    def test_manual_selection_only_and_bad_click_clears_previous(self):
        rgb = scene((42, 53, 8, BLUE))
        self.assertIsNone(self.d.detect(rgb))
        self.assertIsNotNone(self.d.detect(rgb, (43, 54)))
        for seed in [(-1, 50), (40, 128), [18, 18], [43.5, 53.5], [], (True, False)]:
            self.assertIsNone(self.d.detect(rgb, seed))
            self.assertIsNone(self.d.detect(rgb))
        with self.assertRaises(ValueError):
            self.d.detect(rgb[:, :, 0], (42, 53))

    def test_rgb_white_and_sizes(self):
        for color in [RED, (20, 221, 82), BLUE, (241, 237, 219)]:
            for radius in [3.5, 6, 12, 18]:
                with self.subTest(color=color, radius=radius):
                    out = self.d.detect(scene((45.5, 42, radius, color)), [45, 42])
                    self.assertIsNotNone(out)
                    json.dumps(out, allow_nan=False)
                    self.assertEqual(out['color'], list(color))
                    self.assertLessEqual(abs(out['x']-45.5), .5)
                    self.assertLessEqual(abs(out['y']-42), .5)
                    self.assertLessEqual(abs(out['radius']-radius), 1)
                    self.assertTrue(0 < out['confidence'] <= 1)

    def test_shadow_highlight_noise_and_distractor(self):
        rng = np.random.default_rng(30)
        for i, x in enumerate([30, 44, 57, 72, 85]):
            rgb = scene((x, 50, 11, BLUE), (100, 75, 12, RED)).astype(float)
            rgb[(X-x+4)**2+(Y-46)**2 < 8] = 250
            rgb *= (1 - i*.08) * (.78 + X/400)[:, :, None]
            rgb += rng.normal(0, 4, rgb.shape)
            out = self.d.detect(np.clip(rgb, 0, 255).astype(np.uint8), (x, 50) if not i else None)
            self.assertIsNotNone(out)
            self.assertLess(abs(out['x']-x), 1)
            self.assertLess(abs(out['y']-50), 1)

    def test_loss_reacquisition_and_ambiguity(self):
        target = scene((30, 40, 7, RED))
        self.assertIsNotNone(self.d.detect(target, (30, 40)))
        self.assertIsNone(self.d.detect(scene((96, 96, 7, RED))))
        self.assertIsNotNone(self.d.detect(scene((40, 40, 7, RED))))
        self.assertIsNone(self.d.detect(scene((30, 40, 7, RED), (50, 40, 7, RED))))
        self.assertIsNone(self.d.detect(scene((43, 40, 15, RED))))
        for _ in range(5):
            self.assertIsNone(self.d.detect(scene()))
        self.assertIsNone(self.d.detect(target))
        self.assertIsNotNone(self.d.detect(target, (30, 40)))
        self.d.reset()
        self.assertIsNone(self.d.detect(target))

    def test_reject_plain_table_rectangles_and_partial_ball(self):
        rgb = scene()
        rgb[10:30, 10:30] = RED
        rgb[50:54, 10:80] = BLUE
        self.assertIsNone(self.d.detect(rgb, (20, 20)))
        self.assertIsNone(self.d.detect(rgb, (20, 52)))
        self.assertIsNone(self.d.detect(scene((0, 45, 10, BLUE)), (1, 45)))
        self.assertIsNone(self.d.detect(np.full_like(rgb, 250), (22, 52)))


if __name__ == '__main__':
    unittest.main()
