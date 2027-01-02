import assert from "node:assert/strict";
import test from "node:test";
import {
  completarAnoProcesso, formatarProcesso, numeroModalidadeValido, numeroProcessoValido,
} from "../src/utils/numeroProcesso.ts";

const sei = "3549003.429.00000001/2025-24";

test("SEI preserva zeros e pontuação e é exclusivo do processo", () => {
  assert.equal(formatarProcesso(" " + sei + " "), sei);
  assert.equal(formatarProcesso("354900342900000001202524"), sei);
  assert.equal(completarAnoProcesso(sei), sei);
  assert.ok(numeroProcessoValido(sei));
  assert.ok(numeroProcessoValido("1234567.001.00000123/2026-00"));
  assert.ok(!numeroModalidadeValido(sei));
});

test("numeração curta mantém o ano informado ou completa o ano atual", () => {
  for (const valor of ["01/2025", "123/2026"]) {
    assert.ok(numeroProcessoValido(valor));
    assert.ok(numeroModalidadeValido(valor));
    assert.equal(completarAnoProcesso(valor), valor);
  }
  assert.equal(completarAnoProcesso("01"), "01/" + new Date().getFullYear());
});

test("rejeita valores incompletos, excedentes ou com separadores trocados", () => {
  for (const valor of ["", "1/2025", "1234/2025", sei.slice(0, -1), sei + "0", sei.replace(".", "-")]) {
    assert.ok(!numeroProcessoValido(formatarProcesso(valor)));
  }
});
