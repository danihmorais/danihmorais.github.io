import { obterLotes, distribuicaoLotesValida } from "../utils/lotes";

export function criarDadosIniciais(): Record<string, any> {
  return {
    objeto: "",
    necessidade: "",
    itens: [],
    lotes: [],
    origemPesquisaPrecos: "",
    valorEstimadoPreCotacao: "",
    justificativaEstimativaValor: "",
    amostra: false,
    vistoria: false,
    execucao: "",
    localEntregaExecucao: "",
    prazoEntregaExecucao: "",
    duracaoServico: "",
    secretarias: [],
    contatosSecretarias: {},
    gestores: [],
    fiscais: [],
    instrumento: "CONTRATO",
    prorrogar: true,
    meepp: "SIM",
    criterio: "ITEM",
    motivoCriterio: "",
    modalidade: "PREGAO_ELETRONICO",
    motivoModalidade: "",
    pac: "SIM",
    motivoPac: "",
    vigenciaNum: 1,
    vigenciaUnidade: "Meses",
    pagamentoTipo: "CONFORME_ENTREGAS",
    pagamentoEtapas: "",
    prazoRefazimentoDias: 5,
    dotacao: "",
    caminhoImagemDotacao: "",
    dotacaoBlocos: [],
  };
}

export function rotuloEtapa(chave?: string): string {
  const nomes: Record<string, string> = {
    AGUARDANDO_FILA: "Aguardando na fila",
    AUDITORIA_MARCAS: "Auditoria de marcas",
    CONSULTA_HABILITACAO: "Pesquisa do objeto e da habilitação",
    PAGAMENTO_ETAPAS: "Revisão das condições de pagamento",
    GERACAO_DFD: "Geração do DFD",
    GERACAO_ETP: "Geração do ETP",
    GERACAO_TR: "Geração do TR",
    DFD: "Geração do DFD",
    ETP: "Geração do ETP",
    TR: "Geração do TR",
    REVISAO_FINAL: "Revisão final dos documentos",
    REVISAO_DFD: "Revisão do DFD",
    REVISAO_ETP: "Revisão do ETP",
    REVISAO_TR: "Revisão do TR",
    CONTRATACAO_DIRETA: "Geração dos documentos",
    GERACAO_DOCUMENTOS: "Montagem dos documentos",
    ENVIO_EMAIL: "Envio por e-mail",
    FASE_PREPARATORIA: "Geração dos documentos",
  };
  return nomes[String(chave || "").toUpperCase()] || String(chave || "Aguardando atualização").replace(/_/g, " ").toLocaleLowerCase("pt-BR");
}

export function rotuloStatusPedido(status?: string, cancelRequested = false): string {
  if (cancelRequested && status !== "cancelled") return "Cancelamento solicitado";
  const nomes: Record<string, string> = {
    queued: "Na fila",
    processing: "Processando",
    sent: "Concluído",
    completed: "Concluído",
    failed: "Falha",
    cancelled: "Cancelado",
    cancelling: "Cancelando",
    retrying: "Nova tentativa agendada",
    unavailable: "Registro indisponível",
  };
  return nomes[String(status || "").toLowerCase()] || "Status desconhecido";
}

function valorMonetario(valor: unknown): number {
  let texto = String(valor ?? "").trim().replace(/[R$\s]/g, "");
  if (!texto) return 0;
  if (texto.includes(",")) texto = texto.replace(/\./g, "").replace(",", ".");
  else if (/^\d{1,3}(\.\d{3})+$/.test(texto)) texto = texto.replace(/\./g, "");
  const numero = Number(texto);
  return Number.isFinite(numero) ? numero : 0;
}

export function pendenciasEtapa(indice: number, dados: any): string[] {
  switch (indice) {
    case 0: {
      const faltas: string[] = [];
      if (!String(dados.objeto || "").trim()) faltas.push("objeto da contratação");
      if (!String(dados.necessidade || "").trim()) faltas.push("justificativa da demanda");
      if (!Array.isArray(dados.itens) || !dados.itens.length) faltas.push("ao menos um item");
      else if (dados.itens.some((item: any) => !String(item?.descricao || "").trim() || !String(item?.un || "").trim() || !(Number(item.qtd) > 0) || !(Number(item.valor) > 0))) faltas.push("descrição, unidade, quantidade e valor positivo de todos os itens");
      if (obterLotes(dados).length > 0 && !distribuicaoLotesValida(dados)) {
        faltas.push("atribua todos os itens aos lotes e mantenha pelo menos um item em cada lote");
      }
      const origem = String(dados.origemPesquisaPrecos || "").trim().toUpperCase();
      if (!["PNCP", "FORNECEDORES"].includes(origem)) faltas.push("origem da pesquisa de preços");
      if (origem === "FORNECEDORES") {
        if (valorMonetario(dados.valorEstimadoPreCotacao) <= 0) faltas.push("valor global estimado antes da cotação com fornecedores");
        if (!String(dados.justificativaEstimativaValor || "").trim()) faltas.push("justificativa da estimativa global anterior às cotações");
      }
      return faltas;
    }
    case 1: {
      const faltas: string[] = [];
      if (!String(dados.localEntregaExecucao || "").trim()) faltas.push("local(is) de entrega e/ou prestação dos serviços");
      if (!String(dados.prazoEntregaExecucao || "").trim()) faltas.push("prazo de entrega ou início da prestação dos serviços");
      if (String(dados.pagamentoTipo || "").trim().toUpperCase() === "MENSALMENTE" && !String(dados.duracaoServico || "").trim()) {
        faltas.push("duração total dos serviços com prestação mensal");
      }
      if (!String(dados.execucao || "").trim()) faltas.push("condições gerais de execução");
      return faltas;
    }
    case 2:
      return (Array.isArray(dados.secretarias) && dados.secretarias.length && dados.secretarias.every((secretaria: string) => Array.isArray(dados.contatosSecretarias?.[secretaria]) && dados.contatosSecretarias[secretaria].length))
        ? [] : ["ao menos uma unidade e seus contatos"];
    case 3: return (Array.isArray(dados.gestores) && dados.gestores.length && Array.isArray(dados.fiscais) && dados.fiscais.length) ? [] : ["gestores e fiscais"];
    case 4: return etapaValida(4, dados) ? [] : ["configurações obrigatórias, dotação, pagamento ou vigência de até 365 dias"];
    default: return ["campos obrigatórios"];
  }
}

