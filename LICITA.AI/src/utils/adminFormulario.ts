const SECRETARIAS_DISPONIVEIS = [
  "Gabinete do Prefeito",
  "Fundo Social de Solidariedade",
  "Secretaria de Administração",
  "Secretaria de Educação, Cultura, Esporte e Lazer",
  "Secretaria de Desenvolvimento e Promoção Social",
  "Secretaria de Saúde",
  "Secretaria de Obras e Serviços Públicos",
  "Secretaria de Agricultura, Meio Ambiente, Industria e Comércio",
];

function texto(valor: unknown): string {
  return valor === null || valor === undefined ? "" : String(valor);
}

function formatarEstimativaFormulario(valor: unknown): string {
  const bruto = texto(valor).trim().replace(/[R$\s]/g, "");
  const normalizado = bruto.includes(",")
    ? bruto.replace(/\./g, "").replace(",", ".")
    : bruto;
  const numero = Number(normalizado);
  return Number.isFinite(numero) && numero > 0
    ? new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(numero)
    : texto(valor);
}

function lerArrayJson(valor: unknown): any[] {
  if (Array.isArray(valor)) return valor;
  try {
    const convertido = JSON.parse(texto(valor).replace(/^__TABLE__/, ""));
    return Array.isArray(convertido) ? convertido : [];
  } catch {
    return [];
  }
}

function valorSim(valor: unknown): boolean {
  return ["SIM", "S", "TRUE", "1", "YES"].includes(texto(valor).trim().toUpperCase());
}

function normalizarNome(valor: string): string {
  return valor.trim().toLocaleLowerCase("pt-BR");
}

function recuperarSecretarias(valor: unknown): string[] {
  const bruto = texto(valor);
  return SECRETARIAS_DISPONIVEIS
    .map((nome) => ({ nome, indice: bruto.indexOf(nome) }))
    .filter((item) => item.indice >= 0)
    .sort((a, b) => a.indice - b.indice)
    .map((item) => item.nome);
}

function recuperarContatos(valor: unknown, secretarias: string[]): Record<string, Array<{ email: string; tel: string }>> {
  const contatos: Record<string, Array<{ email: string; tel: string }>> = {};

  if (valor && typeof valor === "object" && !Array.isArray(valor)) {
    const origem = valor as Record<string, unknown>;
    for (const secretaria of secretarias) {
      const lista = origem[secretaria];
      if (!Array.isArray(lista)) continue;
      contatos[secretaria] = lista
        .map((contato: any) => ({
          email: texto(contato?.email).trim(),
          tel: texto(contato?.tel).trim(),
        }))
        .filter((contato) => contato.email || contato.tel);
    }
    return contatos;
  }

  const bruto = texto(valor);
  for (const secretaria of secretarias) {
    const inicio = bruto.indexOf(secretaria + " (");
    if (inicio < 0) continue;
    const inicioConteudo = inicio + secretaria.length + 2;
    const proximaSecretaria = bruto.indexOf(" | ", inicioConteudo);
    const fim = proximaSecretaria < 0 ? bruto.length : proximaSecretaria;

    const lista = bruto.slice(inicioConteudo, fim).replace(/\)\s*$/, "").trim();
    contatos[secretaria] = lista
      ? lista.split(/,\s*/).map((registro) => {
          const separador = registro.indexOf(" - ");
          if (separador >= 0) {
            return {
              email: registro.slice(0, separador).trim(),
              tel: registro.slice(separador + 3).trim(),
            };
          }
          const parte = registro.trim();
          return parte.includes("@") ? { email: parte, tel: "" } : { email: "", tel: parte };
        }).filter((contato) => contato.email || contato.tel)
      : [];
  }

  return contatos;
}

type BlocoDotacao = { tipo: "texto" | "imagem"; texto?: string; imagemBase64?: string };

