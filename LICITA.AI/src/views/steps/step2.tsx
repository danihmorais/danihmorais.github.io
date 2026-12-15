import React from "react";

function CampoObrigatorio({ id, label, value, onChange, placeholder, multiline = false, error, required = true }: any) {
  const Campo = multiline ? "textarea" : "input";
  return (
    <div className="step2-field-group">
      <label htmlFor={id} className="step2-field-label">
        {label} {required && <span className="step-required">*</span>}
      </label>
      <Campo
        id={id}
        type={multiline ? undefined : "text"}
        required={required}
        value={value || ""}
        onChange={(e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => onChange(e.target.value)}
        placeholder={placeholder}
        className="step2-structured-field"
        aria-invalid={error || undefined}
        aria-describedby={error ? id + "-error" : undefined}
      />
      {error && <span id={id + "-error"} className="step2-error" role="alert">Este campo é obrigatório.</span>}
    </div>
  );
}

export default function Step2({ dados, atualizarDados, tentouAvancar = false }: any) {
  const mensal = String(dados.pagamentoTipo || "").trim().toUpperCase() === "MENSALMENTE";
  const localInvalido = tentouAvancar && !String(dados.localEntregaExecucao || "").trim();
  const prazoInvalido = tentouAvancar && !String(dados.prazoEntregaExecucao || "").trim();
  const duracaoInvalida = mensal && tentouAvancar && !String(dados.duracaoServico || "").trim();
  const execucaoInvalida = tentouAvancar && !String(dados.execucao || "").trim();

  return (
    <div className="step-form step-form--execution">
      <div className="step-section-heading">
        <h2 className="step2-heading">
          Condições de Execução e Prazos <span className="step-required">*</span>
        </h2>
        <p className="step2-description">
          Informe separadamente os locais e prazos objetivos da contratação. Esses dados serão usados pela IA na redação do DFD, ETP e TR.
        </p>
      </div>

      <div className="step2-required-fields">
        <CampoObrigatorio
          id="step2-local-entrega"
          label="Local(is) de entrega e/ou prestação dos serviços"
          value={dados.localEntregaExecucao}
          onChange={(valor: string) => atualizarDados({ localEntregaExecucao: valor })}
          placeholder="Informe todos os locais. Ex.: Almoxarifado municipal; unidades escolares; endereços específicos..."
          multiline
          error={localInvalido}
        />

        <CampoObrigatorio
          id="step2-prazo-entrega"
          label="Prazo de entrega ou de início da prestação dos serviços"
          value={dados.prazoEntregaExecucao}
          onChange={(valor: string) => atualizarDados({ prazoEntregaExecucao: valor })}
          placeholder="Ex.: em até 10 dias corridos após o recebimento da autorização de fornecimento/serviço."
          error={prazoInvalido}
        />

        {mensal && (
          <CampoObrigatorio
            id="step2-duracao-servico"
            label="Duração total dos serviços (prestação mensal)"
            value={dados.duracaoServico}
            onChange={(valor: string) => atualizarDados({ duracaoServico: valor })}
            placeholder="Ex.: prestação mensal durante 12 meses."
            error={duracaoInvalida}
          />
        )}
      </div>

      <div className="execution-description">
        <label htmlFor="step2-execucao" className="step2-field-label">
          Condições gerais de execução <span className="step-required">*</span>
        </label>
        <textarea
          id="step2-execucao"
          required
          value={dados.execucao || ""}
          aria-label="Condições gerais de execução"
          aria-invalid={execucaoInvalida || undefined}
          aria-describedby={execucaoInvalida ? "step2-execucao-error" : undefined}
          onChange={(e) => atualizarDados({ execucao: e.target.value })}
          placeholder="Descreva a forma de execução, rotina, etapas, recebimento, fiscalização, padrões de qualidade, garantias e demais condições."
          className="step2-execucao-field"
        />
        {execucaoInvalida && <span id="step2-execucao-error" className="step2-error" role="alert">Este campo é obrigatório.</span>}
      </div>

      <div className="execution-options">
        <label className="step2-checkbox-label">
          <input
            type="checkbox"
            checked={Boolean(dados.amostra)}
            onChange={(e) => atualizarDados({ amostra: e.target.checked })}
          />
          Exigir amostra
        </label>

        <label className="step2-checkbox-label">
          <input
            type="checkbox"
            checked={Boolean(dados.vistoria)}
            onChange={(e) => atualizarDados({ vistoria: e.target.checked })}
          />
          Exigir vistoria
        </label>
      </div>
    </div>
  );
}
