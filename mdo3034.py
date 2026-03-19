"""
Tektronix MDO3034 oscilloscope driver — SCPI over pyVISA (VXI-11).
"""

import time

import numpy as np
import pyvisa


def _parse_tektronix_csv(text: str) -> dict[str, np.ndarray]:
    """
    Parse a Tektronix SPREADSheet CSV waveform file (single- or multi-channel).

    Finds the 'TIME,...' header row and reads all columns from there.
    Returns a dict with key 't' for the time axis and one key per channel
    (e.g. 'CH1', 'CH2') for the voltage arrays.
    """
    lines = text.strip().splitlines()
    header_idx = next(
        (i for i, line in enumerate(lines) if line.upper().startswith("TIME,")),
        None,
    )
    if header_idx is None:
        return {}

    headers = [h.strip() for h in lines[header_idx].split(",")]
    cols: list[list[float]] = [[] for _ in headers]

    for line in lines[header_idx + 1:]:
        parts = line.strip().split(",")
        if len(parts) < len(headers):
            continue
        try:
            for i in range(len(headers)):
                cols[i].append(float(parts[i]))
        except ValueError:
            pass

    if not cols[0]:
        return {}

    result: dict[str, np.ndarray] = {"t": np.array(cols[0])}
    for i, h in enumerate(headers[1:], 1):
        arr = np.array(cols[i])
        if len(arr) > 0 and np.all(np.isnan(arr)):
            print(f"  [scope] WARNING: all values for {h} are NaN "
                  f"(channel may be clipped or off-screen)")
        result[h] = arr
    return result


def parse_scope_csv_file(filepath: str) -> dict[str, np.ndarray]:
    """
    Parse a Tektronix SPREADSheet CSV waveform file from disk.

    Uses np.genfromtxt for efficient handling of large files (millions of rows).
    Returns a dict with key 't' for the time axis and one key per channel
    (e.g. 'CH1', 'CH2').
    """
    with open(filepath, "r") as f:
        header_line_num = 0
        headers: list[str] = []
        for i, line in enumerate(f):
            if line.strip().upper().startswith("TIME"):
                headers = [h.strip() for h in line.strip().split(",")]
                header_line_num = i
                break
        else:
            raise ValueError(f"No TIME header found in {filepath}")

    data = np.genfromtxt(
        filepath, delimiter=",", skip_header=header_line_num + 1,
        usecols=range(len(headers)),
    )
    if data.ndim == 1:
        data = data.reshape(1, -1)

    result: dict[str, np.ndarray] = {}
    for j, name in enumerate(headers):
        key = "t" if name.upper() == "TIME" else name
        if j < data.shape[1]:
            result[key] = data[:, j]
    return result


def _ch(ch) -> str:
    """Normalize channel to 'CH1'..'CH4'."""
    s = str(ch)
    if s.upper() in ("CH1", "CH2", "CH3", "CH4"):
        return s.upper()
    if s in ("1", "2", "3", "4"):
        return f"CH{s}"
    raise ValueError(f"Invalid channel: {ch!r}. Use 1-4 or 'CH1'-'CH4'.")


