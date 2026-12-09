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

test("importa o formato atual do relatório do Banco de Preços com total, unidades compostas e descrições continuadas", () => {
  const texto = [
    "Item Preços Quantidade Preço Estimado Percentual Preço Estimado Calculado Total",
    "1) ABRAÇADEIRA METALICA 3 100 Unidades R$ 5,00 (un) - R$ 5,00 R$ 500,00",
    "2) AREIA FINA 3 330 Metros Cúbicos R$ 174,70 (un) - R$ 174,70 R$ 57.651,00",
    "3) VIGA DE MADEIRA EUCALIPTO 5 X 20 3 300 MT R$ 18,67 (un) - R$ 18,67 R$ 5.601,00",
    "CM",
    "4) CONDOR ROLO DE LA FINOX 964/09 CM 6 50 Unidades R$ 13,76 (un) - R$ 13,76 R$ 688,00",
    "( COM SUPORTE )",
    "Relatório gerado no dia 02/12/2026 14:21:43 (IP: 45.175.170.70)",
    "Código Validação: token-do-relatorio",
    "http://www.bancodeprecos.com.br/CertificadoAutenticidade",
    "1 / 309",
    "Detalhamento dos Itens",
  ].join("\n");

  const itens = parseRelatorioCotacaoPdf(texto);
  assert.deepEqual(
    Array.from(itens, (item) => ({
      numero: item.numero,
      descricao: item.descricao,
      qtd: item.qtd,
      un: item.un,
      valor: item.valor,
    })),
    [
      { numero: 1, descricao: "ABRAÇADEIRA METALICA", qtd: 100, un: "Unidades", valor: 5 },
      { numero: 2, descricao: "AREIA FINA", qtd: 330, un: "Metros Cúbicos", valor: 174.7 },
      { numero: 3, descricao: "VIGA DE MADEIRA EUCALIPTO 5 X 20 CM", qtd: 300, un: "MT", valor: 18.67 },
      { numero: 4, descricao: "CONDOR ROLO DE LA FINOX 964/09 CM ( COM SUPORTE )", qtd: 50, un: "Unidades", valor: 13.76 },
    ],
  );
});