function lerBlocosDotacao(valor: unknown): BlocoDotacao[] | null {
  let origem: unknown[] | null = null;

  if (Array.isArray(valor)) {
    origem = valor;
  } else if (valor && typeof valor === "object") {
    const registro = valor as Record<string, unknown>;
    const blocosAninhados = registro.blocos ?? registro.blocks ?? registro.dotacaoBlocos ?? registro.dotacao_blocos;
    if (Array.isArray(blocosAninhados)) {
      origem = blocosAninhados;
    } else if (
      ["tipo", "type", "texto", "text", "conteudo", "content", "imagemBase64", "imagem_base64", "base64", "src"]
        .some((chave) => chave in registro)
    ) {
      origem = [registro];
    }
  }

  if (!origem) return null;

  const blocos: BlocoDotacao[] = [];
  for (const item of origem) {
    if (typeof item === "string") {
      if (item) blocos.push({ tipo: "texto", texto: item });
      continue;
    }
    if (!item || typeof item !== "object" || Array.isArray(item)) continue;

    const registro = item as Record<string, unknown>;
    const tipo = texto(registro.tipo ?? registro.type).trim().toLowerCase();
    const imagem = registro.imagemBase64 ?? registro.imagem_base64 ?? registro.base64 ?? registro.src;
    if ((tipo === "imagem" || tipo === "image") && typeof imagem === "string" && imagem) {
      blocos.push({ tipo: "imagem", imagemBase64: imagem });
      continue;
    }

    const conteudo = registro.texto ?? registro.text ?? registro.conteudo ?? registro.content ?? registro.valor ?? registro.value;
    if (typeof conteudo === "string" && conteudo) {
      blocos.push({ tipo: "texto", texto: conteudo });
      continue;
    }

    if (typeof imagem === "string" && imagem) {
      blocos.push({ tipo: "imagem", imagemBase64: imagem });
    }
  }

  return blocos;
}

function recuperarDotacao(dados: Record<string, unknown>) {
  const valorOriginal = dados["{{DOTACAO}}"];
  const blocosAlternativos = lerBlocosDotacao(dados.dotacaoBlocos);
  const valorAlternativo = blocosAlternativos?.length
    ? dados.dotacaoBlocos
    : (dados.dotacao ?? dados.dotacaoBlocos);
  const valorDotacao = valorOriginal === null || valorOriginal === undefined || valorOriginal === ""
    ? valorAlternativo
    : valorOriginal;
  const blocos: BlocoDotacao[] = [];
  let linhasTexto: string[] = [];

  const salvarTexto = () => {
    if (linhasTexto.length) blocos.push({ tipo: "texto", texto: linhasTexto.join("\n") });
    linhasTexto = [];
  };

  const blocosEstruturados = lerBlocosDotacao(valorDotacao);
  if (blocosEstruturados) {
    blocos.push(...blocosEstruturados);
  } else if (typeof valorDotacao === "string") {
    for (const linha of valorDotacao.split("\n")) {
      if (linha.startsWith("__IMG__")) {
        salvarTexto();
        const imagemBase64 = linha.slice("__IMG__".length).trim();
        if (imagemBase64) blocos.push({ tipo: "imagem", imagemBase64 });
      } else {
        linhasTexto.push(linha);
      }
    }
    salvarTexto();
  } else if (typeof valorDotacao === "number" || typeof valorDotacao === "boolean") {
    linhasTexto.push(String(valorDotacao));
    salvarTexto();
  }

  const imagemLegadaMarcada = texto(dados["{{CAMINHO_IMAGEM_DOTACAO}}"]);
  const imagemLegada = imagemLegadaMarcada.startsWith("__IMG__")
    ? imagemLegadaMarcada.slice("__IMG__".length)
    : imagemLegadaMarcada;

  if (!blocos.some((bloco) => bloco.tipo === "imagem") && imagemLegada) {
    blocos.push({ tipo: "imagem", imagemBase64: imagemLegada });
  }

  const dotacao = blocos
    .filter((bloco) => bloco.tipo === "texto")
    .map((bloco) => texto(bloco.texto))
    .join("\n");

  return {
    dotacao: dotacao || (blocos.length ? "" : typeof valorDotacao === "string" ? valorDotacao : ""),
    dotacaoBlocos: blocos,
    caminhoImagemDotacao: blocos.some((bloco) => bloco.tipo === "imagem") ? "" : imagemLegada,
  };
}

