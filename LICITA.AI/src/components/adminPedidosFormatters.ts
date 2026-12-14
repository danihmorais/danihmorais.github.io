export function formatarData(valor?: string | null): string {
  if (!valor) return "—";
  const data = new Date(valor);
  if (Number.isNaN(data.getTime())) return "—";
  return new Intl.DateTimeFormat("pt-BR", {
    dateStyle: "short",
    timeStyle: "medium",
  }).format(data);
}

export function formatarDuracao(segundos?: number | null): string {
  if (segundos === undefined || segundos === null || !Number.isFinite(segundos)) return "—";
  const total = Math.max(0, Math.floor(segundos));
  if (total < 60) return total + " s";
  const horas = Math.floor(total / 3600);
  const minutos = Math.floor((total % 3600) / 60);
  const resto = total % 60;
  if (horas > 0) return horas + " h " + minutos + " min";
  if (minutos > 0) return minutos + " min " + resto + " s";
  return total + " s";
}

export function rotuloStatus(status: string): string {
  switch (status) {
    case "queued": return "Na fila";
    case "processing": return "Processando";
    case "sent":
    case "completed": return "Concluído";
    case "failed": return "Falha";
    case "cancelled": return "Cancelado";
    case "cancelling": return "Cancelando";
    case "retrying": return "Nova tentativa";
    case "unavailable": return "Indisponível";
    default: return status || "Desconhecido";
  }
}

export function rotuloEtapa(status?: string | null): string {
  const nomes: Record<string, string> = {
    AGUARDANDO_FILA: "Aguardando na fila",
    AUDITORIA_MARCAS: "Auditoria de marcas",
    PAGAMENTO_ETAPAS: "Revisão do pagamento por etapas",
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
    FASE_PREPARATORIA: "Geração dos documentos",
    CONTRATACAO_DIRETA: "Geração dos documentos",
    GERACAO_DOCUMENTOS: "Montagem dos documentos",
    ENVIO_EMAIL: "Envio por e-mail",
  };
  return nomes[String(status || "").toUpperCase()] || String(status || "Não iniciada").replace(/_/g, " ");
}

export function ehErroSessao(falha: unknown): boolean {
  return Number((falha as Error & { status?: number })?.status) === 401;
}

export function formatarNomeCampo(chave: string): string {
  return chave
    .replace(/[{}]/g, "")
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLocaleLowerCase("pt-BR")
    .replace(/^./, (letra) => letra.toLocaleUpperCase("pt-BR"));
}

export function resumirValor(valor: unknown, chave = ""): string {
  if (valor === null || valor === undefined || valor === "") return "—";
  if (chave.includes("DOTACAO") || chave.includes("DOTAÇÃO")) {
    const texto = String(valor);
    const imagensJaSanitizadas = Number(texto.match(/(\d+)\s+imagem\(ns\)/i)?.[1] || 0);
    const imagensMarcadas = (texto.match(/__IMG__/g) || []).length + (texto.startsWith("data:image/") ? 1 : 0);
    const imagens = Math.max(imagensJaSanitizadas, imagensMarcadas);
    const temTexto = texto.includes("texto:") || texto.split(/\r?\n/).some((linha) => linha.trim() && !linha.trim().startsWith("__IMG__") && !linha.trim().startsWith("data:image/"));
    return [imagens ? `${imagens} imagem(ns)` : "", temTexto ? "texto" : ""].filter(Boolean).join(" + ") || "Não informado";
  }
  if (typeof valor === "boolean") return valor ? "Sim" : "Não";
  if (typeof valor === "object") return Array.isArray(valor) ? `${valor.length} registro(s)` : Object.entries(valor as Record<string, unknown>).map(([nome, item]) => `${nome}: ${String(item ?? "—")}`).join("; ");
  const texto = String(valor);
  if (texto.startsWith("__IMG__") || texto.startsWith("data:image/")) return "[imagem anexada]";
  return texto.length > 700 ? texto.slice(0, 700) + "… [conteúdo abreviado]" : texto;
}

export function chaveInterna(chave: string): boolean {
  const limpa = chave.replace(/[{}]/g, "").toUpperCase();
  return ["ITENS_NOMES", "GESTORES_DADOS", "FISCAIS_DADOS", "PAGAMENTO_ETAPAS_RAW", "CAMINHO_IMAGEM_DOTACAO", "CONTATOS_SECRETARIAS"].includes(limpa)
    || limpa.startsWith("RAW_") || limpa.startsWith("__");
}

export function lerItens(valor: unknown): any[] {
  if (Array.isArray(valor)) return valor;
  if (typeof valor !== "string") return [];
  try {
    const itens = JSON.parse(valor.replace(/^__TABLE__/, ""));
    return Array.isArray(itens) ? itens : [];
  } catch {
    return [];
  }
}

export function moeda(valor: unknown): string {
  const numero = Number(valor);
  return Number.isFinite(numero) ? numero.toLocaleString("pt-BR", { style: "currency", currency: "BRL" }) : "—";
}
