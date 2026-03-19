"""
Single-shot acquisition experiment.

Generator CH1 and CH2 output a 200 Hz sine, 18 mVrms, 100 mV DC offset.
Ramp sequence (sequential, CH1 then CH2): ramp up 18→40 mVrms (3 s),
hold 40 mVrms (3 s), ramp down 40→18 mVrms (3 s).

The scope records all four channels in a single 20 s acquisition at 300 kS/s.
After the experiment the data is saved to USB on the scope, transferred to the
PC as a CSV file, parsed, and stored locally as a .npz file.
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pyvisa

from wba_tester.drivers.mdo3034 import MDO3034, parse_scope_csv_file
from wba_tester.drivers.sdg2122x import SDG2122X

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExperimentConfig:
    generator_host: str = os.getenv("SIGLENT_GEN_HOST", "10.103.40.93")
    scope_host: str = os.getenv("SIGLENT_SCOPE_HOST", "10.103.40.94")
    frequency_hz: float = float(os.getenv("SIGLENT_FREQ_HZ", "200"))
    base_vrms: float = float(os.getenv("SIGLENT_BASE_VRMS", "0.018"))
    peak_vrms: float = float(os.getenv("SIGLENT_PEAK_VRMS", "0.04"))
    dc_offset_v: float = float(os.getenv("SIGLENT_OFFSET_V", "0.1"))
    hold_s: float = float(os.getenv("SIGLENT_HOLD_S", "3.0"))
    ramp_s: float = float(os.getenv("SIGLENT_RAMP_S", "3.0"))
    ramp_steps: int = int(os.getenv("SIGLENT_RAMP_STEPS", "60"))
    sample_rate: int = int(os.getenv("SIGLENT_SAMPLE_RATE", "300000"))
    record_length: int = int(os.getenv("SIGLENT_RECORD_LENGTH", "6000000"))
    usb_path: str = os.getenv("SIGLENT_SCOPE_USB_PATH", "E:/ramp_experiment.csv")
    stabilization_s: float = float(os.getenv("SIGLENT_STABILIZE_S", "2.0"))
    acquisition_timeout_s: float = float(os.getenv("SIGLENT_ACQ_TIMEOUT_S", "60.0"))
    save_timeout_s: float = float(os.getenv("SIGLENT_SAVE_TIMEOUT_S", "120.0"))
    transfer_timeout_s: float = float(os.getenv("SIGLENT_TRANSFER_TIMEOUT_S", "600.0"))
    visa_timeout_s: float = float(os.getenv("SIGLENT_VISA_TIMEOUT_S", "10.0"))
    visa_retry_attempts: int = int(os.getenv("SIGLENT_VISA_RETRIES", "3"))
    data_dir: Path = Path(os.getenv("SIGLENT_DATA_DIR", "data"))
    keep_csv: bool = False

    def validate(self) -> None:
        if self.sample_rate <= 0:
            raise ValueError("sample_rate must be > 0")
        if self.record_length <= 0:
            raise ValueError("record_length must be > 0")
        if self.ramp_steps < 2:
            raise ValueError("ramp_steps must be >= 2")
        if self.base_vrms <= 0 or self.peak_vrms <= 0:
            raise ValueError("base_vrms and peak_vrms must be > 0")


def parse_args() -> ExperimentConfig:
    parser = argparse.ArgumentParser(description="Run the Siglent/Tektronix ramp experiment.")
    parser.add_argument("--generator-host", default=ExperimentConfig.generator_host)
    parser.add_argument("--scope-host", default=ExperimentConfig.scope_host)
    parser.add_argument("--frequency-hz", type=float, default=ExperimentConfig.frequency_hz)
    parser.add_argument("--base-vrms", type=float, default=ExperimentConfig.base_vrms)
    parser.add_argument("--peak-vrms", type=float, default=ExperimentConfig.peak_vrms)
    parser.add_argument("--dc-offset-v", type=float, default=ExperimentConfig.dc_offset_v)
    parser.add_argument("--hold-s", type=float, default=ExperimentConfig.hold_s)
    parser.add_argument("--ramp-s", type=float, default=ExperimentConfig.ramp_s)
    parser.add_argument("--ramp-steps", type=int, default=ExperimentConfig.ramp_steps)
    parser.add_argument("--sample-rate", type=int, default=ExperimentConfig.sample_rate)
    parser.add_argument("--record-length", type=int, default=ExperimentConfig.record_length)
    parser.add_argument("--usb-path", default=ExperimentConfig.usb_path)
    parser.add_argument("--stabilization-s", type=float, default=ExperimentConfig.stabilization_s)
    parser.add_argument(
        "--acquisition-timeout-s",
        type=float,
        default=ExperimentConfig.acquisition_timeout_s,
    )
    parser.add_argument("--save-timeout-s", type=float, default=ExperimentConfig.save_timeout_s)
    parser.add_argument(
        "--transfer-timeout-s",
        type=float,
        default=ExperimentConfig.transfer_timeout_s,
    )
    parser.add_argument("--visa-timeout-s", type=float, default=ExperimentConfig.visa_timeout_s)
    parser.add_argument(
        "--visa-retry-attempts",
        type=int,
        default=ExperimentConfig.visa_retry_attempts,
    )
    parser.add_argument("--data-dir", type=Path, default=ExperimentConfig.data_dir)
    parser.add_argument("--keep-csv", action="store_true")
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
    cfg = ExperimentConfig(
        generator_host=args.generator_host,
        scope_host=args.scope_host,
        frequency_hz=args.frequency_hz,
        base_vrms=args.base_vrms,
        peak_vrms=args.peak_vrms,
        dc_offset_v=args.dc_offset_v,
        hold_s=args.hold_s,
        ramp_s=args.ramp_s,
        ramp_steps=args.ramp_steps,
        sample_rate=args.sample_rate,
        record_length=args.record_length,
        usb_path=args.usb_path,
        stabilization_s=args.stabilization_s,
        acquisition_timeout_s=args.acquisition_timeout_s,
        save_timeout_s=args.save_timeout_s,
        transfer_timeout_s=args.transfer_timeout_s,
        visa_timeout_s=args.visa_timeout_s,
        visa_retry_attempts=args.visa_retry_attempts,
        data_dir=args.data_dir,
        keep_csv=args.keep_csv,
    )
    cfg.validate()
    return cfg


def ramp_channel(gen: SDG2122X, ch: int, cfg: ExperimentConfig) -> None:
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
    npz_path = cfg.data_dir / f"recording_{timestamp}.npz"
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
            for ch in (1, 2):
                scope.setup_channel(ch, scale_v_div=0.05, offset_v=cfg.dc_offset_v)
            LOGGER.info(
                "Scope setup: %.0f kS/s, %.2f s window",
                cfg.sample_rate / 1e3,
                cfg.record_length / cfg.sample_rate,
            )

            LOGGER.info("Waiting %.1f s before acquisition", cfg.stabilization_s)
            time.sleep(cfg.stabilization_s)

            scope.start_single_acquisition()
            LOGGER.info("Single-shot acquisition started")

            for ch in (1, 2):
                ramp_channel(gen, ch, cfg)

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
        # If anything failed after writing the scope file and before explicit delete, try cleanup.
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

    LOGGER.info("Parsing %s", local_csv)
    waveforms = parse_scope_csv_file(local_csv)
    npz_data: dict[str, Any] = {"t": waveforms["t"]}
    for key in ("CH1", "CH2", "CH3", "CH4"):
        if key in waveforms:
            npz_data[key.lower()] = waveforms[key]

    np.savez(file=npz_path, **npz_data)
    LOGGER.info("Saved %s", npz_path)

    if not cfg.keep_csv and local_csv.exists():
        local_csv.unlink()
        LOGGER.info("Deleted intermediate CSV %s", local_csv)

    return npz_path


def main() -> int:
    cfg = parse_args()
    path = run_experiment(cfg)
    LOGGER.info("Experiment complete: %s", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
