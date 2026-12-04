import assert from "node:assert/strict";
import { test } from "node:test";
import { loadTsModule } from "./source-loader.mjs";

const { parseRelatorioCotacaoPdf, extrairNumerosItensCotacaoPdf } = loadTsModule("src/utils/cotacaoPdf.ts");

test("importa descrições quebradas em várias linhas e unidades com expoentes", () => {
  const texto = [
    "Relatório de Cotação: Materiais e serviços",
    "Pesquisa realizada entre 01/01/2026 e 05/01/2026",
    "Item Preços",
    "1) Papel sulfite A4, 75 g/m², branco,",
    "resma com 500 folhas 8 10 M² R$ 3,00 (R$ 3,00) - R$ 30,00",
    "2) Manutenção preventiva de equipamentos",
    "com atendimento mensal 5 2 M²/MÊS R$ 100,00 - R$ 200,00",
    "3) Item sem preço total ou com formatação incompleta",
    "Detalhamento dos Itens",
  ].join("\n");

  const itens = parseRelatorioCotacaoPdf(texto);
  assert.equal(itens.length, 2);
  assert.deepEqual(
    Array.from(itens, (item) => ({ numero: item.numero, qtd: item.qtd, un: item.un, valor: item.valor })),
    [
      { numero: 1, qtd: 10, un: "M²", valor: 3 },
      { numero: 2, qtd: 2, un: "M²/MÊS", valor: 100 },
    ],
  );
  assert.match(itens[0].descricao, /75 g\/m², branco/);
  assert.match(itens[1].descricao, /atendimento mensal/);
});

test("identifica números de itens que não foram interpretados para exibir alerta", () => {
  const texto = [
    "Item Preços",
    "1) Item válido 8 2 UN R$ 10,00 - R$ 20,00",
    "2) Item com linha incompleta",
    "Detalhamento dos Itens",
  ].join("\n");

  const importados = parseRelatorioCotacaoPdf(texto);
  const importadosNumeros = new Set(importados.map((item) => item.numero));
  const naoImportados = Array.from(extrairNumerosItensCotacaoPdf(texto)).filter((numero) => !importadosNumeros.has(numero));

  assert.deepEqual(Array.from(importados, (item) => item.numero), [1]);
  assert.deepEqual(naoImportados, [2]);
});
