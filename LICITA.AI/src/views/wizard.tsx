import React, { useContext, useEffect, useRef, useState, useCallback } from "react";
import { useToast } from "../components/toast";
import Step1 from "./steps/step1";
import Step2 from "./steps/step2";
import Step3 from "./steps/step3";
import Step4 from "./steps/step4";
import Step5 from "./steps/step5";
import PromptModal from "../components/promptModal";
import ConfirmDialog from "../components/ConfirmDialog";
import AdminPedidosModal from "../components/AdminPedidosModal";
import QueueDeliveryPanel from "../components/QueueDeliveryPanel";
import { ThemeContext } from "../context/ThemeContext";
import {
  carregarConfiguracaoMunicipal,
  cancelarFilaFasePreparatoria,
  gerarFasePreparatoria,
  salvarAcompanhamentoJob,
  recuperarAcompanhamentoJob,
  limparAcompanhamentoJob,
  type AdminFormularioPedido,
  type DocumentosReferenciaUpload,
  type FasePreparatoriaJob,
} from "../api";
import { criarDadosTeste, TipoTesteContratacao } from "../utils/dadosTeste";
import type { ConfigMunicipalPublica } from "../utils/configMunicipal";
import { obterLotes, distribuicaoLotesValida } from "../utils/lotes";
import { mapearFormularioAdmin, normalizarDotacaoFormulario } from "../utils/adminFormulario";

