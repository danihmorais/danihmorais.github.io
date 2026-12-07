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

function recuperarDotacao(dados: Record<string, unknown>) {
  const valorDotacao = texto(dados["{{DOTACAO}}"]);
  const blocos: Array<{ tipo: "texto" | "imagem"; texto?: string; imagemBase64?: string }> = [];
  let linhasTexto: string[] = [];

  const salvarTexto = () => {
    if (linhasTexto.length) blocos.push({ tipo: "texto", texto: linhasTexto.join("\n") });
    linhasTexto = [];
  };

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
    dotacao: dotacao || (blocos.length ? "" : valorDotacao),
    dotacaoBlocos: blocos,
    caminhoImagemDotacao: blocos.some((bloco) => bloco.tipo === "imagem") ? "" : imagemLegada,
  };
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

  return {
    objeto: texto(dadosUsuario["{{OBJETO}}"]),
    necessidade: texto(dadosUsuario["{{NECESSIDADE}}"]),
    itens,
    lotes,
    amostra: valorSim(dadosUsuario["{{AMOST}}"]),
    vistoria: valorSim(dadosUsuario["{{VIST}}"]),
    execucao: texto(dadosUsuario.RAW_EXECUCAO || dadosUsuario["{{EXECUCAO}}"]),
    secretarias,
    contatosSecretarias,
    gestores,
    fiscais,
    instrumento: texto(dadosUsuario["{{INSTRUMENTO}}"]) || "CONTRATO",
    prorrogar: valorSim(dadosUsuario["{{PRORROGA}}"]),
    meepp: texto(dadosUsuario["{{ME_EPP}}"]) || "SIM",
    criterio: lotes.length ? "LOTE" : (texto(dadosUsuario["{{CRITERIOS}}"]) === "LOTE" ? "ITEM" : texto(dadosUsuario["{{CRITERIOS}}"]) || "ITEM"),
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
