export function numeroModalidadeValido(valor: string): boolean {
  return /^\d{2,3}\/\d{4}$/.test(valor);
}

export function numeroProcessoValido(valor: string): boolean {
  return numeroModalidadeValido(valor) || /^\d{7}\.\d{3}\.\d{8}\/\d{4}-\d{2}$/.test(valor);
}

export function formatarProcesso(valor: string): string {
  return valor.trim().replace(/^(\d{7})(\d{3})(\d{8})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
}

export function completarAnoProcesso(valor: string): string {
  return /^\d{2,3}$/.test(valor) ? `${valor}/${new Date().getFullYear()}` : valor;
}
