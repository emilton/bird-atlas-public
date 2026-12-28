"""Check native time and frequency resolution with known, synthetic calls."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import wave

import numpy as np

from spectrogram import from_pcm, from_wav


RATE = 16000
EPAPER = (112, 48)


def tone(hz, start, stop):
    t = np.arange(2 * RATE) / RATE
    return np.sin(2 * np.pi * hz * t) * ((t >= start) & (t < stop))


class SpectrogramTest(unittest.TestCase):
    def test_axis_order_on_a_32_by_32_reference_grid(self):
        samples = tone(1125, .25, .75) + tone(7125, 1.25, 1.75)
        # Reference pixels from the original 32-square renderer, including
        # the extra column at either side from overlapping Hann windows.
        expected = np.zeros((32, 32), dtype=bool)
        expected[27, 3:13] = True
        expected[3, 19:29] = True
        np.testing.assert_array_equal(np.asarray(from_pcm(samples, RATE, size=(32, 32))), expected)

    def test_epaper_distinguishes_pitches_within_one_250_hz_band(self):
        samples = tone(1093.75, .25, .75) + tone(1218.75, 1.25, 1.75)
        image = from_pcm(samples, RATE, size=EPAPER)
        self.assertEqual((image.size, image.mode), (EPAPER, "1"))
        pixels = np.asarray(image)
        np.testing.assert_array_equal(np.flatnonzero(pixels[:, 28]), [41])
        np.testing.assert_array_equal(np.flatnonzero(pixels[:, 84]), [40])
        self.assertFalse(pixels[:, 56].any())

    def test_epaper_resolves_a_shift_within_32_milliseconds(self):
        # Two 10 ms chirps 31.25 ms apart, both inside the same 62.5 ms interval.
        for start, expected in ((1.01, [56, 57]), (1.04125, [58, 59])):
            burst = tone(1093.75, start, start + .01)
            np.testing.assert_array_equal(np.flatnonzero(np.asarray(from_pcm(burst, RATE, size=(32, 32)))[27]), [16])
            pixels = np.asarray(from_pcm(burst, RATE, size=EPAPER))
            np.testing.assert_array_equal(np.flatnonzero(pixels[41]), expected)

    def test_wav_offset_and_non_multiple_batch_size(self):
        pcm = (tone(3125, .25, .75) * 16000).astype("<i2")
        size = (113, 47)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "call.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", ""))
                wav.writeframes(np.pad(pcm, (2 * RATE, 0)).tobytes())
            image = from_wav(path, 3, size=size)
        self.assertEqual(image.size, size)
        self.assertIsNotNone(image.getbbox())
        self.assertEqual(image, from_pcm(pcm / 32768, RATE, size=size))

    def test_silence_stays_black_and_invalid_sizes_are_rejected(self):
        for size in ((32, 32), EPAPER, (17, 19), (250, 122)):
            self.assertIsNone(from_pcm([], RATE, size=size).getbbox())
        for size in (None, 32, (32,), (0, 48), (12, -1), (32.0, 32), (True, 5), (1, 257), (5000, 32)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                from_pcm([], RATE, size=size)
