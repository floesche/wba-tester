"""Plotting business logic service."""

from __future__ import annotations

import argparse
import logging
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np

LOGGER = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path("experiment.toml")
DATA_DIR = Path("data")
SIGNAL_FREQ_HZ = 200.0
RMS_SMOOTH_S = 0.1
N_DISPLAY_POINTS = 50_000


@dataclass(frozen=True)
class YLimits:
    y_min: float | None = None
    y_max: float | None = None

    def apply(self, ax: plt.Axes) -> None:
        if self.y_min is not None and self.y_max is not None:
            ax.set_ylim(self.y_min, self.y_max)


@dataclass(frozen=True)
class PlotConfig:
    signal_freq_hz: float = SIGNAL_FREQ_HZ
    rms_smooth_s: float = RMS_SMOOTH_S
    n_display_points: int = N_DISPLAY_POINTS
    data_dir: Path = DATA_DIR
    channel_names: dict[int, str] = field(
        default_factory=lambda: {1: "CH1", 2: "CH2", 3: "CH3", 4: "CH4"}
    )
    raw_top: YLimits = field(default_factory=YLimits)
    raw_bottom: YLimits = field(default_factory=YLimits)
    rms_top: YLimits = field(default_factory=YLimits)
    rms_bottom: YLimits = field(default_factory=YLimits)


def _load_plot_config(path: Path) -> PlotConfig:
    """Load PlotConfig fields from experiment TOML."""
    with open(path, "rb") as f:
        raw = tomllib.load(f)

    kwargs: dict[str, Any] = {}

    # Channel names
    if "channels" in raw:
        names: dict[int, str] = {}
        for ch_num in (1, 2, 3, 4):
            ch_key = f"ch{ch_num}"
            if ch_key in raw["channels"]:
                names[ch_num] = raw["channels"][ch_key].get("name", f"CH{ch_num}")
            else:
                names[ch_num] = f"CH{ch_num}"
        kwargs["channel_names"] = names

    # Signal frequency (shared with experiment)
    if "signal" in raw and "frequency_hz" in raw["signal"]:
        kwargs["signal_freq_hz"] = raw["signal"]["frequency_hz"]

    # Data directory
    if "output" in raw and "data_dir" in raw["output"]:
        kwargs["data_dir"] = Path(raw["output"]["data_dir"])

    # Plot axis limits (per subfigure)
    if "plot" in raw:
        for key in ("raw_top", "raw_bottom", "rms_top", "rms_bottom"):
            if key in raw["plot"]:
                r = raw["plot"][key]
                kwargs[key] = YLimits(y_min=r.get("y_min"), y_max=r.get("y_max"))

    return PlotConfig(**kwargs)


def load_plot_config(config_path: Path | None = None) -> PlotConfig:
    """Build a PlotConfig from the TOML file (or defaults)."""
    path = config_path or DEFAULT_CONFIG_PATH
    if path.exists():
        LOGGER.info("Loading plot config from %s", path)
        return _load_plot_config(path)
    elif config_path is not None:
        raise FileNotFoundError(f"Config file not found: {config_path}")
    return PlotConfig()


def add_plot_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "path", nargs="?", type=Path, help="Path to .csv recording (default: latest in data/)"
    )
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=None,
        help=f"Path to experiment TOML config (default: {DEFAULT_CONFIG_PATH})",
    )


def latest_recording(data_dir: Path = DATA_DIR) -> Path:
    files = sorted(data_dir.glob("recording_*.csv"))
    if not files:
        raise FileNotFoundError(f"No recording_*.csv files found in {data_dir}/.")
    return files[-1]


def resolve_path_and_config(args: argparse.Namespace) -> tuple[Path, PlotConfig]:
    cfg = load_plot_config(config_path=args.config)
    path = args.path if args.path is not None else latest_recording(cfg.data_dir)
    return path, cfg


def _load_data(path: Path) -> dict[str, np.ndarray]:
    from wba_tester.drivers.mdo3034 import parse_scope_csv_file

    return parse_scope_csv_file(path)


def _collect_channels(data: dict[str, np.ndarray]) -> dict[int, np.ndarray]:
    channels: dict[int, np.ndarray] = {}
    for ch in (1, 2, 3, 4):
        key = f"CH{ch}"
        if key in data:
            channels[ch] = data[key]
    if not channels:
        raise ValueError("No channel data found in file.")
    return channels


def plot_recording(path: Path, cfg: PlotConfig | None = None) -> None:
    cfg = cfg or PlotConfig()
    names = cfg.channel_names
    LOGGER.info("Loading %s", path)
    data = _load_data(path)
    t = data["t"]
    if t.ndim != 1 or len(t) < 2:
        raise ValueError("Invalid t axis in npz data.")

    dt = float(t[1] - t[0])
    period_samples = int(round(1.0 / (dt * cfg.signal_freq_hz)))
    if period_samples < 1:
        raise ValueError("Computed period_samples < 1; check sampling and signal freq.")

    colors = {1: "tab:blue", 2: "tab:orange", 3: "tab:green", 4: "tab:red"}
    channels = _collect_channels(data)

    fig1, (ax1_top, ax1_bot) = plt.subplots(2, 1, figsize=(14, 8), sharex=True)
    fig1.suptitle(f"{path.stem} — raw waveforms")
    ax1_top.set_title(f"{names.get(1, 'CH1')} & {names.get(2, 'CH2')}")
    ax1_bot.set_title(f"{names.get(3, 'CH3')} & {names.get(4, 'CH4')}")
    axes_wfm = {1: ax1_top, 2: ax1_top, 3: ax1_bot, 4: ax1_bot}

    step = max(1, len(t) // cfg.n_display_points)
    for ch, v in channels.items():
        axes_wfm[ch].plot(
            t[::step],
            v[::step] * 1e3,
            color=colors[ch],
            linewidth=0.5,
            alpha=0.8,
            label=names.get(ch, f"CH{ch}"),
        )

    for ax in (ax1_top, ax1_bot):
        ax.set_ylabel("Voltage (mV)")
        ax.legend()
        ax.grid(True, alpha=0.3)
    cfg.raw_top.apply(ax1_top)
    cfg.raw_bottom.apply(ax1_bot)
    ax1_bot.set_xlabel("Time (s)")
    fig1.tight_layout()

    fig2, (ax2_top, ax2_bot) = plt.subplots(2, 1, figsize=(12, 7), sharex=True)
    fig2.suptitle(f"{path.stem} — AC RMS amplitude over time")
    ax2_top.set_title(f"{names.get(1, 'CH1')} & {names.get(2, 'CH2')}")
    ax2_bot.set_title(f"{names.get(3, 'CH3')} & {names.get(4, 'CH4')}")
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
        axes_rms[ch].plot(
            t_centers, rms_smooth, color=colors[ch], linewidth=1.0, label=names.get(ch, f"CH{ch}")
        )

    for ax in (ax2_top, ax2_bot):
        ax.set_ylabel("AC amplitude (mVrms)")
        ax.legend()
        ax.grid(True, alpha=0.3)
    cfg.rms_top.apply(ax2_top)
    cfg.rms_bottom.apply(ax2_bot)
    ax2_bot.set_xlabel("Time (s)")
    fig2.tight_layout()
    plt.show()
