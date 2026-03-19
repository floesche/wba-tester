from __future__ import annotations

from pathlib import Path

import numpy as np

from wba_tester.drivers.mdo3034 import parse_scope_csv_file


def test_parse_scope_csv_file_reads_time_and_channels(tmp_path: Path) -> None:
    csv = tmp_path / "scope.csv"
    csv.write_text(
        "Some Header,ignored\nTIME,CH1,CH2\n0.0,0.1,0.2\n0.1,0.3,0.4\n",
        encoding="ascii",
    )

    data = parse_scope_csv_file(csv)

    assert set(data.keys()) == {"t", "CH1", "CH2"}
    assert np.allclose(data["t"], np.array([0.0, 0.1]))
    assert np.allclose(data["CH1"], np.array([0.1, 0.3]))
    assert np.allclose(data["CH2"], np.array([0.2, 0.4]))
