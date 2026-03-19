"""Experiment business logic service."""

from __future__ import annotations

import argparse
import logging
import time
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pyvisa

from wba_tester.drivers.mdo3034 import MDO3034
from wba_tester.drivers.sdg2122x import SDG2122X

LOGGER = logging.getLogger(__name__)

DEFAULT_CONFIG_PATH = Path("experiment.toml")


@dataclass(frozen=True)
class ChannelConfig:
    name: str = ""
    scale_v_div: float = 0.05
    offset_v: float = 0.0


DEFAULT_CHANNELS: dict[int, ChannelConfig] = {
    1: ChannelConfig("CH1", 0.05, 0.0),
    2: ChannelConfig("CH2", 0.05, 0.0),
    3: ChannelConfig("CH3", 0.05, 0.0),
    4: ChannelConfig("CH4", 0.05, 0.0),
}


@dataclass(frozen=True)
class ExperimentConfig:
    # hardware
    generator_host: str = "10.103.40.93"
    scope_host: str = "10.103.40.94"
    # signal
    frequency_hz: float = 200.0
    base_vrms: float = 0.018
    peak_vrms: float = 0.04
    dc_offset_v: float = 0.1
    # ramp
    hold_s: float = 3.0
    ramp_s: float = 3.0
    ramp_steps: int = 60
    # scope
    sample_rate: int = 300_000
    record_length: int = 6_000_000
    usb_path: str = "E:/ramp_experiment.csv"
    # channels (not in __init__ default — set via factory)
    channels: dict[int, ChannelConfig] = None  # type: ignore[assignment]
    # timing
    stabilization_s: float = 1.0
    pre_experiment_s: float = 1.0
    acquisition_timeout_s: float = 60.0
    save_timeout_s: float = 120.0
    transfer_timeout_s: float = 600.0
    # visa
    visa_timeout_s: float = 10.0
    visa_retry_attempts: int = 3
    # output
    data_dir: Path = Path("data")

    def __post_init__(self) -> None:
        if self.channels is None:
            object.__setattr__(self, "channels", dict(DEFAULT_CHANNELS))

    def validate(self) -> None:
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be > 0")
        if self.record_length <= 0:
            raise ValueError("record_length must be > 0")
        if self.ramp_steps < 2:
            raise ValueError("ramp_steps must be >= 2")
        if self.base_vrms <= 0 or self.peak_vrms <= 0:
            raise ValueError("base_vrms and peak_vrms must be > 0")


# -- TOML loading ------------------------------------------------------------

# Maps (section, key) in the TOML file to ExperimentConfig field names.
_TOML_FIELD_MAP: dict[tuple[str, str], str] = {
    ("hardware", "generator_host"): "generator_host",
    ("hardware", "scope_host"): "scope_host",
    ("signal", "frequency_hz"): "frequency_hz",
    ("signal", "base_vrms"): "base_vrms",
    ("signal", "peak_vrms"): "peak_vrms",
    ("signal", "dc_offset_v"): "dc_offset_v",
    ("ramp", "hold_s"): "hold_s",
    ("ramp", "ramp_s"): "ramp_s",
    ("ramp", "ramp_steps"): "ramp_steps",
    ("scope", "sample_rate"): "sample_rate",
    ("scope", "record_length"): "record_length",
    ("scope", "usb_path"): "usb_path",
    ("timing", "stabilization_s"): "stabilization_s",
    ("timing", "pre_experiment_s"): "pre_experiment_s",
    ("timing", "acquisition_timeout_s"): "acquisition_timeout_s",
    ("timing", "save_timeout_s"): "save_timeout_s",
    ("timing", "transfer_timeout_s"): "transfer_timeout_s",
    ("visa", "timeout_s"): "visa_timeout_s",
    ("visa", "retry_attempts"): "visa_retry_attempts",
    ("output", "data_dir"): "data_dir",
}


def _load_toml(path: Path) -> dict[str, Any]:
    """Read a TOML config file and flatten it into ExperimentConfig kwargs."""
    with open(path, "rb") as f:
        raw = tomllib.load(f)

    kwargs: dict[str, Any] = {}
    for (section, key), field in _TOML_FIELD_MAP.items():
        if section in raw and key in raw[section]:
            value = raw[section][key]
            if field == "data_dir":
                value = Path(value)
            kwargs[field] = value

    # Parse [channels.ch1] … [channels.ch4]
    if "channels" in raw:
        channels = dict(DEFAULT_CHANNELS)
        for ch_num in (1, 2, 3, 4):
            ch_key = f"ch{ch_num}"
            if ch_key in raw["channels"]:
                ch_raw = raw["channels"][ch_key]
                channels[ch_num] = ChannelConfig(
                    name=ch_raw.get("name", DEFAULT_CHANNELS[ch_num].name),
                    scale_v_div=ch_raw.get("scale_v_div", DEFAULT_CHANNELS[ch_num].scale_v_div),
                    offset_v=ch_raw.get("offset_v", DEFAULT_CHANNELS[ch_num].offset_v),
                )
        kwargs["channels"] = channels

    return kwargs


def load_config(config_path: Path | None = None) -> ExperimentConfig:
    """Build an ExperimentConfig from the TOML file (or defaults)."""
    path = config_path or DEFAULT_CONFIG_PATH
    kwargs: dict[str, Any] = {}
    if path.exists():
        LOGGER.info("Loading config from %s", path)
        kwargs = _load_toml(path)
    elif config_path is not None:
        raise FileNotFoundError(f"Config file not found: {config_path}")

    cfg = ExperimentConfig(**kwargs)
    cfg.validate()
    return cfg


