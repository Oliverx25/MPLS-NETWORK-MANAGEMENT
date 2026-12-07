# Mapa «Núcleo y sedes»

Geometría del TopoViewer de `mpls-nos`, empaquetada para el flow panel de Grafana.

| Archivo | Rol |
| --- | --- |
| `exportar-bundle.mjs` | Exporta el YAML + anotaciones con el Grafana bundle del arnés de containerlab-app |
| `exportar-topologia.sh` | Contenedor de Playwright + regeneración de los JSON |
| `mpls-nos.grafana.json` | Bundle bruto (SVG y panelConfig del exportador 0.28.0) |
| `topology.svg` / `topology.yml` | SVG y YAML ya completados por `mapa_flujo.py` |
| `capturas/` | Capturas de aceptación (operación normal y corte P1–P2) |

## Regenerar tras mover un nodo

```bash
# desde MPLS-EMPRESARIAL-NOS, con Docker
observabilidad/grafana/topologia/exportar-topologia.sh
```

Requisitos: Docker, la imagen `mcr.microsoft.com/playwright:v1.63.0-noble` y red para clonar `srl-labs/containerlab-app` en `~/.cache/mpls-nos-export` la primera vez. `CLAB_APP_REF` fija la etiqueta (por defecto `vscode-v0.28.0`).
