import assert from "node:assert/strict";
import { test } from "node:test";
import { loadTsModule } from "./source-loader.mjs";

const { mapearFormularioAdmin, normalizarDotacaoFormulario } = loadTsModule("src/utils/adminFormulario.ts");

function assertJsonEqual(actual, expected) {
  assert.deepEqual(JSON.parse(JSON.stringify(actual)), expected);
}

test("mapearFormularioAdmin restaura campos, listas, responsáveis, contatos, lotes e dotação", () => {
  const itens = [
    { id: 12, numero: 1, descricao: "Papel A4", un: "RESMA", qtd: 30, valor: 32.5, loteId: "lote-1", lote: "Material de escritório" },
    { id: 13, numero: 2, descricao: "Caneta azul", un: "CX", qtd: 15, valor: 28.9, loteId: "lote-1", lote: "Material de escritório" },
  ];
  const secretaria = "Secretaria de Educação, Cultura, Esporte e Lazer";
  const dados = mapearFormularioAdmin({
    "{{OBJETO}}": "Aquisição de materiais",
    "{{NECESSIDADE}}": "Reposição de estoque",
    "{{ITENS}}": JSON.stringify(itens),
    LOTES_DADOS: JSON.stringify([{
      nome: "Material de escritório",
      itens: itens.map(({ numero, descricao }) => ({ numero, descricao })),
    }]),
    "{{AMOST}}": "sim",
    "{{VIST}}": "nao",
    RAW_EXECUCAO: "Entrega parcelada conforme solicitação.",
    "{{SECRETARIAS}}": secretaria,
    "{{CONTATOS_SECRETARIAS}}": secretaria + " (compras@example.com - (17) 3693-1101, fiscal@example.com - (17) 2222-3333)",
    GESTORES_DADOS: JSON.stringify([{ nome: "Maria da Silva", cargo: "Diretora" }]),
    FISCAIS_DADOS: JSON.stringify([{ nome: "João Souza", cargo: "Fiscal" }]),
    "{{INSTRUMENTO}}": "ATA",
    "{{PRORROGA}}": "nao",
    "{{ME_EPP}}": "NAO",
    "{{CRITERIOS}}": "LOTE",
    "{{MOTIVO_CRITERIO}}": "Padronização e integração dos itens.",
    "{{MODALIDADE}}": "DISPENSA_BLL",
    "{{MOTIVO_MODALIDADE}}": "Hipótese legal aplicável.",
    RAW_PAC: "Não previsto: inclusão posterior no planejamento",
    "{{VIGENCIA}}": "12 Meses",
    PAGAMENTO_TIPO: "POR_ETAPAS",
    PAGAMENTO_ETAPAS_RAW: "Pagamento após cada etapa.",
    "{{PRAZO REFAZIMENTO}}": "7 dias úteis",
    "{{DOTACAO}}": "Ficha 10\n__IMG__data:image/png;base64,QUFBQQ==\nFonte 01",
  });

  assert.equal(dados.objeto, "Aquisição de materiais");
  assert.equal(dados.necessidade, "Reposição de estoque");
  assertJsonEqual(dados.itens, itens);
  assertJsonEqual(dados.lotes, [{ id: "lote-1", nome: "Material de escritório" }]);
  assert.equal(dados.criterio, "LOTE");
  assert.equal(dados.itens[0].loteId, "lote-1");
  assert.equal(dados.amostra, true);
  assert.equal(dados.vistoria, false);
  assert.equal(dados.execucao, "Entrega parcelada conforme solicitação.");
  assertJsonEqual(dados.secretarias, [secretaria]);
  assertJsonEqual(dados.contatosSecretarias[secretaria], [
    { email: "compras@example.com", tel: "(17) 3693-1101" },
    { email: "fiscal@example.com", tel: "(17) 2222-3333" },
  ]);
  assertJsonEqual(dados.gestores, [{ nome: "Maria da Silva", cargo: "Diretora" }]);
  assertJsonEqual(dados.fiscais, [{ nome: "João Souza", cargo: "Fiscal" }]);
  assert.equal(dados.instrumento, "ATA");
  assert.equal(dados.prorrogar, false);
  assert.equal(dados.meepp, "NAO");
  assert.equal(dados.modalidade, "DISPENSA_BLL");
  assert.equal(dados.motivoModalidade, "Hipótese legal aplicável.");
  assert.equal(dados.pac, "NAO");
  assert.equal(dados.motivoPac, "inclusão posterior no planejamento");
  assert.equal(dados.vigenciaNum, 12);
  assert.equal(dados.vigenciaUnidade, "Meses");
  assert.equal(dados.pagamentoTipo, "POR_ETAPAS");
  assert.equal(dados.pagamentoEtapas, "Pagamento após cada etapa.");
  assert.equal(dados.prazoRefazimentoDias, 7);
  assert.equal(dados.dotacao, "Ficha 10\nFonte 01");
  assertJsonEqual(dados.dotacaoBlocos, [
    { tipo: "texto", texto: "Ficha 10" },
    { tipo: "imagem", imagemBase64: "data:image/png;base64,QUFBQQ==" },
    { tipo: "texto", texto: "Fonte 01" },
  ]);
});

