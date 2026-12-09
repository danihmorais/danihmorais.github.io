export interface ItemCotacaoPdf {
  numero: number;
  descricao: string;
  qtd: number;
  un: string;
  valor: number;
}

const normalizarLinha = (valor: string) =>
  String(valor || "")
    .replace(/\u00a0/g, " ")
    .replace(/\s+/g, " ")
    .trim();

const parseNumeroBrasileiro = (valor: string) => {
  const texto = String(valor || "")
    .replace(/[^\d,.-]/g, "")
    .replace(/\.(?=\d{3}(?:\D|$))/g, "")
    .replace(",", ".");
  return Number(texto) || 0;
};

export const extrairObjetoCotacaoPdf = (texto: string) => {
  const linhas = texto.split(/\r?\n/).map(normalizarLinha);
  const indice = linhas.findIndex((linha) => /Relatório de Cotação:/i.test(linha));
  if (indice < 0) return "";

  const partes: string[] = [];
  const inicial = linhas[indice].match(/Relatório de Cotação:\s*(.+)$/i)?.[1]?.trim();
  if (inicial) partes.push(inicial);

  for (const linha of linhas.slice(indice + 1)) {
    if (!linha || /^Pesquisa realizada entre\b/i.test(linha)) break;
    partes.push(linha);
  }

  return normalizarLinha(partes.join(" "));
};

export const extrairNumerosItensCotacaoPdf = (texto: string): number[] => {
  const numeros = texto
    .split(/\r?\n/)
    .map(normalizarLinha)
    .map((linha) => linha.match(/^(\d+)\)\s*/)?.[1])
    .filter((numero): numero is string => Boolean(numero))
    .map(Number);
  return [...new Set(numeros)];
};

export const parseRelatorioCotacaoPdf = (texto: string): ItemCotacaoPdf[] => {
  const linhas = texto
    .split(/\r?\n/)
    .map(normalizarLinha)
    .filter(Boolean);

  const inicioTabela = linhas.findIndex((linha) => /^Item\s+Preços/i.test(linha));
  if (inicioTabela < 0) {
    throw new Error("Tabela-resumo da cotação não encontrada. O PDF deve seguir o padrão do Banco de Preços.");
  }

  const itensBrutos: Array<{ numero: number; linhas: string[] }> = [];
  let atual: { numero: number; linhas: string[] } | null = null;
  for (const linha of linhas.slice(inicioTabela + 1)) {
    if (/^Detalhamento dos Itens/i.test(linha)) break;
    const inicio = linha.match(/^(\d+)\)\s*(.*)$/);
    if (inicio) {
      if (atual) itensBrutos.push(atual);
      atual = { numero: Number(inicio[1]), linhas: [inicio[2]] };
    } else if (atual && !/^(?:Relatório|Pesquisa realizada entre|Total Geral|Valor Global:|Código Validação:|https?:\/\/)/i.test(linha) && !/^\d+\s*\/\s*\d+$/.test(linha)) {
      atual.linhas.push(linha);
    }
  }
  if (atual) itensBrutos.push(atual);

  const itens: ItemCotacaoPdf[] = [];
  const regexItem =
    /^(.*)\s+(\d+)\s+(\d+(?:[\.,]\d+)?)\s+(.+?)\s+R\$\s*([\d.]+,\d{2})\s*(?:\([^)]*\)\s*)?[-–—]\s+R\$\s*([\d.]+,\d{2})(?:\s+R\$\s*[\d.]+,\d{2})?/i;

  for (const item of itensBrutos) {
    const linha = normalizarLinha(item.linhas.join(" "));
    const match = linha.match(regexItem);
    if (!match) continue;
    const complementoDescricao = linha.slice(match[0].length).trim();
    const descricao = normalizarLinha([match[1], complementoDescricao].filter(Boolean).join(" "));
    const qtd = parseNumeroBrasileiro(match[3]);
    const valor = parseNumeroBrasileiro(match[5]);
    if (!descricao || qtd <= 0 || valor <= 0) continue;
    itens.push({
      numero: item.numero,
      descricao,
      qtd,
      un: match[4].trim(),
      valor,
    });
  }

  if (itens.length === 0) {
    throw new Error("Nenhum item da tabela-resumo foi identificado no PDF.");
  }

  return itens;
};