export function normalizarDotacaoFormulario(dados: Record<string, unknown>) {
  return recuperarDotacao(dados);
}

function recuperarLotes(dados: Record<string, unknown>, itens: any[]) {
  const lotesInformados = lerArrayJson(dados.LOTES_DADOS);
  const lotes: Array<{ id: string; nome: string }> = [];
  const associarItens = (nome: string, id: string, referencias: any[]) => {
    for (const item of itens) {
      const corresponde = referencias.some((referencia) =>
        String(referencia?.numero ?? "") === String(item?.numero ?? "") &&
        normalizarNome(texto(referencia?.descricao)) === normalizarNome(texto(item?.descricao))
      );
      if (corresponde || normalizarNome(texto(item?.lote)) === normalizarNome(nome)) {
        item.loteId = item.loteId || id;
        item.lote = nome;
      }
    }
  };

  for (const lote of lotesInformados) {
    const nome = texto(lote?.nome).trim();
    if (!nome) continue;
    const referencias = Array.isArray(lote?.itens) ? lote.itens : [];
    const itensRelacionados = itens.filter((item) =>
      referencias.some((referencia: any) =>
        String(referencia?.numero ?? "") === String(item?.numero ?? "") &&
        normalizarNome(texto(referencia?.descricao)) === normalizarNome(texto(item?.descricao))
      )
    );
    const itemComId = itensRelacionados.find((item) => item?.loteId)
      || itens.find((item) => normalizarNome(texto(item?.lote)) === normalizarNome(nome) && item?.loteId);
    const id = texto(itemComId?.loteId) || "legado:" + normalizarNome(nome);
    lotes.push({ id, nome });
    associarItens(nome, id, referencias);
  }

  if (!lotes.length) {
    const vistos = new Set<string>();
    for (const item of itens) {
      const nome = texto(item?.lote).trim();
      if (!nome) continue;
      const chave = normalizarNome(nome);
      if (vistos.has(chave)) continue;
      vistos.add(chave);
      const id = texto(item?.loteId) || "legado:" + chave;
      lotes.push({ id, nome });
      associarItens(nome, id, []);
    }
  }

  return lotes;
}