# -- CLI integration ----------------------------------------------------------


def add_experiment_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "-c",
        "--config",
        type=Path,
        default=None,
        help=f"Path to experiment TOML config (default: {DEFAULT_CONFIG_PATH})",
    )


def config_from_args(args: argparse.Namespace) -> ExperimentConfig:
    return load_config(config_path=args.config)


def _ramp_channel(gen: SDG2122X, ch: int, cfg: ExperimentConfig) -> None:
    LOGGER.info(
        "CH%d ramp up %.0f -> %.0f mVrms over %.1f s",
        ch,
        cfg.base_vrms * 1e3,
        cfg.peak_vrms * 1e3,
        cfg.ramp_s,
    )
    gen.ramp_amplitude_vrms(ch, cfg.base_vrms, cfg.peak_vrms, cfg.ramp_s, steps=cfg.ramp_steps)
    LOGGER.info("CH%d hold %.0f mVrms for %.1f s", ch, cfg.peak_vrms * 1e3, cfg.hold_s)
    time.sleep(cfg.hold_s)
    LOGGER.info(
        "CH%d ramp down %.0f -> %.0f mVrms over %.1f s",
        ch,
        cfg.peak_vrms * 1e3,
        cfg.base_vrms * 1e3,
        cfg.ramp_s,
    )
    gen.ramp_amplitude_vrms(ch, cfg.peak_vrms, cfg.base_vrms, cfg.ramp_s, steps=cfg.ramp_steps)


def run_experiment(cfg: ExperimentConfig) -> Path:
    cfg.data_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    local_csv = cfg.data_dir / f"recording_{timestamp}.csv"
    scope_usb_written = False
    local_csv_written = False

    try:
        with (
            SDG2122X(
                cfg.generator_host,
                timeout=cfg.visa_timeout_s,
                retry_attempts=cfg.visa_retry_attempts,
            ) as gen,
            MDO3034(
                cfg.scope_host,
                timeout=cfg.visa_timeout_s,
                retry_attempts=cfg.visa_retry_attempts,
            ) as scope,
        ):
            LOGGER.info("Generator: %s", gen.idn())
            LOGGER.info("Scope: %s", scope.idn())

            for ch in (1, 2):
                gen.configure(
                    ch,
                    wvtype="SINE",
                    frequency=cfg.frequency_hz,
                    vrms=cfg.base_vrms,
                    offset=cfg.dc_offset_v,
                )
                gen.set_amplitude_unit_vrms(ch)
                gen.output_on(ch)
                LOGGER.info(
                    "CH%d setup: %.0f Hz %.0f mVrms offset %.0f mV",
                    ch,
                    cfg.frequency_hz,
                    cfg.base_vrms * 1e3,
                    cfg.dc_offset_v * 1e3,
                )

            scope.setup_horizontal(cfg.sample_rate, cfg.record_length)
            for ch_num, ch_cfg in cfg.channels.items():
                scope.setup_channel(
                    ch_num, scale_v_div=ch_cfg.scale_v_div, offset_v=ch_cfg.offset_v
                )
            LOGGER.info(
                "Scope setup: %.0f kS/s, %.2f s window",
                cfg.sample_rate / 1e3,
                cfg.record_length / cfg.sample_rate,
            )

            LOGGER.info("Waiting %.1f s for signal stabilization", cfg.stabilization_s)
            time.sleep(cfg.stabilization_s)

            scope.start_single_acquisition()
            LOGGER.info("Single-shot acquisition started")

            LOGGER.info("Pre-experiment buffer: %.1f s", cfg.pre_experiment_s)
            time.sleep(cfg.pre_experiment_s)

            for ch in (1, 2):
                _ramp_channel(gen, ch, cfg)

            LOGGER.info("Waiting for acquisition completion")
            scope.wait_for_acquisition(timeout=cfg.acquisition_timeout_s)
            LOGGER.info("Acquisition complete")

            LOGGER.info("Saving waveforms to scope USB: %s", cfg.usb_path)
            scope.save_all_waveforms_to_file(cfg.usb_path, timeout=cfg.save_timeout_s)
            scope_usb_written = True

            LOGGER.info("Transferring scope file to %s", local_csv)
            scope.transfer_file(cfg.usb_path, str(local_csv), timeout=cfg.transfer_timeout_s)
            local_csv_written = True

            LOGGER.info("Deleting scope USB file %s", cfg.usb_path)
            scope.delete_file(cfg.usb_path)
            scope_usb_written = False
    finally:
        if scope_usb_written:
            try:
                with MDO3034(
                    cfg.scope_host,
                    timeout=cfg.visa_timeout_s,
                    retry_attempts=cfg.visa_retry_attempts,
                ) as cleanup_scope:
                    cleanup_scope.delete_file(cfg.usb_path)
            except (pyvisa.errors.VisaIOError, RuntimeError, OSError, ValueError) as exc:
                LOGGER.warning("Scope cleanup failed for %s: %s", cfg.usb_path, exc)

    if not local_csv_written:
        raise RuntimeError("CSV transfer failed; no local file available")

    LOGGER.info("Recording saved: %s", local_csv)
    return local_csv
