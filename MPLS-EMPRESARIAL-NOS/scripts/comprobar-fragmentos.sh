#!/bin/bash
# Comprueba que los .rsc importados por Containerlab contienen los fragmentos.
set -euo pipefail
cd "$(dirname "$0")/.."
python3 tests/infra/test_fragmentos_rsc.py