export function mapearFormularioAdmin(dadosUsuario: Record<string, unknown> = {}): Record<string, any> {
  const itens = lerArrayJson(dadosUsuario["{{ITENS}}"]).map((item, indice) => ({
    ...item,
    id: item?.id ?? "admin-item-" + (indice + 1),
    numero: item?.numero ?? indice + 1,
    descricao: texto(item?.descricao ?? item?.nome),
    un: texto(item?.un ?? item?.unidade),
    qtd: Number(item?.qtd ?? item?.quantidade) || 0,
    valor: Number(item?.valor ?? item?.preco) || 0,
  }));
  const lotes = recuperarLotes(dadosUsuario, itens);
  const secretarias = recuperarSecretarias(dadosUsuario["{{SECRETARIAS}}"]);
  const valorContatos = dadosUsuario["{{CONTATOS_SECRETARIAS}}"] ?? dadosUsuario.CONTATOS_SECRETARIAS ?? dadosUsuario.contatosSecretarias;
  const contatosSecretarias = recuperarContatos(valorContatos, secretarias);
  const gestores = lerArrayJson(dadosUsuario.GESTORES_DADOS);
  const fiscais = lerArrayJson(dadosUsuario.FISCAIS_DADOS);
  const rawPac = texto(dadosUsuario.RAW_PAC || dadosUsuario["{{PAC}}"]);
  const naoPrevisto = /^Não previsto\s*:/i.test(rawPac);
  const motivoPac = naoPrevisto
    ? rawPac.replace(/^Não previsto\s*:/i, "").trim().replace(/^sem justificativa$/i, "")
    : "";
  const vigencia = texto(dadosUsuario["{{VIGENCIA}}"]).match(/^\s*(\d+)\s+(.+?)\s*$/);
  const prazoRefazimento = texto(dadosUsuario["{{PRAZO REFAZIMENTO}}"]).match(/\d+/);
  const tipoPagamento = texto(dadosUsuario.PAGAMENTO_TIPO).trim().toUpperCase();
  const pagamento = texto(dadosUsuario["{{PAGAMENTO}}"]);
  const dotacao = recuperarDotacao(dadosUsuario);
  const criterioInformado = texto(dadosUsuario["{{CRITERIOS}}"]).trim().toUpperCase();
  const criterio = ["ITEM", "GLOBAL", "LOTE"].includes(criterioInformado)
    ? criterioInformado
    : lotes.length
      ? "LOTE"
      : "ITEM";

  return {
    objeto: texto(dadosUsuario["{{OBJETO}}"]),
    necessidade: texto(dadosUsuario["{{NECESSIDADE}}"]),
    itens,
    lotes,
    origemPesquisaPrecos: texto(dadosUsuario.PESQUISA_PRECOS_ORIGEM),
    valorEstimadoPreCotacao: formatarEstimativaFormulario(dadosUsuario.VALOR_ESTIMATIVO_PREVIO),
    justificativaEstimativaValor: texto(dadosUsuario.RAW_JUSTIFICATIVA_ESTIMATIVA_VALOR || dadosUsuario["{{JUSTIFICATIVA_ESTIMATIVA_VALOR}}"]),
    amostra: valorSim(dadosUsuario["{{AMOST}}"]),
    vistoria: valorSim(dadosUsuario["{{VIST}}"]),
    execucao: texto(dadosUsuario.RAW_EXECUCAO || dadosUsuario["{{EXECUCAO}}"]),
    localEntregaExecucao: texto(dadosUsuario.LOCAL_ENTREGA_INFORMADO),
    prazoEntregaExecucao: texto(dadosUsuario.PRAZO_ENTREGA_INFORMADO),
    duracaoServico: texto(dadosUsuario.DURACAO_SERVICO_INFORMADA),
    secretarias,
    contatosSecretarias,
    gestores,
    fiscais,
    instrumento: texto(dadosUsuario["{{INSTRUMENTO}}"]) || "CONTRATO",
    prorrogar: valorSim(dadosUsuario["{{PRORROGA}}"]),
    meepp: texto(dadosUsuario["{{ME_EPP}}"]) || "SIM",
    criterio,
    motivoCriterio: texto(dadosUsuario["{{MOTIVO_CRITERIO}}"]),
    modalidade: texto(dadosUsuario["{{MODALIDADE}}"]) || "PREGAO_ELETRONICO",
    motivoModalidade: texto(dadosUsuario["{{MOTIVO_MODALIDADE}}"]),
    pac: naoPrevisto ? "NAO" : "SIM",
    motivoPac,
    vigenciaNum: vigencia ? Number(vigencia[1]) : 1,
    vigenciaUnidade: vigencia ? vigencia[2] : "Meses",
    pagamentoTipo: ["CONFORME_ENTREGAS", "MENSALMENTE", "POR_ETAPAS"].includes(tipoPagamento)
      ? tipoPagamento
      : (/mensalmente/i.test(pagamento) ? "MENSALMENTE" : "CONFORME_ENTREGAS"),
    pagamentoEtapas: texto(dadosUsuario.PAGAMENTO_ETAPAS_RAW),
    prazoRefazimentoDias: prazoRefazimento ? Math.max(1, Number(prazoRefazimento[0])) : 5,
    ...dotacao,
  };
}
