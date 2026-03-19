"""
Plot a recording .npz file produced by ramp_experiment.py.

Two figures are shown:
  1. Raw waveforms — voltage vs time for the full acquisition.
     Top subplot: CH1 + CH2. Bottom subplot: CH3 + CH4.
  2. AC RMS amplitude over time (per-period RMS, 200 Hz window),
     smoothed over 0.1 s.
"""

from __future__ import annotations

import argparse
import logging
import os
from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlotConfig:
    signal_freq_hz: float = float(os.getenv("SIGLENT_SIGNAL_FREQ_HZ", "200"))
    rms_smooth_s: float = float(os.getenv("SIGLENT_RMS_SMOOTH_S", "0.1"))
    n_display_points: int = int(os.getenv("SIGLENT_PLOT_DISPLAY_POINTS", "50000"))
    data_dir: Path = Path(os.getenv("SIGLENT_DATA_DIR", "data"))

    def validate(self) -> None:
        if self.signal_freq_hz <= 0:
            raise ValueError("signal_freq_hz must be > 0")
        if self.rms_smooth_s <= 0:
            raise ValueError("rms_smooth_s must be > 0")
        if self.n_display_points < 1:
            raise ValueError("n_display_points must be >= 1")


def latest_npz(data_dir: Path) -> Path:
    files = sorted(data_dir.glob("recording_*.npz"))
    if not files:
        raise FileNotFoundError(f"No recording_*.npz files found in {data_dir}/.")
    return files[-1]


def load_data(path: Path) -> dict[str, np.ndarray]:
    with np.load(path) as raw:
        return {k: raw[k] for k in raw.files}


def parse_args() -> tuple[Path, PlotConfig]:
    parser = argparse.ArgumentParser(description="Plot Siglent/Tektronix experiment recordings.")
    parser.add_argument("path", nargs="?", type=Path, help="Path to .npz recording")
    parser.add_argument("--signal-freq-hz", type=float, default=PlotConfig.signal_freq_hz)
    parser.add_argument("--rms-smooth-s", type=float, default=PlotConfig.rms_smooth_s)
    parser.add_argument("--display-points", type=int, default=PlotConfig.n_display_points)
    parser.add_argument("--data-dir", type=Path, default=PlotConfig.data_dir)
    parser.add_argument(
        "--log-level",
        default=os.getenv("SIGLENT_LOG_LEVEL", "INFO"),
        choices=("DEBUG", "INFO", "WARNING", "ERROR"),
    )
    args = parser.parse_args()
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cfg = PlotConfig(
        signal_freq_hz=args.signal_freq_hz,
        rms_smooth_s=args.rms_smooth_s,
        n_display_points=args.display_points,
        data_dir=args.data_dir,
    )
    cfg.validate()
    path = args.path if args.path is not None else latest_npz(cfg.data_dir)
    return path, cfg


def collect_channels(data: dict[str, np.ndarray]) -> dict[int, np.ndarray]:
    channels: dict[int, np.ndarray] = {}
    for ch in (1, 2, 3, 4):
        key = f"ch{ch}"
        if key in data:
            channels[ch] = data[key]
    if not channels:
        raise ValueError("No channel data found in npz file.")
    return channels


def plot_recording(path: Path, cfg: PlotConfig) -> None:
    LOGGER.info("Loading %s", path)
    data = load_data(path)
    t = data["t"]
    if t.ndim != 1 or len(t) < 2:
        raise ValueError("Invalid t axis in npz data.")

    dt = float(t[1] - t[0])
    period_samples = int(round(1.0 / (dt * cfg.signal_freq_hz)))
    if period_samples < 1:
        raise ValueError("Computed period_samples < 1; check sampling and signal freq.")

    colors = {1: "tab:blue", 2: "tab:orange", 3: "tab:green", 4: "tab:red"}
    channels = collect_channels(data)

    fig1, (ax1_top, ax1_bot) = plt.subplots(2, 1, figsize=(14, 8), sharex=True)
    fig1.suptitle(f"{path.stem} — raw waveforms")
    ax1_top.set_title("CH1 & CH2")
    ax1_bot.set_title("CH3 & CH4")
    axes_wfm = {1: ax1_top, 2: ax1_top, 3: ax1_bot, 4: ax1_bot}

    step = max(1, len(t) // cfg.n_display_points)
    for ch, v in channels.items():
        axes_wfm[ch].plot(
            t[::step],
            v[::step] * 1e3,
            color=colors[ch],
            linewidth=0.5,
            alpha=0.8,
            label=f"CH{ch}",
        )

    for ax in (ax1_top, ax1_bot):
        ax.set_ylabel("Voltage (mV)")
        ax.legend()
        ax.grid(True, alpha=0.3)
    ax1_bot.set_xlabel("Time (s)")
    fig1.tight_layout()

    fig2, (ax2_top, ax2_bot) = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    fig2.suptitle(f"{path.stem} — AC RMS amplitude over time")
    ax2_top.set_title("CH1 & CH2")
    ax2_bot.set_title("CH3 & CH4")
    axes_rms = {1: ax2_top, 2: ax2_top, 3: ax2_bot, 4: ax2_bot}

    period_dt = period_samples * dt
    smooth_window = max(1, int(round(cfg.rms_smooth_s / period_dt)))
    kernel = np.ones(smooth_window) / smooth_window

    for ch, v in channels.items():
        n_periods = len(v) // period_samples
        if n_periods == 0:
            continue
        v_trimmed = v[: n_periods * period_samples].reshape(n_periods, period_samples)
        t_centers = t[period_samples // 2 :: period_samples][:n_periods]
        v_ac = v_trimmed - v_trimmed.mean(axis=1, keepdims=True)
        rms = np.sqrt(np.mean(v_ac**2, axis=1)) * 1e3
        rms_smooth = np.convolve(rms, kernel, mode="same")
        axes_rms[ch].plot(t_centers, rms_smooth, color=colors[ch], linewidth=1.0, label=f"CH{ch}")

    for ax in (ax2_top, ax2_bot):
        ax.set_ylabel("AC amplitude (mVrms)")
        ax.legend()
        ax.grid(True, alpha=0.3)
    ax2_bot.set_xlabel("Time (s)")
    fig2.tight_layout()
    plt.show()


def main() -> int:
    path, cfg = parse_args()
    plot_recording(path, cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