test("mapearFormularioAdmin restaura dotação em objeto ou lista de blocos sem gerar [object Object]", () => {
  const imagem = "data:image/png;base64,QUFBQQ==";
  const blocos = [
    { tipo: "texto", texto: "Ficha 10" },
    { tipo: "imagem", imagemBase64: imagem },
    { tipo: "texto", texto: "Fonte 01" },
  ];

  const lista = mapearFormularioAdmin({ "{{DOTACAO}}": blocos });
  assert.equal(lista.dotacao, "Ficha 10\nFonte 01");
  assertJsonEqual(lista.dotacaoBlocos, blocos);
  assert.notEqual(lista.dotacao, "[object Object]");

  const objeto = mapearFormularioAdmin({
    "{{DOTACAO}}": { tipo: "texto", texto: "Ficha 20 - Tesouro" },
  });
  assert.equal(objeto.dotacao, "Ficha 20 - Tesouro");
  assertJsonEqual(objeto.dotacaoBlocos, [
    { tipo: "texto", texto: "Ficha 20 - Tesouro" },
  ]);

  const blocosLegados = mapearFormularioAdmin({
    dotacaoBlocos: blocos,
  });
  assert.equal(blocosLegados.dotacao, "Ficha 10\nFonte 01");
  assertJsonEqual(blocosLegados.dotacaoBlocos, blocos);
});

test("mapearFormularioAdmin mantém integralmente listas longas de itens e aceita dados legados", () => {
  const itens = Array.from({ length: 250 }, (_, indice) => ({
    numero: indice + 1,
    descricao: "Descrição extensa do item " + (indice + 1),
    un: "UN",
    qtd: 2,
    valor: 10,
  }));
  const dados = mapearFormularioAdmin({
    "{{ITENS}}": JSON.stringify(itens),
    "{{OBJETO}}": "Objeto legado",
    "{{CRITERIOS}}": "GLOBAL",
    "{{PAC}}": "Previsto no PAC",
    "{{PAGAMENTO}}": "Pagamento será efetuado mensalmente.",
    "{{VIGENCIA}}": "30 Dias",
  });

  assert.equal(dados.itens.length, 250);
  assert.equal(dados.itens[249].descricao, "Descrição extensa do item 250");
  assert.equal(dados.itens[249].id, "admin-item-250");
  assertJsonEqual(dados.lotes, []);
  assert.equal(dados.criterio, "GLOBAL");
  assert.equal(dados.pac, "SIM");
  assert.equal(dados.pagamentoTipo, "MENSALMENTE");
  assert.equal(dados.vigenciaNum, 30);
  assert.equal(dados.vigenciaUnidade, "Dias");
});


