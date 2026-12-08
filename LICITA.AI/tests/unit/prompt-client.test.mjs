import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const SRC_DIR = fileURLToPath(new URL("../../src/", import.meta.url));
const LEGACY_MODULE = path.join(SRC_DIR, "providers/services/geradorIA.ts");

function listarArquivosFonte(diretorio) {
  return readdirSync(diretorio, { withFileTypes: true }).flatMap((entrada) => {
    const caminho = path.join(diretorio, entrada.name);
    if (entrada.isDirectory()) return listarArquivosFonte(caminho);
    return /\.(?:ts|tsx|js|jsx|mjs)$/.test(entrada.name) ? [caminho] : [];
  });
}

test("geração documental do frontend não depende do construtor de prompt legado", () => {
  assert.equal(existsSync(LEGACY_MODULE), false, "O módulo legado de prompts deve permanecer removido.");

  const importacaoLegada = /\b(?:from\s+|import\s*\(\s*|import\s+)["'][^"']*geradorIA(?:\.ts)?["']/;
  const referencias = listarArquivosFonte(SRC_DIR).filter((arquivo) =>
    importacaoLegada.test(readFileSync(arquivo, "utf8"))
  );
  assert.deepEqual(referencias, []);
});
