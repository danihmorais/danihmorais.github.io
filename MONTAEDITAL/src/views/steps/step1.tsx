import { completarAnoProcesso, formatarProcesso, numeroProcessoValido } from "../../utils/numeroProcesso";
import React from "react";

function anoAtual(): string {
  return String(new Date().getFullYear());
}

function separarNumero(valor: string): { numero: string; ano: string } {
  const limpo = valor.replace(/[^\d/]/g, "");
  const [numero = "", ano = ""] = limpo.split("/");

  return {
    numero: numero.slice(0, 3),
    ano: (ano || anoAtual()).slice(0, 4),
  };
}

function MascaraNumero({
  valor,
  onChange,
}: {
  valor: string;
  onChange: (valor: string) => void;
}) {
  const partes = separarNumero(valor);
  const numeroPreenchido = partes.numero.length > 0;
  const larguraNumero = Math.max(34, partes.numero.length * 8 + 13);

  const atualizarNumero = (novoNumero: string) => {
    const numero = novoNumero.replace(/\D/g, "").slice(0, 3);
    onChange(numero ? `${numero}/${partes.ano}` : "");
  };

  const atualizarAno = (novoAno: string) => {
    const ano = novoAno.replace(/\D/g, "").slice(0, 4);
    onChange(numeroPreenchido ? `${partes.numero}/${ano}` : "");
  };

  return (
    <div
      className="wiz-input"
      style={{
        display: "flex",
        alignItems: "center",
        padding: 0,
        overflow: "hidden",
      }}
    >
      <input
        type="text"
        inputMode="numeric"
        aria-label="Número"
        value={partes.numero}
        onChange={(e) => atualizarNumero(e.target.value)}
        placeholder="XX"
        maxLength={3}
        style={{
          flex: `0 0 ${larguraNumero}px`,
          width: `${larguraNumero}px`,
          boxSizing: "border-box",
          border: "none",
          outline: "none",
          background: "transparent",
          color: "var(--wiz-text)",
          fontSize: "13.5px",
          fontFamily: "inherit",
          padding: "10px 0 10px 13px",
        }}
      />
      <span
        aria-hidden="true"
        style={{
          color: "var(--wiz-text-3)",
          fontSize: "13.5px",
          userSelect: "none",
        }}
      >
        /
      </span>
      <input
        type="text"
        inputMode="numeric"
        aria-label="Ano"
        value={partes.ano}
        onChange={(e) => atualizarAno(e.target.value)}
        maxLength={4}
        style={{
          flex: 1,
          minWidth: 0,
          border: "none",
          outline: "none",
          background: "transparent",
          color: numeroPreenchido ? "var(--wiz-text)" : "var(--wiz-text-3)",
          fontSize: "13.5px",
          fontFamily: "inherit",
          padding: "10px 13px 10px 6px",
        }}
      />
    </div>
  );
}