function criarDadosIniciais(): Record<string, any> {
  return {
    objeto: "",
    necessidade: "",
    itens: [],
    lotes: [],
    amostra: false,
    vistoria: false,
    execucao: "",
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

function rotuloEtapa(chave?: string): string {
  const nomes: Record<string, string> = {
    AGUARDANDO_FILA: "Aguardando na fila",
    AUDITORIA_MARCAS: "Auditoria de marcas",
    CONSULTA_HABILITACAO: "Pesquisa do objeto e da habilitação",
    PAGAMENTO_ETAPAS: "Revisão das condições de pagamento",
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

function rotuloStatusPedido(status?: string, cancelRequested = false): string {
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

function pendenciasEtapa(indice: number, dados: any): string[] {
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
      return faltas;
    }
    case 1: return String(dados.execucao || "").trim() ? [] : ["condições de execução"];
    case 2:
      return (Array.isArray(dados.secretarias) && dados.secretarias.length && dados.secretarias.every((secretaria: string) => Array.isArray(dados.contatosSecretarias?.[secretaria]) && dados.contatosSecretarias[secretaria].length))
        ? [] : ["ao menos uma unidade e seus contatos"];
    case 3: return (Array.isArray(dados.gestores) && dados.gestores.length && Array.isArray(dados.fiscais) && dados.fiscais.length) ? [] : ["gestores e fiscais"];
    case 4: return etapaValida(4, dados) ? [] : ["configurações obrigatórias, dotação, pagamento ou vigência de até 365 dias"];
    default: return ["campos obrigatórios"];
  }
}

const etapas = [
  { titulo: "Objeto e itens", descricao: "Informe o objeto da contratação, a justificativa da demanda e os itens." },
  { titulo: "Execução", descricao: "Defina as condições de execução, os prazos e os requisitos de qualidade." },
  { titulo: "Unidades", descricao: "Selecione as unidades demandantes e cadastre seus contatos." },
  { titulo: "Responsáveis", descricao: "Informe os gestores e fiscais do contrato." },
  { titulo: "Configurações finais", descricao: "Revise as regras da contratação, o pagamento e a dotação orçamentária." },
];

function etapaValida(indice: number, dados: any): boolean {
  switch (indice) {
    case 0:
      return Boolean(String(dados.objeto || "").trim() && String(dados.necessidade || "").trim() &&
        Array.isArray(dados.itens) && dados.itens.length > 0 &&
        dados.itens.every((item: any) => String(item?.descricao || "").trim() && Number(item.qtd) > 0 && Number(item.valor) > 0 && String(item.un || "").trim()) &&
        (obterLotes(dados).length === 0 || distribuicaoLotesValida(dados)));
    case 1:
      return Boolean(String(dados.execucao || "").trim());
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

export default function Wizard() {
  const [configMunicipalAtiva, setConfigMunicipalAtiva] = useState<ConfigMunicipalPublica | null>(null);
  const [etapaAtual, setEtapaAtual] = useState(0);
  const [maiorEtapaAlcancada, setMaiorEtapaAlcancada] = useState(0);
  const [tentouAvancar, setTentouAvancar] = useState(false);
  const [dados, setDados] = useState<any>(criarDadosIniciais);
  const [carregando, setCarregando] = useState(false);
  const [statusTexto, setStatusTexto] = useState("Iniciando...");
  const [erroMsg, setErroMsg] = useState<string | null>(null);
  const [geracaoSucesso, setGeracaoSucesso] = useState(false);
  const [jobAgendado, setJobAgendado] = useState<FasePreparatoriaJob | null>(null);
  const [jobDetalhe, setJobDetalhe] = useState<any>(null);
  const [cancelandoJob, setCancelandoJob] = useState(false);
  const [erroConsultaJob, setErroConsultaJob] = useState<string | null>(null);
  const [ultimaAtualizacao, setUltimaAtualizacao] = useState<string | null>(null);
  const [emailEnvio, setEmailEnvio] = useState("");
  const [instrucoesEnvio, setInstrucoesEnvio] = useState("");
  const [arquivosEnvio, setArquivosEnvio] = useState<DocumentosReferenciaUpload>({});
  const [adminSessao, setAdminSessao] = useState<{ token: string; expiraEm: number } | null>(null);
  const [rascunhoDisponivel, setRascunhoDisponivel] = useState(false);
  const [rascunhoInicializado, setRascunhoInicializado] = useState(false);
  const [salvamentoConcluido, setSalvamentoConcluido] = useState(false);
  const [rascunhoAviso, setRascunhoAviso] = useState<string | null>(null);
  const [mostrarPromptModal, setMostrarPromptModal] = useState(false);
  const [mostrarAdminPedidos, setMostrarAdminPedidos] = useState(false);
  const [confirmacaoWizard, setConfirmacaoWizard] = useState<{ title: string; message: string; confirmLabel: string; cancelLabel?: string; variant?: "primary" | "danger"; onConfirm: () => void } | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const etapaAnteriorRef = useRef(etapaAtual);
  const beforeUnloadHandlerRef = useRef<((evento: BeforeUnloadEvent) => void) | null>(null);
  const estadoInicialRascunhoRef = useRef<string | null>(null);
  const importDadosRef = useRef<HTMLInputElement>(null);
  const { theme, toggleTheme } = useContext(ThemeContext);
  const isDark = theme === "dark";
  const { showToast } = useToast();
  const atualizarStatusJob = useCallback((status: any) => {
    setJobDetalhe(status);
    setUltimaAtualizacao(new Date().toISOString());
    const estado = String(status?.status || "").toLowerCase();
    if (estado === "sent" || estado === "completed") setStatusTexto("Documentos gerados e enviados por e-mail.");
    else if (estado === "failed") setStatusTexto("O processamento falhou. Consulte o último erro abaixo.");
    else if (estado === "cancelled") setStatusTexto("Solicitação cancelada; nenhum novo envio será iniciado.");
    else setStatusTexto(status?.cancel_requested ? "Cancelamento solicitado; aguardando o fim da etapa atual." : "A solicitação continua em processamento na fila.");
  }, []);
  const dadosPreenchidos = Boolean(
    String(dados.objeto || "").trim() || String(dados.necessidade || "").trim() ||
    (Array.isArray(dados.itens) && dados.itens.length > 0) || String(dados.execucao || "").trim() ||
    (Array.isArray(dados.secretarias) && dados.secretarias.length > 0) ||
    (Array.isArray(dados.gestores) && dados.gestores.length > 0) ||
    (Array.isArray(dados.fiscais) && dados.fiscais.length > 0)
  );
  const validas = etapas.map((_, indice) => etapaValida(indice, dados));
  const statusPedido = jobDetalhe?.cancel_requested && jobDetalhe?.status !== "cancelled"
    ? "cancelling"
    : (jobDetalhe?.status || jobAgendado?.status || "queued");
  const cancelamentoSolicitado = Boolean(jobDetalhe?.cancel_requested || statusPedido === "cancelling");
  const pedidoAindaAtivo = ["queued", "processing", "cancelling"].includes(statusPedido);

  const atualizarEmailEnvio = (valor: string) => {
    setSalvamentoConcluido(false);
    setEmailEnvio(valor);
  };

  const atualizarInstrucoesEnvio = (valor: string) => {
    setSalvamentoConcluido(false);
    setInstrucoesEnvio(valor);
  };

  const atualizarDados = useCallback((novosDados: Partial<any> | ((atual: any) => Partial<any>)) => {
    setSalvamentoConcluido(false);
    setDados((prev: any) => ({ ...prev, ...(typeof novosDados === "function" ? novosDados(prev) : novosDados) }));
  }, []);

  const carregarTeste = (tipo: TipoTesteContratacao) => {
    setDados(criarDadosTeste(tipo) as any);
    setSalvamentoConcluido(false);
    localStorage.removeItem("licita-ai-rascunho-v1");
    setRascunhoDisponivel(false);
    setEtapaAtual(0);
    setMaiorEtapaAlcancada(0);
    setTentouAvancar(false);
    setEmailEnvio("");
    setInstrucoesEnvio("");
    setArquivosEnvio({});
    setMostrarPromptModal(false);
    setCarregando(false);
    setErroMsg(null);
    setGeracaoSucesso(false);
    limparAcompanhamentoJob();
    setJobAgendado(null);
    setJobDetalhe(null);
    setStatusTexto("Teste carregado. Revise as cinco etapas antes de confeccionar.");
  };

  const carregarTestePeloAdmin = (tipo: TipoTesteContratacao) => {
    const carregar = () => {
      carregarTeste(tipo);
      setMostrarAdminPedidos(false);
      showToast("Dados de teste de contratação normal carregados.", "info");
    };
    if (!dadosPreenchidos) {
      carregar();
      return;
    }
    setConfirmacaoWizard({
      title: "Substituir os dados atuais?",
      message: "Carregar dados de teste substituirá o conteúdo preenchido no formulário.",
      confirmLabel: "Carregar dados de teste",
      cancelLabel: "Manter meus dados",
      variant: "danger",
      onConfirm: carregar,
    });
  };
   useEffect(() => {
     let cancelado = false;
     void carregarConfiguracaoMunicipal().then(configuracao => {
       if (!cancelado && configuracao) setConfigMunicipalAtiva(configuracao);
     });
     return () => {
       cancelado = true;
     };
   }, []);

   useEffect(() => {
    // A rolagem deve ocorrer ao trocar de etapa, não na abertura inicial da página.
    if (etapaAnteriorRef.current === etapaAtual) return;
    etapaAnteriorRef.current = etapaAtual;

    const titulo = document.getElementById("wizard-step-title");
    titulo?.scrollIntoView({ block: "start", behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    titulo?.focus({ preventScroll: true });
  }, [etapaAtual]);

  useEffect(() => {
    estadoInicialRascunhoRef.current = JSON.stringify({ dados, etapaAtual, emailEnvio, instrucoesEnvio });
    try {
      const salvo = localStorage.getItem("licita-ai-rascunho-v1");
      if (salvo) {
        const parseado = JSON.parse(salvo);
        if (parseado?.versao === 1 && parseado?.dados && typeof parseado.dados === "object") setRascunhoDisponivel(true);
        else localStorage.removeItem("licita-ai-rascunho-v1");
      }
    } catch {
      localStorage.removeItem("licita-ai-rascunho-v1");
    } finally {
      setRascunhoInicializado(true);
    }
    const acompanhamento = recuperarAcompanhamentoJob();
    if (acompanhamento) {
      setJobAgendado({
        job_id: acompanhamento.job_id,
        status: "processing",
        email: "",
        status_token: acompanhamento.status_token,
        message: "Acompanhamento retomado após recarregar a página.",
      });
      setGeracaoSucesso(true);
      setStatusTexto("Retomando o acompanhamento da solicitação.");
    }
    if (new URLSearchParams(window.location.search).has("admin")) setMostrarAdminPedidos(true);
  }, []);

  useEffect(() => {
    if (!rascunhoInicializado) return;
    const estadoAtual = JSON.stringify({ dados, etapaAtual, emailEnvio, instrucoesEnvio });
    if (rascunhoDisponivel) {
      if (estadoInicialRascunhoRef.current === estadoAtual) return;
      setRascunhoDisponivel(false);
    }
    try {
      if (!dadosPreenchidos && !emailEnvio.trim() && !instrucoesEnvio.trim()) {
        localStorage.removeItem("licita-ai-rascunho-v1");
        setRascunhoAviso(null);
        return;
      }
      const dadosSemImagem = {
        ...dados,
        caminhoImagemDotacao: "",
        dotacaoBlocos: (Array.isArray(dados.dotacaoBlocos) ? dados.dotacaoBlocos : [])
          .filter((bloco: any) => bloco?.tipo !== "imagem")
          .map((bloco: any) => ({ tipo: "texto", texto: String(bloco.texto || "") })),
      };
      const conteudo = JSON.stringify({ versao: 1, dados: dadosSemImagem, etapaAtual: Math.min(4, etapaAtual), emailEnvio, instrucoesEnvio, salvoEm: new Date().toISOString() });
      if (conteudo.length > 180_000) {
        setRascunhoAviso("O preenchimento atual ultrapassa o limite de armazenamento do navegador. O salvamento automático está suspenso; use Exportar para guardar os dados. A última versão salva foi preservada.");
        return;
      }
      localStorage.setItem("licita-ai-rascunho-v1", conteudo);
      setRascunhoAviso(null);
      estadoInicialRascunhoRef.current = estadoAtual;
    } catch {
      setRascunhoAviso("Não foi possível salvar automaticamente neste navegador. Verifique o espaço disponível ou use Exportar para guardar os dados.");
    }
  }, [dados, dadosPreenchidos, etapaAtual, emailEnvio, instrucoesEnvio, rascunhoInicializado, rascunhoDisponivel]);

  useEffect(() => {
    if (!dadosPreenchidos || geracaoSucesso || salvamentoConcluido) return;
    const avisar = (evento: BeforeUnloadEvent) => {
      evento.preventDefault();
      evento.returnValue = "";
    };
    beforeUnloadHandlerRef.current = avisar;
    window.addEventListener("beforeunload", avisar);
    return () => {
      window.removeEventListener("beforeunload", avisar);
      if (beforeUnloadHandlerRef.current === avisar) beforeUnloadHandlerRef.current = null;
    };
  }, [dadosPreenchidos, geracaoSucesso, salvamentoConcluido]);



  const exportarDados = () => {
    try {
      const pacote = {
        tipo: "LICITA_AI_DADOS",
        versao: 1,
        exportadoEm: new Date().toISOString(),
        dados,
        emailEnvio,
        instrucoesEnvio,
        etapaAtual: Math.min(4, etapaAtual),
      };
      const blob = new Blob([JSON.stringify(pacote, null, 2)], { type: "application/json;charset=utf-8" });
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement("a");
      const nomeBase = String(dados.objeto || "dados")
        .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
        .replace(/[^a-zA-Z0-9._-]+/g, "_").replace(/^_+|_+$/g, "") || "dados";
      link.href = url;
      link.download = `licita-ai-${nomeBase}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      showToast("Dados exportados para arquivo JSON. Anexos da etapa final não são incluídos.", "success");
    } catch (erro: any) {
      showToast(erro?.message || "Não foi possível exportar os dados.", "error");
    }
  };

  const preencherFormulario = (
    dadosCarregados: Record<string, any>,
    email: string,
    instrucoes: string,
    etapa = 0,
  ) => {
    setDados({ ...criarDadosIniciais(), ...dadosCarregados });
    setEmailEnvio(email);
    setInstrucoesEnvio(instrucoes);
    setArquivosEnvio({});
    setEtapaAtual(etapa);
    setMaiorEtapaAlcancada(etapa);
    setTentouAvancar(false);
    setSalvamentoConcluido(false);
    setRascunhoDisponivel(false);
    setRascunhoAviso(null);
    setJobAgendado(null);
    setJobDetalhe(null);
    setErroConsultaJob(null);
    setUltimaAtualizacao(null);
    setErroMsg(null);
    setGeracaoSucesso(false);
    setCarregando(false);
    setMostrarPromptModal(false);
    estadoInicialRascunhoRef.current = null;
    limparAcompanhamentoJob();
    localStorage.removeItem("licita-ai-rascunho-v1");
  };

  const carregarPedidoAdminNoFormulario = (formulario: AdminFormularioPedido) => {
    const dadosCarregados = mapearFormularioAdmin(formulario.dados_usuario);
    preencherFormulario(dadosCarregados, formulario.email || "", formulario.instrucoes || "");
    setMostrarAdminPedidos(false);
    showToast("Dados carregados no formulário. Confira as informações e anexe novamente os documentos de referência.", "success");
  };

  const importarDados = async (evento: React.ChangeEvent<HTMLInputElement>) => {
    const arquivo = evento.target.files?.[0];
    evento.target.value = "";
    if (!arquivo) return;
    try {
      const pacote = JSON.parse(await arquivo.text());
      const dadosImportados = pacote?.dados && typeof pacote.dados === "object" ? pacote.dados : pacote;
      if (!dadosImportados || typeof dadosImportados !== "object" || Array.isArray(dadosImportados)) {
        throw new Error("O arquivo selecionado não contém dados válidos do LICITA.AI.");
      }
      const dadosImportadosNormalizados = {
        ...dadosImportados,
        ...normalizarDotacaoFormulario(dadosImportados),
      };
      const etapa = Number.isInteger(pacote?.etapaAtual) ? Math.max(0, Math.min(4, pacote.etapaAtual)) : 0;
      preencherFormulario(
        dadosImportadosNormalizados,
        typeof pacote?.emailEnvio === "string" ? pacote.emailEnvio : "",
        typeof pacote?.instrucoesEnvio === "string" ? pacote.instrucoesEnvio : "",
        etapa,
      );
      showToast("Dados importados com sucesso. Anexe novamente os arquivos da etapa final.", "success");
    } catch (erro: any) {
      showToast(erro?.message || "Não foi possível importar o arquivo JSON.", "error");
    }
  };

  const salvarESair = (): boolean => {
    const estadoAtual = JSON.stringify({ dados, etapaAtual, emailEnvio, instrucoesEnvio });
    if (rascunhoDisponivel && estadoInicialRascunhoRef.current === estadoAtual) {
      showToast("Há um rascunho anterior disponível. Retome-o ou descarte-o antes de sair.", "info");
      return false;
    }

    try {
      const dadosSemImagem = {
        ...dados,
        caminhoImagemDotacao: "",
        dotacaoBlocos: (Array.isArray(dados.dotacaoBlocos) ? dados.dotacaoBlocos : [])
          .filter((bloco: any) => bloco?.tipo !== "imagem")
          .map((bloco: any) => ({ tipo: "texto", texto: String(bloco.texto || "") })),
      };
      const conteudo = JSON.stringify({
        versao: 1,
        dados: dadosSemImagem,
        etapaAtual: Math.min(4, etapaAtual),
        emailEnvio,
        instrucoesEnvio,
        salvoEm: new Date().toISOString(),
      });
      if (conteudo.length > 180_000) {
        const mensagem = "O preenchimento ultrapassa o limite de armazenamento do navegador. O rascunho não foi salvo; use Exportar antes de sair.";
        setRascunhoAviso(mensagem);
        showToast(mensagem, "error");
        return false;
      }
      localStorage.setItem("licita-ai-rascunho-v1", conteudo);
      estadoInicialRascunhoRef.current = estadoAtual;
      setRascunhoDisponivel(false);
      setRascunhoAviso(null);
      const avisar = beforeUnloadHandlerRef.current;
      if (avisar) window.removeEventListener("beforeunload", avisar);
      beforeUnloadHandlerRef.current = null;
      setSalvamentoConcluido(true);
      return true;
    } catch {
      const mensagem = "Não foi possível salvar o preenchimento neste navegador. O formulário continua aberto; use Exportar antes de sair.";
      setRascunhoAviso(mensagem);
      showToast(mensagem, "error");
      return false;
    }
  };

  const restaurarRascunho = () => {
    try {
      const salvo = localStorage.getItem("licita-ai-rascunho-v1");
      const parseado = salvo ? JSON.parse(salvo) : null;
      if (parseado?.versao === 1 && parseado?.dados) {
        setDados(parseado.dados);
        if (typeof parseado.emailEnvio === "string") setEmailEnvio(parseado.emailEnvio);
        if (typeof parseado.instrucoesEnvio === "string") setInstrucoesEnvio(parseado.instrucoesEnvio);
        setSalvamentoConcluido(false);
        setEtapaAtual(Number.isInteger(parseado.etapaAtual) ? Math.max(0, Math.min(4, parseado.etapaAtual)) : 0);
        setMaiorEtapaAlcancada(Number.isInteger(parseado.etapaAtual) ? Math.max(0, Math.min(4, parseado.etapaAtual)) : 0);
      }
    } catch {
      showToast("Não foi possível restaurar o rascunho salvo.", "error");
    }
    setRascunhoDisponivel(false);
    setRascunhoAviso(null);
    estadoInicialRascunhoRef.current = null;
    showToast("Rascunho restaurado. Imagens de dotação e arquivos anexados na etapa final precisam ser anexados novamente.", "info");
  };

  const descartarRascunho = () => {
    try {
      localStorage.removeItem("licita-ai-rascunho-v1");
      setRascunhoDisponivel(false);
      setRascunhoAviso(null);
      estadoInicialRascunhoRef.current = null;
      showToast("Rascunho descartado.", "success");
    } catch {
      showToast("Não foi possível descartar o rascunho neste navegador.", "error");
    }
  };

  const irParaEtapa = (alvo: number) => {
    if (alvo <= etapaAtual) {
      setEtapaAtual(alvo);
      return;
    }
    const primeiraInvalida = validas.slice(0, alvo).findIndex((valida) => !valida);
    if (primeiraInvalida >= 0) {
      setTentouAvancar(true);
      showToast("Conclua a etapa " + (primeiraInvalida + 1) + " antes de avançar.", "info");
      setEtapaAtual(primeiraInvalida);
      setTimeout(() => {
        const invalido = document.querySelector<HTMLElement>("[aria-invalid='true']");
        (invalido || document.querySelector<HTMLElement>(".wizard-form-content input, .wizard-form-content textarea, .wizard-form-content select"))?.focus({ preventScroll: true });
      }, 0);
      return;
    }
    setEtapaAtual(alvo);
    setMaiorEtapaAlcancada((atual) => Math.max(atual, alvo));
  };

  const validarEtapa = () => etapaValida(etapaAtual, dados);

  const avancar = () => {
    setTentouAvancar(true);
    if (!validas[etapaAtual]) {
      showToast("Complete os campos obrigatórios desta etapa antes de continuar.", "info");
      return;
    }
    if (etapaAtual < 4) {
      setEtapaAtual(etapaAtual + 1);
      setMaiorEtapaAlcancada((atual) => Math.max(atual, etapaAtual + 1));
      return;
    }
    const primeiraInvalida = validas.findIndex((valida) => !valida);
    if (primeiraInvalida >= 0) {
      showToast("Conclua a etapa " + (primeiraInvalida + 1) + " antes de confeccionar os documentos.", "info");
      setEtapaAtual(primeiraInvalida);
      return;
    }
    setMostrarPromptModal(true);
  };

  const voltar = () => {
    if (etapaAtual > 0) {
      setEtapaAtual(etapaAtual - 1);
      return;
    }
    const sair = () => {
      const avisar = beforeUnloadHandlerRef.current;
      if (avisar) window.removeEventListener("beforeunload", avisar);
      beforeUnloadHandlerRef.current = null;
      window.location.href = "/";
    };
    if (dadosPreenchidos) {
      setConfirmacaoWizard({
        title: "Sair do formulário?",
        message: "Há dados preenchidos. O sistema tentará salvar o rascunho antes de sair; imagens de dotação e arquivos anexados não serão incluídos.",
        confirmLabel: "Salvar e sair",
        cancelLabel: "Continuar preenchendo",
        variant: "danger",
        onConfirm: () => {
          if (salvarESair()) sair();
        },
      });
      return;
    }
    sair();
  };

  const confeccionarDocumentos = async ({ instrucoes, email, arquivos }: { instrucoes: string; email: string; arquivos: DocumentosReferenciaUpload }) => {
    setMostrarPromptModal(false);
    setCarregando(true);
    setErroMsg(null);
    setGeracaoSucesso(false);
    limparAcompanhamentoJob();
    setJobAgendado(null);
    const quantidadeArquivos = Object.values(arquivos || {}).filter((arquivo): arquivo is File => arquivo instanceof File).length;
    setStatusTexto(quantidadeArquivos > 0
      ? "Processando os documentos de referência e colocando a solicitação na fila..."
      : "Registrando a solicitação e colocando todo o processamento na fila...");

    try {
      const resultado = await gerarFasePreparatoria({
        email,
        instrucoes: instrucoes.trim(),
        dados_usuario: dados,
      }, arquivos);
      setJobAgendado(resultado);
      salvarAcompanhamentoJob(resultado.job_id, resultado.status_token);
      setJobDetalhe({ status: resultado.status, fila_posicao: resultado.fila_posicao, current_stage: "AGUARDANDO_FILA", cancel_requested: false });
      setErroConsultaJob(null);
      setUltimaAtualizacao(new Date().toISOString());
      setStatusTexto("Solicitação registrada. A IA e o envio SMTP serão processados em segundo plano.");
      setGeracaoSucesso(true);
    } catch (erro: any) {
      console.error("Erro ao enfileirar geração:", erro);
      setErroMsg(erro?.message ? String(erro.message) : "Não foi possível colocar a solicitação na fila.");
      setMostrarPromptModal(false);
    } finally {
      setCarregando(false);
    }
  };

  const executarCancelamentoSolicitacao = async () => {
    if (!jobAgendado || !jobAgendado.status_token) return;
    setCancelandoJob(true);
    setErroConsultaJob(null);
    try {
      const resposta = await cancelarFilaFasePreparatoria(jobAgendado.job_id, jobAgendado.status_token);
      setJobDetalhe((atual: any) => ({ ...(atual || {}), status: resposta.status, cancel_requested: resposta.status === "cancelling" }));
      setStatusTexto(resposta.message);
      setUltimaAtualizacao(new Date().toISOString());
      showToast(resposta.message, "info");
    } catch (erro: any) {
      setErroConsultaJob(erro?.message || "Não foi possível cancelar a solicitação.");
    } finally {
      setCancelandoJob(false);
    }
  };

  const solicitarCancelamento = () => {
    if (!jobAgendado || !jobAgendado.status_token) return;
    const status = jobDetalhe?.status || jobAgendado.status;
    const emAndamento = status === "processing" || status === "cancelling";
    setConfirmacaoWizard({
      title: "Cancelar solicitação?",
      message: emAndamento
        ? "A IA não pode ser interrompida no meio de uma etapa. O cancelamento será aplicado ao final da etapa atual e nenhum e-mail será enviado."
        : "O pedido será removido da fila. Nenhum e-mail será enviado.",
      confirmLabel: "Cancelar solicitação",
      cancelLabel: "Continuar processamento",
      variant: "danger",
      onConfirm: () => { void executarCancelamentoSolicitacao(); },
    });
  };

  const voltarAoFormulario = () => {
    limparAcompanhamentoJob();
    setGeracaoSucesso(false);
    setJobAgendado(null);
    setJobDetalhe(null);
    setErroConsultaJob(null);
    setCarregando(false);
    setErroMsg(null);
    setMostrarPromptModal(false);
  };

  const limparParaNovaSolicitacao = () => {
    limparAcompanhamentoJob();
    localStorage.removeItem("licita-ai-rascunho-v1");
    setRascunhoDisponivel(false);
    setSalvamentoConcluido(false);
    setDados(criarDadosIniciais());
    setEtapaAtual(0);
    setMaiorEtapaAlcancada(0);
    setTentouAvancar(false);
    setEmailEnvio("");
    setInstrucoesEnvio("");
    setArquivosEnvio({});
    setJobAgendado(null);
    setJobDetalhe(null);
    setErroConsultaJob(null);
    setUltimaAtualizacao(null);
    setErroMsg(null);
    setGeracaoSucesso(false);
    setMostrarPromptModal(false);
    showToast("Formulário limpo para uma nova solicitação.", "success");
  };

  const novaSolicitacao = () => {
    setConfirmacaoWizard({
      title: "Iniciar nova solicitação?",
      message: "Os dados atuais serão apagados para começar um formulário em branco.",
      confirmLabel: "Limpar e começar",
      cancelLabel: "Manter solicitação atual",
      variant: "danger",
      onConfirm: limparParaNovaSolicitacao,
    });
  };

  const renderizarEtapa = () => {
    switch (etapaAtual) {
      case 0: return <Step1 dados={dados} atualizarDados={atualizarDados} tentouAvancar={tentouAvancar} />;
      case 1: return <Step2 dados={dados} atualizarDados={atualizarDados} />;
      case 2: return <Step3 dados={dados} atualizarDados={atualizarDados} />;
      case 3: return <Step4 dados={dados} atualizarDados={atualizarDados} />;
      case 4: return <Step5 dados={dados} atualizarDados={atualizarDados} tentouAvancar={tentouAvancar} />;
      default: return null;
    }
  };

  if (carregando || erroMsg || geracaoSucesso) {
    const statusFinalFalha = statusPedido === "failed";
    const tituloStatus = erroMsg ? "Não foi possível agendar"
      : carregando ? "Registrando solicitação"
      : statusPedido === "sent" ? "Documentos enviados"
      : statusPedido === "failed" ? "Falha no processamento"
      : statusPedido === "cancelled" ? "Solicitação cancelada"
      : statusPedido === "cancelling" ? "Cancelamento solicitado"
      : "Solicitação colocada na fila";
    return (
      <main className="status-page">
        <div className="status-brand">LICITA.AI</div>
        <section className={"status-content" + (erroMsg || statusFinalFalha ? " status-content-error" : "")} aria-live="polite">
          <div className="status-heading">
            <h1>{tituloStatus}</h1>
            {(carregando || (geracaoSucesso && pedidoAindaAtivo)) && !erroMsg && (
              <span className="status-spinner" aria-hidden="true" />
            )}
          </div>
          <p>{erroMsg ? "Os dados do formulário, o e-mail, as instruções e os anexos foram preservados. Corrija o problema ou tente novamente." : statusTexto}</p>
          {geracaoSucesso && pedidoAindaAtivo && !cancelamentoSolicitado && jobAgendado && (
            <div className="status-queue-note" role="status">
              <strong>Você pode fechar esta janela.</strong> A geração continuará em segundo plano e os documentos serão enviados para <strong>{jobAgendado.email}</strong> assim que o processamento terminar. Não é necessário manter esta página aberta.
            </div>
          )}
          {erroMsg && (
            <div className="status-error-block" role="alert">
              <strong>Detalhes do erro</strong>
              <pre className="status-error-detail">{erroMsg}</pre>
            </div>
          )}
          {geracaoSucesso && !erroMsg && jobAgendado && (
            <>
              <p className={"status-summary status-" + String(statusPedido).toLowerCase()}><strong>Status</strong><span>{rotuloStatusPedido(statusPedido, cancelamentoSolicitado)}</span></p>
              <dl className="job-details">
                {jobAgendado.email && <div><dt>E-mail de destino</dt><dd>{jobAgendado.email}</dd></div>}
                <div><dt>ID da solicitação</dt><dd><code>{jobAgendado.job_id}</code></dd></div>
                <div><dt>Etapa atual</dt><dd>{rotuloEtapa(jobDetalhe?.current_stage)}</dd></div>
                {(typeof (jobDetalhe?.fila_posicao ?? jobAgendado.fila_posicao) === "number" && pedidoAindaAtivo) && (
                  <div><dt>Posição aproximada</dt><dd>{jobDetalhe?.fila_posicao ?? jobAgendado.fila_posicao}º</dd></div>
                )}
                {jobDetalhe?.attempts !== undefined && <div><dt>Tentativas</dt><dd>{jobDetalhe.attempts}{jobDetalhe.max_attempts ? " de " + jobDetalhe.max_attempts : ""}</dd></div>}
                {jobDetalhe?.retry_at && <div><dt>Nova tentativa</dt><dd>{new Date(jobDetalhe.retry_at).toLocaleString("pt-BR")}</dd></div>}
                {ultimaAtualizacao && <div><dt>Atualizado às</dt><dd>{new Date(ultimaAtualizacao).toLocaleTimeString("pt-BR")}</dd></div>}
              </dl>
              {jobDetalhe?.last_error && (statusFinalFalha || jobDetalhe.retry_at) && (
                <div className="status-error-block" role="alert">
                  <strong>Último erro registrado pelo backend</strong>
                  <pre className="status-error-detail">{String(jobDetalhe.last_error)}</pre>
                </div>
              )}
              {erroConsultaJob && <p role="status">{erroConsultaJob}</p>}
              <QueueDeliveryPanel
                jobId={jobAgendado.job_id}
                statusToken={jobAgendado.status_token}
                onStatusChange={atualizarStatusJob}
                onResent={(novo) => {
                  const atualizado: FasePreparatoriaJob = {
                    ...jobAgendado,
                    ...novo,
                    status: "queued",
                    message: "O reenvio foi colocado na fila.",
                  };
                  setJobAgendado(atualizado);
                  salvarAcompanhamentoJob(novo.job_id, novo.status_token);
                  setJobDetalhe({ status: "queued", current_stage: "AGUARDANDO_FILA" });
                  setStatusTexto("O reenvio foi colocado na fila.");
                }}
              />
              <div className="status-actions">
                <button className="button button-secondary" onClick={() => void navigator.clipboard.writeText(jobAgendado.job_id).then(() => showToast("ID copiado.", "success")).catch(() => showToast("Não foi possível copiar o ID.", "error"))}>Copiar ID</button>
                {pedidoAindaAtivo && (
                  <button className="button button-secondary button-danger-outline" onClick={solicitarCancelamento} disabled={cancelandoJob || cancelamentoSolicitado}>
                    {cancelandoJob ? "Cancelando…" : cancelamentoSolicitado ? "Cancelamento solicitado" : "Cancelar solicitação"}
                  </button>
                )}
              </div>
            </>
          )}
          <div className="status-actions">
            {erroMsg && <button className="button button-primary" onClick={() => { setErroMsg(null); setCarregando(false); setMostrarPromptModal(true); }}>Voltar e tentar novamente</button>}
            {geracaoSucesso && <button className="button button-secondary" onClick={voltarAoFormulario}>Voltar ao formulário</button>}
            {geracaoSucesso && <button className="button button-primary" onClick={novaSolicitacao}>Nova solicitação (limpar formulário)</button>}
          </div>
        </section>
      </main>
    );
  }

  const podeAvancar = validarEtapa();
  const etapa = etapas[etapaAtual];

  return (
    <div className="wizard-app">
      <header className="wizard-header">
        <a className="wizard-brand" href="/" aria-label="LICITA.AI — página inicial">LICITA<span>.</span>AI</a>
        {configMunicipalAtiva?.municipio.display && <span className="wizard-municipio">{configMunicipalAtiva.municipio.display}</span>}
        <div className="wizard-header-actions">
          <input ref={importDadosRef} type="file" accept=".json,application/json" hidden onChange={importarDados} />
          <button type="button" className="button button-secondary" onClick={exportarDados} title="Exportar os dados preenchidos para JSON">Exportar</button>
          <button type="button" className="button button-secondary" onClick={() => importDadosRef.current?.click()} title="Importar dados de um arquivo JSON">Importar</button>
          <button
            type="button"
            className="button button-secondary admin-pedidos-trigger"
            onClick={() => setMostrarAdminPedidos(true)}
          >Painel administrativo</button>
          <button
            type="button"
            className="button button-secondary save-exit-trigger"
            onClick={salvarESair}
          >Salvar e Sair</button>
          <button
            type="button"
            className="button button-quiet theme-toggle"
            onClick={toggleTheme}
            title={isDark ? "Ativar tema claro" : "Ativar tema escuro"}
            aria-label={isDark ? "Ativar tema claro" : "Ativar tema escuro"}
          >{isDark ? "Claro" : "Escuro"}</button>
        </div>
      </header>

      <main className="wizard-main">
        {salvamentoConcluido && (
          <div className="save-exit-notice" role="status">
            <p><strong>Preenchimento salvo neste navegador.</strong> Você já pode fechar esta página. Para continuar depois, acesse o LICITA.AI e escolha “Retomar rascunho”. Imagens de dotação e arquivos anexados na etapa final não são armazenados; será necessário anexá-los novamente.</p>
          </div>
        )}
        {rascunhoAviso && (
          <div className="save-exit-notice" role="alert">
            <p>{rascunhoAviso}</p>
          </div>
        )}
        {rascunhoDisponivel && (
          <div className="draft-banner" role="status">
            <p><strong>Há um rascunho salvo.</strong> Imagens de dotação e arquivos anexados na etapa final precisam ser anexados novamente.</p>
            <div>
              <button type="button" className="button button-secondary" onClick={restaurarRascunho}>Retomar rascunho</button>
              <button type="button" className="button button-quiet" onClick={descartarRascunho}>Descartar</button>
            </div>
          </div>
        )}
        <nav className="wizard-stepper" aria-label="Etapas da contratação">
          <ol>
            {etapas.map((item, index) => {
              const bloqueada = index > etapaAtual && !validas.slice(0, index).every(Boolean);
              const pendente = index <= maiorEtapaAlcancada && !validas[index];
              const classe = index === etapaAtual ? "current" : validas[index] ? "completed" : bloqueada ? "locked" : pendente ? "needs-attention" : "";
              return (
                <li key={item.titulo} className={classe}>
                  <button
                    type="button"
                    className="stepper-button"
                    onClick={() => irParaEtapa(index)}
                    aria-current={index === etapaAtual ? "step" : undefined}
                    aria-disabled={bloqueada}
                    aria-label={`Etapa ${index + 1}: ${item.titulo}${validas[index] ? ", válida" : bloqueada ? ", bloqueada" : ", pendente"}`}
                    title={item.titulo}
                  >
                    <span className="stepper-number">{validas[index] && index !== etapaAtual ? "✓" : pendente ? "!" : index + 1}</span>
                    <span className="stepper-label">{item.titulo}</span>
                  </button>
                </li>
              );
            })}
          </ol>
        </nav>

        <section className="wizard-section" aria-labelledby="wizard-step-title">
          <div className="wizard-heading">
            <span className="wizard-step-count">Etapa {etapaAtual + 1} de {etapas.length}</span>
            <h1 id="wizard-step-title" tabIndex={-1}>{etapa.titulo}</h1>
            <p>{etapa.descricao}</p>
          </div>

          <div ref={scrollRef} className="wizard-form-content">
            {renderizarEtapa()}
          </div>

          {tentouAvancar && !podeAvancar && (
            <p className="wizard-validation-hint" role="status">Faltam: {pendenciasEtapa(etapaAtual, dados).join("; ")}.</p>
          )}
          <footer className="wizard-navigation">
            <button type="button" className="button button-secondary" onClick={voltar}>
              {etapaAtual === 0 ? "Sair" : "Voltar"}
            </button>
            <button type="button" className="button button-primary" onClick={avancar} aria-disabled={!podeAvancar}>
              {etapaAtual === 4 ? "Confeccionar documentos" : "Próxima etapa"}
              {etapaAtual !== 4 && <span aria-hidden="true">→</span>}
            </button>
          </footer>
        </section>
      </main>

      <PromptModal
        isOpen={mostrarPromptModal}
        onClose={() => setMostrarPromptModal(false)}
        onConfirm={confeccionarDocumentos}
        texto={instrucoesEnvio}
        onTextoChange={atualizarInstrucoesEnvio}
        email={emailEnvio}
        onEmailChange={atualizarEmailEnvio}
        arquivos={arquivosEnvio}
        onArquivosChange={setArquivosEnvio}
      />
      {mostrarAdminPedidos && (
        <AdminPedidosModal
          onClose={() => setMostrarAdminPedidos(false)}
          sessaoInicial={adminSessao}
          onSessaoChange={setAdminSessao}
          onLoadTestData={carregarTestePeloAdmin}
          onLoadRequest={carregarPedidoAdminNoFormulario}
        />
      )}
      {confirmacaoWizard && (
        <ConfirmDialog
          title={confirmacaoWizard.title}
          message={confirmacaoWizard.message}
          confirmLabel={confirmacaoWizard.confirmLabel}
          cancelLabel={confirmacaoWizard.cancelLabel}
          variant={confirmacaoWizard.variant}
          onCancel={() => setConfirmacaoWizard(null)}
          onDismiss={() => setConfirmacaoWizard(null)}
          onConfirm={() => {
            const confirmar = confirmacaoWizard.onConfirm;
            setConfirmacaoWizard(null);
            confirmar();
          }}
        />
      )}
    </div>
  );
}
