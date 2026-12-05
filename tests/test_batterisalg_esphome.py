# 1.1.1: hele batterisalgs-testen (test_batterisalg_deye.py) for Deye via ESPHome (klatremis): "Selling first"/"Zero export to CT" og
# tidsprogrammernes ESPHome-navne. Kør: python tests/test_batterisalg_esphome.py
import pathlib
import subprocess
import sys

sys.exit(subprocess.run([sys.executable, '-X', 'utf8', str(pathlib.Path(__file__).with_name('test_batterisalg_deye.py')), 'deye_esphome']).returncode)
