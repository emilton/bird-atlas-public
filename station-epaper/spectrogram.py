"""One-bit call plots calculated at the target panel's pixel resolution."""
import wave

import numpy as np
from PIL import Image


SECONDS = 2
MAX_HZ = 8000
WINDOW_SECONDS = 0.032
MAX_CELLS = round(MAX_HZ * WINDOW_SECONDS)  # 256 FFT bins below 8 kHz.


def from_pcm(samples, rate, *, size):
    """Map normalized mono samples to two seconds across and 0–8 kHz bottom to top."""
    if (not isinstance(size, (tuple, list)) or len(size) != 2
            or any(type(n) is not int or not 1 <= n <= MAX_CELLS for n in size)):
        raise ValueError(f"Expected (width, height) with integer dimensions from 1 to {MAX_CELLS}")
    width, height = size
    count = SECONDS * rate
    window = max(32, round(WINDOW_SECONDS * rate))
    sample = np.zeros(count + window, dtype=np.float32)
    used = min(len(samples), count)
    sample[window // 2:window // 2 + used] = samples[:used]
    # Keep at least 128 overlapping Hann windows across the two seconds.
    # At the native 112-pixel width this gives two windows per column.
    per_column = (128 + width - 1) // width
    total = width * per_column
    centers = ((np.arange(total) + 0.5) * count / total).astype(int)
    windows = np.lib.stride_tricks.sliding_window_view(sample, window)
    taper = np.hanning(window).astype(np.float32)
    gain = 2 / taper.sum()
    magnitudes = np.empty((total, window // 2 + 1), dtype=np.float32)
    # Limit temporary FFT buffers to 16 windows regardless of panel width.
    for start in range(0, total, 16):
        batch = slice(start, start + 16)
        block = windows[centers[batch]]
        block -= block.mean(axis=1, keepdims=True)
        block *= taper
        magnitudes[batch] = np.abs(np.fft.rfft(block, axis=1)) * gain

    # Reduce both the time windows and the frequency bins for each output cell.
    columns = magnitudes.reshape(width, per_column, -1)
    frequencies = np.fft.rfftfreq(window, 1 / rate)
    band_edges = np.searchsorted(frequencies, np.linspace(0, MAX_HZ, height + 1))
    bands = np.zeros((height, width))
    for band, (lo, hi) in enumerate(zip(band_edges, band_edges[1:])):
        if hi > lo:
            bands[height - 1 - band] = columns[:, :, lo:hi].max(axis=(1, 2))
    db = 20 * np.log10(np.maximum(bands, 1e-8))
    # One white pixel marks a prominent component. A fixed floor keeps silence dark.
    cutoff = max(-72, db.max() - 22, np.median(db) + 10)
    return Image.fromarray(db > cutoff)


def read_window(wav, start, count):
    wav.setpos(start)
    raw = wav.readframes(count)
    channels = wav.getnchannels()
    if not count or len(raw) != count * channels * 2:
        raise EOFError("The recording is still being written")
    return np.frombuffer(raw, dtype="<i2").reshape(-1, channels).mean(axis=1, dtype=np.float32)


def from_wav(path, call_offset=None, *, size):
    """Read two seconds around the reported call, or the midpoint for an undated clip."""
    with wave.open(str(path)) as wav:
        if wav.getsampwidth() != 2 or wav.getcomptype() != "NONE":
            raise ValueError("The station spectrogram expects 16-bit PCM WAV audio")
        rate = wav.getframerate()
        frames = wav.getnframes()
        requested = min(frames, SECONDS * rate)
        center = frames // 2 if call_offset is None else round(call_offset * rate)
        start = min(frames - requested, max(0, center - requested // 2))
        pcm = read_window(wav, start, requested)
        # A coarse detection timestamp can land in the export's silent padding.
        # Check adjacent windows in this same clip before calculating its single FFT tile.
        if call_offset is not None and np.max(np.abs(pcm)) < 32:
            seen = {start}
            for delta in (2, -2, 4, -4, 6, -6):
                nearby = min(frames - requested, max(0, start + delta * rate))
                if nearby in seen:
                    continue
                seen.add(nearby)
                candidate = read_window(wav, nearby, requested)
                if np.max(np.abs(candidate)) >= 32:
                    pcm = candidate
                    break
    return from_pcm(pcm / 32768, rate, size=size)
