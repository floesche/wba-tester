# Siglent SDG 2122X / Tektronix MDO3034 Lab Automation

Python scripts for controlling a Siglent SDG 2122X function generator and a Tektronix MDO3034 oscilloscope over LAN.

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

Configures both generator channels to a 200 Hz sine wave at 18 mVrms with a 100 mV DC offset. Then ramps CH1 from 18 → 40 mVrms over 3 s, holds for 3 s, ramps back, and repeats for CH2. All four oscilloscope channels are recorded continuously via binary transfer during the experiment. Data is saved to `./data/recording_YYYYMMDD_HHMMSS.npz`.

### Plot a recording

```bash
pixi run plot                                        # most recent file in ./data/
pixi run plot data/recording_20260317_120000.npz     # specific file
```

Produces two figures:

- **Raw waveforms** — all captured snapshots overlaid and coloured by experiment time. CH1 & CH2 on top, CH3 & CH4 on the bottom.
- **AC RMS amplitude over time** — shows the 18 → 40 mVrms ramp for each channel.

## File overview

```
sdg2122x.py          Siglent SDG 2122X driver (SCPI over TCP)
mdo3034.py           Tektronix MDO3034 driver (SCPI over VXI-11)
ramp_experiment.py   Ramp experiment script
plot_recording.py    Plotting script
data/                Recorded .npz files
pixi.toml            Dependency manifest
```
