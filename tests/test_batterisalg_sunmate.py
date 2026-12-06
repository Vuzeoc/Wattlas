# 1.1.1: hele batterisalgs-testen (test_batterisalg_deye.py) for SunMate Pulse: arbejdstilstanden er et tal (number "pulse_workmode",
# ANTAGET 0 = Selling first, 2 = Zero export to CT – ikke målt) og tidsprogrammernes SunMate-navne. Kør: python tests/test_batterisalg_sunmate.py
import pathlib
import subprocess
import sys

sys.exit(subprocess.run([sys.executable, '-X', 'utf8', str(pathlib.Path(__file__).with_name('test_batterisalg_deye.py')), 'sunmate']).returncode)
