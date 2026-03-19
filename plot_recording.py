"""
Plot a recording .npz file produced by ramp_experiment.py.

Two figures are shown:
  1. Raw waveforms — voltage vs time for the full acquisition.
     Top subplot: CH1 + CH2.  Bottom subplot: CH3 + CH4.
  2. AC RMS amplitude over time (per-period RMS, 200 Hz window).
     Top subplot: CH1 + CH2.  Bottom subplot: CH3 + CH4.

Usage:
    python plot_recording.py recording_20240101_120000.npz
    python plot_recording.py          # uses the most recent .npz in ./data/
"""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

SIGNAL_FREQ = 200  # Hz — signal frequency for per-period RMS


def load(path: Path) -> dict:
    return dict(np.load(path))


def latest_npz() -> Path:
    files = sorted(Path("data").glob("recording_*.npz"))
    if not files:
        raise FileNotFoundError("No recording_*.npz files found in ./data/.")
    return files[-1]


path = Path(sys.argv[1]) if len(sys.argv) > 1 else latest_npz()
print(f"Loading {path}")
data = load(path)

t = data["t"]
dt = t[1] - t[0]
period_samples = int(round(1.0 / (dt * SIGNAL_FREQ)))

colors = {1: "tab:blue", 2: "tab:orange", 3: "tab:green", 4: "tab:red"}

channels: dict[int, np.ndarray] = {}
for ch in (1, 2, 3, 4):
    key = f"ch{ch}"
    if key in data:
        channels[ch] = data[key]

if not channels:
    raise ValueError("No channel data found in npz file.")

# ── Figure 1: raw waveforms ───────────────────────────────────────────────────
fig1, (ax1_top, ax1_bot) = plt.subplots(2, 1, figsize=(14, 8), sharex=True)
fig1.suptitle(f"{path.stem} — raw waveforms")
ax1_top.set_title("CH1 & CH2")
ax1_bot.set_title("CH3 & CH4")

axes_wfm = {1: ax1_top, 2: ax1_top, 3: ax1_bot, 4: ax1_bot}

# Downsample for display — take every Nth point to keep plots responsive
N_DISPLAY = 50_000
step = max(1, len(t) // N_DISPLAY)

for ch, v in channels.items():
    ax = axes_wfm[ch]
    ax.plot(t[::step], v[::step] * 1e3, color=colors[ch],
            linewidth=0.5, alpha=0.8, label=f"CH{ch}")

for ax in (ax1_top, ax1_bot):
    ax.set_ylabel("Voltage (mV)")
    ax.legend()
    ax.grid(True, alpha=0.3)
ax1_bot.set_xlabel("Time (s)")
fig1.tight_layout()

# ── Figure 2: RMS amplitude over experiment time ──────────────────────────────
fig2, (ax2_top, ax2_bot) = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
fig2.suptitle(f"{path.stem} — AC RMS amplitude over time")
ax2_top.set_title("CH1 & CH2")
ax2_bot.set_title("CH3 & CH4")

axes_rms = {1: ax2_top, 2: ax2_top, 3: ax2_bot, 4: ax2_bot}

for ch, v in channels.items():
    n_periods = len(v) // period_samples
    v_trimmed = v[: n_periods * period_samples].reshape(n_periods, period_samples)
    t_centers = t[period_samples // 2 :: period_samples][:n_periods]
    # AC RMS: subtract per-period mean to remove DC offset
    v_ac = v_trimmed - v_trimmed.mean(axis=1, keepdims=True)
    rms = np.sqrt(np.mean(v_ac ** 2, axis=1)) * 1e3  # mVrms

    # Smooth with a uniform moving-average over 0.1 s
    period_dt = period_samples * dt
    window = max(1, int(round(0.1 / period_dt)))
    kernel = np.ones(window) / window
    rms_smooth = np.convolve(rms, kernel, mode="same")

    axes_rms[ch].plot(t_centers, rms_smooth, color=colors[ch], linewidth=1.0,
                      label=f"CH{ch}")

for ax in (ax2_top, ax2_bot):
    ax.set_ylabel("AC amplitude (mVrms)")
    ax.legend()
    ax.grid(True, alpha=0.3)
ax2_bot.set_xlabel("Time (s)")
fig2.tight_layout()

plt.show()
