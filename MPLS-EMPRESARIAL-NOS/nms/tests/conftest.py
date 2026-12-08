import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:
    sys.path.insert(0, str(RAIZ))

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TOPOLOGIA = FIXTURES / "topologia.clab.yml"
ANOTACIONES = FIXTURES / "anotaciones.json"
DESPLIEGUE = FIXTURES / "topology-data.json"
