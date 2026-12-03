"""Aplica la política de retención: borra registros de observabilidad con más de N días.

Uso:  python scripts/purgar_registros.py [--dias 30]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from rayen import observabilidad as obs  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--dias", type=int, default=None)
print(obs.purgar_registros(ap.parse_args().dias))
