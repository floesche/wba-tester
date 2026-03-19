# WBA Tester / Lab Automation

Python tooling for controlling a Siglent SDG 2122X function generator and a Tektronix MDO3034 oscilloscope over LAN.

## Hardware setup

| Device | IP |
|---|---|
| Siglent SDG 2122X (function generator) | 10.103.40.93 |
| Tektronix MDO3034 (oscilloscope) | 10.103.40.94 |

## Requirements

[pixi](https://prefix.dev/) is used as the package manager.

```bash
pixi install
```

## Usage

### Run the ramp experiment

```bash
pixi run ramp
```

Configures both generator channels to a 200 Hz sine wave at 18 mVrms with a 100 mV DC offset. Then ramps CH1 from 18 → 40 mVrms over 3 s, holds for 3 s, ramps back, and repeats for CH2.

The scope runs a single-shot acquisition at 300 kS/s over 20 s (6 M points), saves waveforms to USB as CSV, then the script transfers that file to the PC, converts it to `.npz`, and removes the intermediate CSV by default.

You can override settings via CLI flags or environment variables:

```bash
pixi run ramp -- --generator-host 10.103.40.93 --scope-host 10.103.40.94 --keep-csv
```

### Plot a recording

```bash
pixi run plot                                        # most recent file in ./data/
pixi run plot data/recording_20260317_120000.npz     # specific file
```

Produces two figures:

- **Raw waveforms** — full acquisition trace (display-downsampled for speed). CH1 & CH2 on top, CH3 & CH4 on the bottom.
- **AC RMS amplitude over time** — per-period AC RMS (200 Hz) smoothed over 0.1 s.

## File overview

```
src/wba_tester/cli/           CLI-first interface (`wba-tester ramp|plot`)
src/wba_tester/cli/commands/  Subcommands
src/wba_tester/services/      Business logic services
src/wba_tester/drivers/       Instrument drivers (Siglent SDG, Tektronix MDO)
src/wba_tester/experiments/   Compatibility module wrappers
src/wba_tester/plotting/      Compatibility module wrappers
src/wba_tester/io/            Shared IO utilities (retry helpers)
src/wba_tester/models/        Shared models (extension point)
tests/                       Unit tests
data/                        Recorded .npz files
pixi.toml                    Dependency and task manifest
```

## Quality tooling

All quality dependencies are managed by pixi.

```bash
pixi run lint        # ruff
pixi run format      # black
pixi run typecheck   # mypy
pixi run test        # pytest
pixi run check       # all checks above
```
