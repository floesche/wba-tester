"""
Siglent SDG 2122X Python driver — SCPI over pyVISA TCPIP SOCKET (port 5024).
"""

from __future__ import annotations

import logging
import time
from math import sqrt
from typing import Any

import pyvisa

from wba_tester.io.visa_retry import retry_operation

LOGGER = logging.getLogger(__name__)


def _ch(ch) -> str:
    """Normalize channel argument to 'C1' or 'C2'."""
    if ch in ("C1", "C2"):
        return ch
    if ch in (1, "1"):
        return "C1"
    if ch in (2, "2"):
        return "C2"
    raise ValueError(f"Invalid channel: {ch!r}. Use 1, 2, 'C1', or 'C2'.")


def vpp_to_vrms(vpp: float) -> float:
    """Vpp → Vrms (sine wave only)."""
    return vpp / (2 * sqrt(2))


def vrms_to_vpp(vrms: float) -> float:
    """Vrms → Vpp (sine wave only)."""
    return vrms * 2 * sqrt(2)


class SDG2122X:
    """
    Driver for the Siglent SDG 2122X dual-channel function/waveform generator.

    Example
    -------
    with SDG2122X('192.168.1.100') as gen:
        print(gen.idn())
        gen.configure(1, wvtype='SINE', frequency=1000, vrms=1.0)
        gen.output_on(1)
        gen.ramp_amplitude_vrms(1, 0.1, 1.0, 5.0, steps=20)
    """

    def __init__(
        self,
        host: str,
        port: int = 5024,
        timeout: float = 5.0,
        retry_attempts: int = 3,
    ):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.retry_attempts = retry_attempts
        self._rm: Any | None = None
        self._inst: Any | None = None

    def _inst_required(self) -> Any:
        if self._inst is None:
            raise RuntimeError("Not connected. Call connect() first.")
        return self._inst

    # ------------------------------------------------------------------
    # Connection
    # ------------------------------------------------------------------

    def connect(self):
        """Open a pyVISA TCPIP SOCKET connection to the instrument."""
        rm = pyvisa.ResourceManager("@py")
        inst = rm.open_resource(f"TCPIP0::{self.host}::{self.port}::SOCKET")
        self._rm = rm
        self._inst = inst
        inst.read_termination = "\n"
        inst.write_termination = "\n"
        inst.timeout = int(self.timeout * 1000)
        self._drain(timeout_ms=500)  # flush welcome banner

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

    def _drain(self, timeout_ms: int = 10):
        """Read and discard any unsolicited device response."""
        inst = self._inst_required()
        saved = inst.timeout
        inst.timeout = timeout_ms
        try:
            inst.read()
        except pyvisa.errors.VisaIOError:
            pass
        finally:
            inst.timeout = saved

    def send(self, cmd: str):
        """Send a SCPI command and drain any unsolicited device response."""
        inst = self._inst_required()
        retry_operation(
            lambda: inst.write(cmd),
            operation_name=f"SDG write: {cmd}",
            exceptions=(pyvisa.errors.VisaIOError,),
            attempts=self.retry_attempts,
            logger=LOGGER,
        )
        self._drain()

    def query(self, cmd: str) -> str:
        """Send a SCPI query and return the response string."""
        inst = self._inst_required()
        resp = retry_operation(
            lambda: inst.query(cmd).strip(),
            operation_name=f"SDG query: {cmd}",
            exceptions=(pyvisa.errors.VisaIOError,),
            attempts=self.retry_attempts,
            logger=LOGGER,
        )
        # Device prepends '>> ' to all responses
        return resp[3:] if resp.startswith(">> ") else resp

    # ------------------------------------------------------------------
    # Waveform control
    # ------------------------------------------------------------------

    def set_waveform(self, ch, wvtype: str):
        """Set waveform type: SINE, SQUARE, TRIANGLE, RAMP, PULSE, NOISE, ARB."""
        self.send(f"{_ch(ch)}:BSWV WVTP,{wvtype.upper()}")

    def set_frequency(self, ch, hz: float):
        """Set frequency in Hz."""
        self.send(f"{_ch(ch)}:BSWV FRQ,{hz}")

    def set_amplitude_vpp(self, ch, vpp: float):
        """Set amplitude in Vpp."""
        self.send(f"{_ch(ch)}:BSWV AMP,{vpp}")

    def set_amplitude_vrms(self, ch, vrms: float):
        """Set amplitude in Vrms using the instrument's native AMPVRMS parameter."""
        self.send(f"{_ch(ch)}:BSWV AMPVRMS,{vrms}")

    def set_offset(self, ch, v: float):
        """Set DC offset in Volts."""
        self.send(f"{_ch(ch)}:BSWV OFST,{v}")

    def set_phase(self, ch, deg: float):
        """Set phase in degrees."""
        self.send(f"{_ch(ch)}:BSWV PHSE,{deg}")

    def configure(self, ch, **kwargs):
        """
        Batch-configure waveform parameters in a single BSWV command.

        Keyword arguments:
            wvtype      → WVTP  (e.g. 'SINE')
            frequency   → FRQ   (Hz)
            amplitude   → AMP   (Vpp)
            vrms        → AMPVRMS (sent separately after BSWV)
            offset      → OFST  (V)
            phase       → PHSE  (deg)
            duty        → DUTY  (%)
            stdev       → STDEV (noise)
            mean        → MEAN  (noise)
            width       → WIDTH (pulse)
            rise        → RISE  (pulse)
            fall        → FALL  (pulse)
            delay       → DLY   (pulse)
        """
        _aliases = {
            "wvtype": ("WVTP", str.upper),
            "frequency": ("FRQ", float),
            "amplitude": ("AMP", float),
            "offset": ("OFST", float),
            "phase": ("PHSE", float),
            "duty": ("DUTY", float),
            "stdev": ("STDEV", float),
            "mean": ("MEAN", float),
            "width": ("WIDTH", float),
            "rise": ("RISE", float),
            "fall": ("FALL", float),
            "delay": ("DLY", float),
        }

        # AMPVRMS must be sent as a standalone BSWV command, not in a compound one
        vrms_val = kwargs.pop("vrms", None)

        parts: list[str] = []
        for key, val in kwargs.items():
            k = key.lower()
            if k not in _aliases:
                raise ValueError(f"Unknown configure() keyword: {key!r}")
            scpi_key, conv = _aliases[k]
            parts += [scpi_key, str(conv(val))]

        if parts:
            self.send(f"{_ch(ch)}:BSWV {','.join(parts)}")
        if vrms_val is not None:
            self.set_amplitude_vrms(ch, float(vrms_val))

    def get_params(self, ch) -> dict:
        """
        Query waveform parameters and return them as a dict.
        Numeric values have unit suffixes stripped.
        For sine waves, a derived 'VRMS' key is added.
        """
        resp = self.query(f"{_ch(ch)}:BSWV?")
        _, _, payload = resp.partition(" ")
        tokens = payload.split(",")

        result: dict = {}
        it = iter(tokens)
        for key in it:
            try:
                val_raw = next(it)
            except StopIteration:
                result[key.strip()] = None
                break
            val = val_raw.strip()
            for unit in ("HZ", "VPP", "VRMS", "V", "S", "DEG", "%"):
                if val.upper().endswith(unit):
                    val = val[: -len(unit)]
                    break
            try:
                result[key.strip()] = float(val)
            except ValueError:
                result[key.strip()] = val

        if result.get("WVTP", "").upper() == "SINE" and "AMP" in result:
            result["VRMS"] = vpp_to_vrms(float(result["AMP"]))

        return result

    # ------------------------------------------------------------------
    # Output control
    # ------------------------------------------------------------------

    def output_on(self, ch):
        """Enable channel output."""
        self.send(f"{_ch(ch)}:OUTP ON")

    def output_off(self, ch):
        """Disable channel output."""
        self.send(f"{_ch(ch)}:OUTP OFF")

    def get_output(self, ch) -> bool:
        """Return True if channel output is enabled."""
        return "ON" in self.query(f"{_ch(ch)}:OUTP?").upper()

    # ------------------------------------------------------------------
    # RMS ramp
    # ------------------------------------------------------------------

    def ramp_amplitude_vrms(
        self,
        ch,
        v_start: float,
        v_end: float,
        duration_s: float,
        steps: int = 50,
    ):
        """Linearly ramp amplitude from v_start to v_end Vrms over duration_s seconds."""
        if steps < 2:
            raise ValueError("steps must be >= 2")
        delay = duration_s / steps
        for i in range(steps + 1):
            t_step = time.monotonic()
            self.set_amplitude_vrms(ch, v_start + (v_end - v_start) * i / steps)
            if i < steps:
                remaining = delay - (time.monotonic() - t_step)
                if remaining > 0:
                    time.sleep(remaining)

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def set_amplitude_unit_vrms(self, ch):
        """Set the amplitude display unit to Vrms on the instrument front panel."""
        self.send(f"{_ch(ch)}:AMPVRMS")

    def reset(self):
        """Send *RST to restore factory defaults."""
        self.send("*RST")

    def idn(self) -> str:
        """Query and return the instrument identification string."""
        return self.query("*IDN?")