export default function Step1({ dados, atualizarDados }: any) {
  const handleModalidadeChange = (e: React.ChangeEvent<HTMLSelectElement>) => {
    const val = e.target.value;
    const updates: any = { modalidade: val };

    if (val !== "PREGAO_PRESENCIAL") {
      updates.arquivoMagnetico = false;
    }

    if ((val === "DISPENSA" || val === "DISPENSA_BLL") && dados.instrumento === "ATA") {
      updates.instrumento = "CONTRATO";
    }

    if (val === "LEILAO_ELETRONICO") {
      updates.instrumento = "SEM_CONTRATO";
      updates.criterios = "ITEM";
    } else if (dados.instrumento === "SEM_CONTRATO") {
      updates.instrumento = "CONTRATO";
    }

    atualizarDados(updates);
  };

  return (
    <div className="wiz-view">
      <div className="wiz-card">
        <div className="wiz-card-header">
          <div className="wiz-card-icon">📄</div>
          <div>
            <div className="wiz-card-title">Informações do Processo</div>
            <div className="wiz-card-subtitle">Identificação básica da licitação</div>
          </div>
        </div>
        <div className="wiz-grid-2">
          <div className="wiz-field">
            <label className="wiz-label" htmlFor="numeroProcesso">
              Número do Processo <span className="req-star">*</span>
            </label>
            <input
              id="numeroProcesso"
              className="wiz-input"
              type="text"
              value={dados.numeroProcesso || ""}
              placeholder="42/2026 ou 3549003.429.00000001/2025-24"
              aria-describedby="formatoProcesso"
              onChange={(e) => atualizarDados({ numeroProcesso: formatarProcesso(e.target.value) })}
              onBlur={(e) => {
                const numeroProcesso = completarAnoProcesso(e.target.value);
                if (numeroProcesso !== e.target.value) atualizarDados({ numeroProcesso });
              }}
            />
            <small id="formatoProcesso" className="wiz-card-subtitle">
              {dados.numeroProcesso && !numeroProcessoValido(completarAnoProcesso(dados.numeroProcesso))
                ? "Use 42/2026 ou 3549003.429.00000001/2025-24."
                : "Digite o número ou cole o SEI com ou sem pontuação."}
            </small>
          </div>
          <div className="wiz-field">
            <label className="wiz-label">
              Número da Modalidade <span className="req-star">*</span>
            </label>
            <MascaraNumero
              valor={dados.numeroModalidade || ""}
              onChange={(valor) => atualizarDados({ numeroModalidade: valor })}
            />
          </div>
        </div>
      </div>

      <div className="wiz-card">
        <div className="wiz-card-header">
          <div className="wiz-card-icon">⚖️</div>
          <div>
            <div className="wiz-card-title">Classificação</div>
            <div className="wiz-card-subtitle">Modalidade, critério e instrumento</div>
          </div>
        </div>
        <div className="wiz-grid-3">
          <div className="wiz-field">
            <label className="wiz-label">
              Modalidade <span className="req-star">*</span>
            </label>
            <select
              className="wiz-select"
              value={dados.modalidade || "PREGAO_ELETRONICO"}
              onChange={handleModalidadeChange}
            >
              <option value="PREGAO_ELETRONICO">Pregão Eletrônico</option>
              <option value="PREGAO_PRESENCIAL">Pregão Presencial</option>
              <option value="DISPENSA">Dispensa por E-Mail</option>
              <option value="DISPENSA_BLL">Dispensa Eletrônica BLL</option>
              <option value="LEILAO_ELETRONICO">Leilão Eletrônico</option>
              <option value="CONCORRENCIA_ELETRONICA">Concorrência Eletrônica</option>
            </select>
          </div>
          <div className="wiz-field">
            <label className="wiz-label">
              Critério de Julgamento <span className="req-star">*</span>
            </label>
            <select
              className="wiz-select"
              value={dados.criterios || "ITEM"}
              onChange={(e) => atualizarDados({ criterios: e.target.value })}
              disabled={dados.modalidade === "LEILAO_ELETRONICO"}
            >
              {dados.modalidade === "LEILAO_ELETRONICO" ? (
                <option value="ITEM">Maior Preço por Item</option>
              ) : (
                <>
                  <option value="ITEM">Menor Preço por Item</option>
                  <option value="LOTE">Menor Preço por Lote</option>
                  <option value="GLOBAL">Menor Preço Global</option>
                </>
              )}
            </select>
          </div>
          <div className="wiz-field">
            <label className="wiz-label">
              Instrumento <span className="req-star">*</span>
            </label>
            <select
              className="wiz-select"
              value={dados.instrumento || "CONTRATO"}
              onChange={(e) => atualizarDados({ instrumento: e.target.value })}
              disabled={dados.modalidade === "LEILAO_ELETRONICO"}
            >
              {dados.modalidade === "LEILAO_ELETRONICO" ? (
                <option value="SEM_CONTRATO">Sem contrato</option>
              ) : (
                <>
                  <option value="CONTRATO">Contrato Regular</option>
                  {(dados.modalidade === "DISPENSA" || dados.modalidade === "DISPENSA_BLL") && (
                    <option value="SEM_CONTRATO">Sem contrato</option>
                  )}
                  {!(dados.modalidade === "DISPENSA" || dados.modalidade === "DISPENSA_BLL") && (
                    <option value="ATA">Ata de Registro de Preços</option>
                  )}
                </>
              )}
            </select>
          </div>
        </div>
        <div className="wiz-field" style={{ marginTop: "16px" }}>
          <label
            style={{
              display: "flex",
              alignItems: "flex-start",
              gap: "9px",
              color: "var(--wiz-text-2)",
              fontSize: "13px",
              fontWeight: 600,
              lineHeight: 1.5,
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={!!dados.projetoEngenhariaSemTr}
              onChange={(e) => atualizarDados({
                projetoEngenhariaSemTr: e.target.checked,
                ...(e.target.checked ? { arquivoTr: null } : {}),
              })}
              style={{
                width: "16px",
                height: "16px",
                margin: "2px 0 0",
                flexShrink: 0,
                accentColor: "var(--wiz-accent)",
              }}
            />
            Serviços de Engenharia ou Obras usando Projeto, sem Termo de Referência
          </label>
        </div>
        {dados.modalidade === "PREGAO_PRESENCIAL" && (
          <div className="wiz-toggle-row" style={{ marginTop: "16px" }} onClick={() => atualizarDados({ arquivoMagnetico: !dados.arquivoMagnetico })}>
            <div className="wiz-toggle-info">
              <div className="wiz-toggle-title">Exigir Arquivo Magnético</div>
              <div className="wiz-toggle-desc">Habilita a obrigatoriedade de entrega de mídia digital contendo a proposta.</div>
            </div>
            <div className={`wiz-switch ${dados.arquivoMagnetico ? "on" : ""}`} />
          </div>
        )}
      </div>

      <div className="wiz-card">
        <div className="wiz-card-header">
          <div className="wiz-card-icon">🗓️</div>
          <div>
            <div className="wiz-card-title">Datas e Horários</div>
            <div className="wiz-card-subtitle">Prazos e agendamento da sessão</div>
          </div>
        </div>
        <div className="wiz-grid-2">
          <div className="wiz-field">
            <label className="wiz-label">
              Início Rec. Propostas <span className="req-star">*</span>
            </label>
            <input
              type="date"
              className="wiz-input"
              value={dados.dataRecProp1 || ""}
              onChange={(e) => atualizarDados({ dataRecProp1: e.target.value })}
            />
          </div>
          <div className="wiz-field">
            <label className="wiz-label">
              Data do Edital <span className="req-star">*</span>
            </label>
            <input
              type="date"
              className="wiz-input"
              value={dados.dataEdital || ""}
              onChange={(e) => atualizarDados({ dataEdital: e.target.value })}
            />
          </div>
          <div className="wiz-field">
            <label className="wiz-label">
              Data da Sessão <span className="req-star">*</span>
            </label>
            <input
              type="date"
              className="wiz-input"
              value={dados.dataSessao || ""}
              onChange={(e) => atualizarDados({ dataSessao: e.target.value })}
            />
          </div>
          <div className="wiz-field">
            <label className="wiz-label">
              Horário da Sessão <span className="req-star">*</span>
            </label>
            <input
              type="time"
              className="wiz-input"
              value={dados.horaSessao || ""}
              onChange={(e) => atualizarDados({ horaSessao: e.target.value })}
            />
          </div>
        </div>
      </div>
    </div>
  );
}