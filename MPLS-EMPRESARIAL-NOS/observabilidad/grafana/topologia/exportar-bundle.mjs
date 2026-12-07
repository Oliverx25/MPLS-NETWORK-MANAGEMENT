// Exporta el mapa de mpls-nos como bundle de Grafana para el panel de flujo.
//
// Adaptado de srl-telemetry-lab/tools/dashboard/export-bundle.mjs. Usa el visor
// de topología de containerlab-app en su arnés de UI, la misma exportación que
// Export SVG > Grafana bundle del TopoViewer, y escribe mpls-nos.grafana.json
// junto a este archivo. No se llama a mano: lo lanza exportar-topologia.sh
// dentro del contenedor de Playwright, con el arnés ya levantado.
//
// Entorno: CLAB_APP (checkout de containerlab-app), TOPO (mpls-nos.clab.yml),
// HARNESS (URL del arnés, por defecto http://127.0.0.1:5184).
import { createRequire } from "node:module";
import { readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const clabApp = process.env.CLAB_APP ?? "/cache/containerlab-app";
const require = createRequire(path.join(clabApp, "package.json"));
const { chromium } = require("@playwright/test");

const HARNESS = process.env.HARNESS ?? "http://127.0.0.1:5184";
const topoPath = process.env.TOPO ?? path.join(here, "..", "..", "..", "mpls-nos.clab.yml");
const fileName = path.basename(topoPath);
const yaml = readFileSync(topoPath, "utf8");
const annotations = JSON.parse(readFileSync(`${topoPath}.annotations.json`, "utf8"));

// El lienzo usa nodos en caja; el mapa de Grafana, el estilo de telemetría:
// iconos con burbujas de puerto y etiquetas de tasa en cada mitad de enlace.
// El archivo de anotaciones en disco no se toca; esto solo vale para exportar.
annotations.viewerSettings = {
  ...annotations.viewerSettings,
  nodeStyle: "icon",
  style: "telemetry-style",
  linkLabelMode: "telemetry-style",
  showRateLabels: true,
  // En Grafana el lienzo de 1650 unidades cabe en ~1250 px: con 40 px los
  // iconos y los números de puerto quedan por debajo de 10 px en pantalla.
  telemetryNodeSizePx: 56,
  telemetryInterfaceSizePercent: 140
};
// Los textos libres salen como foreignObject y el panel de flujo los descarta.
// construir_dashboard.py los vuelve a dibujar desde las anotaciones, igual que
// los grupos, para no depender de lo que conserve cada versión del exportador.
annotations.freeTextAnnotations = [];
annotations.freeShapeAnnotations = [];
annotations.scriptButtonAnnotations = [];
// El exportador coloca las etiquetas de tasa en cada mitad de enlace.
annotations.trafficRateAnnotations = [];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
page.on("pageerror", (error) => console.error("[pageerror]", error.message));

await page.goto(`${HARNESS}/?sessionId=mpls-nos-export&devExplorer=0&templates=none`, {
  waitUntil: "domcontentloaded"
});
await page.waitForFunction(() => window.__DEV__?.rfInstance !== undefined, undefined, {
  timeout: 120000
});
await page.waitForTimeout(500);

await page.evaluate(
  async ({ fileName, yaml, annotations }) => {
    const dev = window.__DEV__;
    await dev.writeYamlFile(fileName, yaml);
    await dev.writeAnnotationsFile(fileName, annotations);
    await dev.loadTopologyFile(fileName);
  },
  { fileName, yaml, annotations }
);
await page.waitForFunction((expected) => window.__DEV__.getCurrentFile().endsWith(expected), fileName);
await page.waitForFunction(
  (count) => window.__DEV__.rfInstance.getNodes().length >= count,
  (annotations.nodeAnnotations ?? []).length
);
await page.waitForTimeout(1500);
await page.evaluate(() => window.__DEV__.rfInstance.fitView({ padding: 0.05 }));
await page.waitForTimeout(800);

await page.locator('[data-testid="navbar-capture"]').click();
const modal = page.locator('[data-testid="svg-export-modal"]');
await modal.waitFor({ state: "visible" });
await modal.getByRole("checkbox", { name: "Grafana bundle" }).check();
await page.locator('[data-testid="svg-export-grafana-advanced-btn"]').click();

const settings = page.locator('[data-testid="svg-export-grafana-settings-modal"]');
await settings.waitFor({ state: "visible" });
// Las tasas de este laboratorio son de pocos kbit/s. El panelConfig final lo
// escribe construir_dashboard.py; aquí solo importa la geometría y los cell-id.
await settings.getByLabel("Traffic threshold unit").click();
await page.getByRole("option", { name: "kbit/s" }).click();
await settings.getByRole("button", { name: "Close" }).last().click();
await settings.waitFor({ state: "hidden" });

await page.evaluate(() => {
  window.__CLAB_UI_HARNESS_MESSAGES__ = [];
});
await page.locator('[data-testid="svg-export-btn"]').click();

const handle = await page.waitForFunction(() => {
  const messages = window.__CLAB_UI_HARNESS_MESSAGES__ ?? [];
  return (
    messages.find(
      (message) =>
        message?.command === "export-svg-grafana-bundle" && typeof message.svgContent === "string"
    ) ?? null
  );
});
const bundle = await handle.jsonValue();
const destino = path.join(here, `${bundle.baseName}.grafana.json`);
writeFileSync(destino, `${JSON.stringify(JSON.parse(bundle.dashboardJson), null, 2)}\n`);
console.log(
  `exportado ${bundle.baseName}: svg=${bundle.svgContent.length}B json=${bundle.dashboardJson.length}B yaml=${bundle.panelYaml.length}B -> ${destino}`
);

await browser.close();