test("mapearFormularioAdmin preserva contatos estruturados e aceita o campo legado", () => {
  const secretaria = "Secretaria de Saúde";
  const esperados = [
    { email: "saude@example.com", tel: "(17) 3693-1101" },
    { email: "responsavel@example.com", tel: "(17) 2222-3333" },
  ];

  const estruturados = mapearFormularioAdmin({
    "{{SECRETARIAS}}": secretaria,
    contatosSecretarias: { [secretaria]: esperados },
  });
  assertJsonEqual(estruturados.contatosSecretarias[secretaria], esperados);

  const legado = mapearFormularioAdmin({
    "{{SECRETARIAS}}": secretaria,
    CONTATOS_SECRETARIAS: secretaria + " (saude@example.com - (17) 3693-1101, responsavel@example.com - (17) 2222-3333)",
  });
  assertJsonEqual(legado.contatosSecretarias[secretaria], esperados);
});

test("normalizarDotacaoFormulario restaura dotação objeto e blocos ao importar JSON", () => {
  const imagem = "data:image/png;base64,QUFBQQ==";
  const blocos = [
    { tipo: "texto", texto: "Ficha 10" },
    { tipo: "imagem", imagemBase64: imagem },
    { tipo: "texto", texto: "Fonte 01" },
  ];

  const objeto = normalizarDotacaoFormulario({
    dotacao: { tipo: "texto", texto: "Ficha 20 - Tesouro" },
    dotacaoBlocos: [],
  });
  assert.equal(objeto.dotacao, "Ficha 20 - Tesouro");
  assertJsonEqual(objeto.dotacaoBlocos, [
    { tipo: "texto", texto: "Ficha 20 - Tesouro" },
  ]);

  const aninhada = normalizarDotacaoFormulario({
    dotacao: { blocks: blocos },
    dotacaoBlocos: [],
  });
  assert.equal(aninhada.dotacao, "Ficha 10\nFonte 01");
  assertJsonEqual(aninhada.dotacaoBlocos, blocos);

  const legado = normalizarDotacaoFormulario({
    dotacao: "Ficha 30\nFonte 02",
    dotacaoBlocos: [],
  });
  assert.equal(legado.dotacao, "Ficha 30\nFonte 02");
  assertJsonEqual(legado.dotacaoBlocos, [
    { tipo: "texto", texto: "Ficha 30\nFonte 02" },
  ]);

  const desconhecida = normalizarDotacaoFormulario({ dotacao: { qualquer: "objeto" } });
  assert.equal(desconhecida.dotacao, "");
  assertJsonEqual(desconhecida.dotacaoBlocos, []);
  assert.notEqual(desconhecida.dotacao, "[object Object]");
});


test("mapearFormularioAdmin preserva critério LOTE mesmo sem composição de lotes", () => {
  const semCampo = mapearFormularioAdmin({
    "{{CRITERIOS}}": "LOTE",
    "{{ITENS}}": JSON.stringify([{ numero: 1, descricao: "Papel A4", un: "RESMA", qtd: 10 }]),
  });
  assert.equal(semCampo.criterio, "LOTE");
  assertJsonEqual(semCampo.lotes, []);

  const campoVazio = mapearFormularioAdmin({
    "{{CRITERIOS}}": "LOTE",
    LOTES_DADOS: "[]",
    "{{ITENS}}": JSON.stringify([{ numero: 1, descricao: "Papel A4", un: "RESMA", qtd: 10 }]),
  });
  assert.equal(campoVazio.criterio, "LOTE");
  assertJsonEqual(campoVazio.lotes, []);
});

test("mapearFormularioAdmin respeita critério explícito e infere lote apenas em dados legados", () => {
  const itens = [{ numero: 1, descricao: "Papel A4", lote: "Material de expediente" }];
  const legado = mapearFormularioAdmin({ "{{ITENS}}": JSON.stringify(itens) });
  assert.equal(legado.criterio, "LOTE");
  assertJsonEqual(legado.lotes, [{ id: "legado:material de expediente", nome: "Material de expediente" }]);

  const explicitoGlobal = mapearFormularioAdmin({
    "{{CRITERIOS}}": "GLOBAL",
    "{{ITENS}}": JSON.stringify(itens),
    LOTES_DADOS: JSON.stringify([{ nome: "Material de expediente", itens }]),
  });
  assert.equal(explicitoGlobal.criterio, "GLOBAL");
});
