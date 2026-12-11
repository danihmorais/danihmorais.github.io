import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const publicadorRoot = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const appSource = readFileSync(resolve(publicadorRoot, "app.js"), "utf8");
const expectedImport = 'import RFB from "./vendor/novnc/core/rfb.js";';

if (!appSource.includes(expectedImport)) {
  throw new Error("O Publicador deve importar o noVNC localmente.");
}
if (appSource.includes("cdn.jsdelivr.net") || appSource.includes("unpkg.com")) {
  throw new Error("O Publicador não deve depender de CDN para carregar o noVNC.");
}

const entryPoint = resolve(publicadorRoot, "vendor/novnc/core/rfb.js");
const pending = [entryPoint];
const visited = new Set();

while (pending.length) {
  const current = pending.pop();
  if (visited.has(current)) continue;
  if (!existsSync(current)) {
    throw new Error("Módulo noVNC ausente: " + current);
  }
  visited.add(current);
  const source = readFileSync(current, "utf8");
  const imports = source.matchAll(/(?:from\s*|import\s*)["']([^"']+)["']/g);
  for (const match of imports) {
    const specifier = match[1];
    if (!specifier.startsWith(".")) continue;
    const target = resolve(dirname(current), specifier);
    if (!existsSync(target)) {
      throw new Error("Import local não encontrado em " + current + ": " + specifier);
    }
    if (target.endsWith(".js")) pending.push(target);
  }
}

console.log("noVNC local validado: " + visited.size + " módulos JavaScript encontrados.");