export const etapas = [
  { titulo: "Objeto e itens", descricao: "Informe o objeto da contratação, a justificativa da demanda e os itens." },
  { titulo: "Execução", descricao: "Defina as condições de execução, os prazos e os requisitos de qualidade." },
  { titulo: "Unidades", descricao: "Selecione as unidades demandantes e cadastre seus contatos." },
  { titulo: "Responsáveis", descricao: "Informe os gestores e fiscais do contrato." },
  { titulo: "Configurações finais", descricao: "Revise as regras da contratação, o pagamento e a dotação orçamentária." },
];

export function etapaValida(indice: number, dados: any): boolean {
  switch (indice) {
    case 0: {
      const origem = String(dados.origemPesquisaPrecos || "").trim().toUpperCase();
      const origemValida = ["PNCP", "FORNECEDORES"].includes(origem);
      const estimativaValida = origem !== "FORNECEDORES" || (
        valorMonetario(dados.valorEstimadoPreCotacao) > 0 &&
        String(dados.justificativaEstimativaValor || "").trim()
      );
      return Boolean(String(dados.objeto || "").trim() && String(dados.necessidade || "").trim() &&
        Array.isArray(dados.itens) && dados.itens.length > 0 &&
        dados.itens.every((item: any) => String(item?.descricao || "").trim() && Number(item.qtd) > 0 && Number(item.valor) > 0 && String(item.un || "").trim()) &&
        (obterLotes(dados).length === 0 || distribuicaoLotesValida(dados)) &&
        origemValida && estimativaValida);
    }
    case 1: {
      const mensal = String(dados.pagamentoTipo || "").trim().toUpperCase() === "MENSALMENTE";
      return Boolean(
        String(dados.localEntregaExecucao || "").trim() &&
        String(dados.prazoEntregaExecucao || "").trim() &&
        (!mensal || String(dados.duracaoServico || "").trim()) &&
        String(dados.execucao || "").trim()
      );
    }
    case 2:
      return Array.isArray(dados.secretarias) && dados.secretarias.length > 0 &&
        dados.secretarias.every((secretaria: string) => Array.isArray(dados.contatosSecretarias?.[secretaria]) && dados.contatosSecretarias[secretaria].length > 0);
    case 3:
      return Array.isArray(dados.gestores) && dados.gestores.length > 0 &&
        Array.isArray(dados.fiscais) && dados.fiscais.length > 0;
    case 4: {
      const lotesConfigurados = obterLotes(dados);
      const criterioEfetivo = lotesConfigurados.length > 0 ? "LOTE" : dados.criterio;
      const criterioValido = criterioEfetivo === "ITEM" || (["GLOBAL", "LOTE"].includes(criterioEfetivo) && String(dados.motivoCriterio || "").trim());
      const modalidadeValida = dados.modalidade === "PREGAO_ELETRONICO" || String(dados.motivoModalidade || "").trim();
      const pacValido = dados.pac === "SIM" || String(dados.motivoPac || "").trim();
      const blocos = Array.isArray(dados.dotacaoBlocos) ? dados.dotacaoBlocos : [];
      const dotacaoValida = Boolean(String(dados.dotacao || "").trim() || dados.caminhoImagemDotacao ||
        blocos.some((bloco: any) => (bloco?.tipo === "imagem" && bloco.imagemBase64) || (bloco?.tipo === "texto" && String(bloco.texto || "").trim())));
      const pagamentoValido = dados.pagamentoTipo !== "POR_ETAPAS" || String(dados.pagamentoEtapas || "").trim();
      const prazoValido = Number(dados.prazoRefazimentoDias) >= 1;
      const unidade = String(dados.vigenciaUnidade || "Meses").toLocaleLowerCase("pt-BR");
      const fatorDias = unidade.startsWith("ano") ? 365 : unidade.startsWith("sem") ? 7 : unidade.startsWith("dia") ? 1 : 30;
      const vigenciaDias = Number(dados.vigenciaNum || 0) * fatorDias;
      const vigenciaValida = vigenciaDias > 0 && vigenciaDias <= 365;
      return Boolean(dados.instrumento && criterioValido && modalidadeValida && pacValido && dotacaoValida && pagamentoValido && prazoValido && vigenciaValida);
    }
    default:
      return false;
  }
}
