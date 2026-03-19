"""
Single-shot acquisition experiment.

Generator CH1 and CH2 output a 200 Hz sine, 18 mVrms, 100 mV DC offset.
Ramp sequence (sequential, CH1 then CH2): ramp up 18→40 mVrms (3 s),
hold 40 mVrms (3 s), ramp down 40→18 mVrms (3 s).

The scope records all four channels in a single 20 s acquisition at 300 kS/s.
After the experiment the data is saved to USB on the scope, transferred to the
PC as a CSV file, parsed, and stored locally as a .npz file.
"""

import time
from datetime import datetime
from pathlib import Path

import numpy as np

from mdo3034 import MDO3034, parse_scope_csv_file
from sdg2122x import SDG2122X

HOST       = "10.103.40.93"
SCOPE_HOST = "10.103.40.94"

V_BASE  = 18e-3   # 18 mVrms
V_PEAK  = 40e-3   # 40 mVrms
HOLD_S  = 3.0
RAMP_S  = 3.0
STEPS   = 60
FREQ_HZ = 200
OFFSET  = 0.1     # 100 mV DC offset

SAMPLE_RATE   = 300_000      # 300 kS/s
RECORD_LENGTH = 6_000_000    # 20 s at 300 kS/s
USB_PATH      = "E:/ramp_experiment.csv"


def ramp_ch(gen: SDG2122X, ch: int):
    print(f"  CH{ch}: ramp up   {V_BASE*1e3:.0f} mVrms → {V_PEAK*1e3:.0f} mVrms over {RAMP_S} s")
    gen.ramp_amplitude_vrms(ch, V_BASE, V_PEAK, RAMP_S, steps=STEPS)

    print(f"  CH{ch}: hold      {V_PEAK*1e3:.0f} mVrms for {HOLD_S} s")
    time.sleep(HOLD_S)

    print(f"  CH{ch}: ramp down {V_PEAK*1e3:.0f} mVrms → {V_BASE*1e3:.0f} mVrms over {RAMP_S} s")
    gen.ramp_amplitude_vrms(ch, V_PEAK, V_BASE, RAMP_S, steps=STEPS)


with SDG2122X(HOST) as gen, MDO3034(SCOPE_HOST) as scope:
    print(f"Generator : {gen.idn()}")
    print(f"Scope     : {scope.idn()}\n")

    # --- generator setup ---
    for ch in (1, 2):
        gen.configure(ch, wvtype="SINE", frequency=FREQ_HZ, vrms=V_BASE, offset=OFFSET)
        gen.set_amplitude_unit_vrms(ch)
        gen.output_on(ch)
        print(f"CH{ch}: sine {FREQ_HZ} Hz, {V_BASE*1e3:.0f} mVrms, {OFFSET*1e3:.0f} mV offset — output ON")

    # --- configure scope ---
    scope.setup_horizontal(SAMPLE_RATE, RECORD_LENGTH)
    for ch in (1, 2):
        scope.setup_channel(ch, scale_v_div=0.05, offset_v=OFFSET)
    window_s = RECORD_LENGTH / SAMPLE_RATE
    print(f"Scope: {SAMPLE_RATE/1e3:.0f} kS/s, {window_s:.0f} s window, "
          f"CH1+CH2 at 50 mV/div DC-coupled, offset = {OFFSET*1e3:.0f} mV.")

    # --- wait for signals to stabilise ---
    print("\nWaiting 2 s before starting ramp and acquisition...")
    time.sleep(2.0)

    # --- start single-shot acquisition ---
    print("Starting single-shot acquisition...")
    scope.start_single_acquisition()

    # --- ramp ---
    for ch in (1, 2):
        print(f"\n--- Channel {ch} ramp sequence ---")
        ramp_ch(gen, ch)

    # --- wait for acquisition to complete ---
    print("\nWaiting for scope acquisition to complete...")
    scope.wait_for_acquisition(timeout=60.0)
    print("Acquisition complete.\n")

    # --- save to USB on the scope ---
    print(f"Saving waveforms to scope USB: {USB_PATH}")
    scope.save_all_waveforms_to_file(USB_PATH)
    print("USB save complete.")

    # --- transfer CSV from scope to PC ---
    out_dir = Path("data")
    out_dir.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    local_csv = str(out_dir / f"recording_{timestamp}.csv")

    print(f"Transferring {USB_PATH} → {local_csv} ...")
    nbytes = scope.transfer_file(USB_PATH, local_csv)
    print(f"Transfer complete ({nbytes / 1e6:.1f} MB).")

    # --- clean up scope USB ---
    scope.delete_file(USB_PATH)
    print("Deleted scope USB file.\n")

# --- parse CSV and save as .npz (outside the scope context — no VISA needed) ---
print(f"Parsing {local_csv} ...")
waveforms = parse_scope_csv_file(local_csv)

npz_data: dict[str, np.ndarray] = {"t": waveforms["t"]}
for key in ("CH1", "CH2", "CH3", "CH4"):
    if key in waveforms:
        npz_data[key.lower()] = waveforms[key]

npz_path = local_csv.replace(".csv", ".npz")
np.savez(npz_path, **npz_data)

# remove the large intermediate CSV
Path(local_csv).unlink()
print(f"Saved {npz_path} (CSV removed).")