class MDO3034:
    """
    Driver for the Tektronix MDO3034 oscilloscope.

    Example
    -------
    with MDO3034('192.168.1.101') as scope:
        print(scope.idn())
        t, v = scope.acquire_waveform(1)
    """

    def __init__(self, host: str, timeout: float = 10.0):
        self.host = host
        self.timeout = timeout
        self._rm = None
        self._inst = None
        self._preamble: dict = {}  # ch -> cached scaling params

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def connect(self):
        """Open a VXI-11 connection to the instrument."""
        self._rm = pyvisa.ResourceManager("@py")
        self._inst = self._rm.open_resource(f"TCPIP0::{self.host}::INSTR")
        self._inst.timeout = int(self.timeout * 1000)
        self.send("HEADER OFF")  # responses return plain values, no command prefix

    def disconnect(self):
        """Close the VISA session."""
        if self._inst is not None:
            try:
                self._inst.close()
            finally:
                self._inst = None
        if self._rm is not None:
            try:
                self._rm.close()
            finally:
                self._rm = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *_):
        self.disconnect()

    # ------------------------------------------------------------------
    # Low-level I/O
    # ------------------------------------------------------------------

    def send(self, cmd: str):
        """Send a SCPI command."""
        if self._inst is None:
            raise RuntimeError("Not connected. Call connect() first.")
        self._inst.write(cmd)

    def query(self, cmd: str) -> str:
        """Send a SCPI query and return the stripped response."""
        if self._inst is None:
            raise RuntimeError("Not connected. Call connect() first.")
        return self._inst.query(cmd).strip()

    def idn(self) -> str:
        """Query and return the instrument identification string."""
        return self.query("*IDN?")

    # ------------------------------------------------------------------
    # Channel configuration
    # ------------------------------------------------------------------

    def setup_timebase(self, sec_per_div: float):
        """Set the horizontal scale in seconds per division."""
        self.send(f"HORizontal:SCAle {sec_per_div}")

    def setup_channel(self, ch, scale_v_div: float, offset_v: float = 0.0,
                      coupling: str = "DC"):
        """
        Configure a channel's vertical scale, DC offset, and coupling.

        Parameters
        ----------
        scale_v_div : float  — vertical scale in V/div
        offset_v    : float  — DC offset in volts (centres the waveform on screen)
        coupling    : str    — "DC", "AC", or "GND"
        """
        c = _ch(ch)
        self.send(f"{c}:SCAle {scale_v_div}")
        self.send(f"{c}:OFFSet {offset_v}")
        self.send(f"{c}:COUPling {coupling}")

    def setup_horizontal(self, sample_rate: float, record_length: int):
        """
        Configure manual horizontal mode with explicit sample rate and record length.

        The total acquisition time equals record_length / sample_rate.
        Also sets the display scale to show the full record and positions the
        trigger at the left edge so the entire record is post-trigger data.
        """
        self.send("HORizontal:MODE MANual")
        self.send(f"HORizontal:MODE:SAMPLERate {sample_rate}")
        self.send(f"HORizontal:MODE:RECOrdlength {record_length}")
        window_s = record_length / sample_rate
        self.send(f"HORizontal:SCAle {window_s / 10}")  # 10 divisions
        self.send("HORizontal:POSition 0")  # trigger at left edge
        self.invalidate_preamble()

    # ------------------------------------------------------------------
    # Waveform acquisition
    # ------------------------------------------------------------------

    def invalidate_preamble(self, ch=None):
        """Clear cached preamble, e.g. after changing timebase or vertical scale."""
        if ch is None:
            self._preamble.clear()
        else:
            self._preamble.pop(_ch(ch), None)

    def acquire_waveform(self, ch) -> tuple[np.ndarray, np.ndarray]:
        """
        Capture the current waveform on a channel.

        Preamble (scaling) parameters are fetched once per channel and cached.
        Call invalidate_preamble() if scope settings change between captures.

        Returns
        -------
        t : np.ndarray  — time axis in seconds
        v : np.ndarray  — voltage in volts

        Conversion (from manual Appendix D):
            v = (raw - YOFF) * YMULT + YZERO
        """
        c = _ch(ch)
        self.send(f"DATA:SOURCE {c}")

        if c not in self._preamble:
            self.send("DATA:ENCdg RIBinary")   # signed integer, MSB first
            self.send("DATA:WIDth 2")          # 2 bytes per point (16-bit)
            nr_pt = int(self.query("WFMOutpre:NR_PT?"))
            self.send("DATA:START 1")
            self.send(f"DATA:STOP {nr_pt}")
            self._preamble[c] = dict(
                xincr = float(self.query("WFMOutpre:XINcr?")),
                xzero = float(self.query("WFMOutpre:XZEro?")),
                ymult = float(self.query("WFMOutpre:YMUlt?")),
                yoff  = float(self.query("WFMOutpre:YOFf?")),
                yzero = float(self.query("WFMOutpre:YZEro?")),
            )

        p = self._preamble[c]
        raw = np.array(
            self._inst.query_binary_values(
                "CURVE?", datatype="h", is_big_endian=True, container=np.ndarray
            )
        )

        t = p["xzero"] + np.arange(len(raw)) * p["xincr"]
        v = (raw - p["yoff"]) * p["ymult"] + p["yzero"]
        return t, v

    # ------------------------------------------------------------------
    # Single-shot acquisition
    # ------------------------------------------------------------------

    def start_single_acquisition(self):
        """Arm the scope for a single-sequence acquisition and run."""
        self.send("ACQuire:MODe HIRes")
        self.send("ACQuire:STATE STOP")
        self.send("ACQuire:STOPAfter SEQuence")
        self.send("TRIGger:A:MODe AUTO")
        self.send("ACQuire:STATE RUN")

    def wait_for_acquisition(self, timeout: float = 30.0):
        """Poll until single-sequence acquisition completes (scope stops)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.query("ACQuire:STATE?") == "0":
                return
            time.sleep(1.0)
        raise TimeoutError(f"Acquisition did not complete within {timeout:.0f} s")

    # ------------------------------------------------------------------
    # File-based waveform save / retrieve
    # ------------------------------------------------------------------

    def setup_file_saving(self):
        """Configure the scope to save waveforms as CSV (SPREADSheet format)."""
        self.send("SAVe:WAVEform:FILEFormat SPREADSheet")

    def save_all_waveforms_to_file(self, path: str, timeout: float = 120.0):
        """
        Save all displayed channels to a single CSV on the scope's USB drive.
        Blocks until the write is complete via *OPC?.

        path example: "E:/ramp_all_0042.csv"
        The resulting CSV has columns: TIME, CH1, CH2, ...
        """
        self.send("SAVe:WAVEform:FILEFormat SPREADSheet")
        saved_timeout = self._inst.timeout
        self._inst.timeout = int(timeout * 1000)
        try:
            self.send(f'SAVe:WAVEform ALL,"{path}"')
            self.query("*OPC?")
        finally:
            self._inst.timeout = saved_timeout

    def read_waveform_file(self, path: str) -> dict[str, np.ndarray]:
        """
        Transfer a saved CSV waveform file from the scope back to the PC.
        Returns a dict with 't' (time array) and one key per channel (e.g. 'CH1').
        """
        self._inst.write(f'FILESystem:READFile "{path}"')
        raw = self._inst.read_raw()
        return _parse_tektronix_csv(raw.decode("ascii", errors="replace"))

    def transfer_file(self, scope_path: str, local_path: str,
                      timeout: float = 600.0):
        """
        Transfer a file from the scope's file system to a local path on the PC.

        Uses a large chunk size for efficient bulk transfer.
        Returns the number of bytes transferred.
        """
        saved_timeout = self._inst.timeout
        saved_chunk = self._inst.chunk_size
        self._inst.timeout = int(timeout * 1000)
        self._inst.chunk_size = 512 * 1024  # 512 KB for throughput
        try:
            self._inst.write(f'FILESystem:READFile "{scope_path}"')
            raw = self._inst.read_raw()
        finally:
            self._inst.timeout = saved_timeout
            self._inst.chunk_size = saved_chunk
        with open(local_path, "wb") as f:
            f.write(raw)
        return len(raw)

    def delete_file(self, path: str):
        """Delete a file from the scope's file system."""
        self.send(f'FILESystem:DELEte "{path}"')
