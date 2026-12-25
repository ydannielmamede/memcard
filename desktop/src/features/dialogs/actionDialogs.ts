import type { DialogAction, DialogSpec } from "./types";

const PREVIEW_EYEBROW = "PRÉ-VISUALIZAÇÃO  /  NADA APLICADO";
const SWAP_SCAN_RESULT_ID = "2:3155";
const SWAP_DONE_ID = "2:3165";

const cancelAction: DialogAction = {
  label: "Cancelar",
  tone: "default",
  effect: { kind: "close" },
  figmaName: "@close",
};

function applyAction(targetId: string, figmaName: string, requiresConfirmation = false): DialogAction {
  return {
    label: "Aplicar",
    tone: "accent",
    effect: { kind: "openDialog", id: targetId },
    requiresConfirmation,
    figmaName,
  };
}

function previewSections(targets: string, changes: string, backup: string): DialogSpec["blocks"] {
  return [
    { kind: "section", label: "ALVOS AFETADOS", value: targets },
    { kind: "section", label: "MUDANÇAS", value: changes },
    { kind: "section", label: "BACKUP", value: backup },
  ];
}

function hollowKnightConfirm(): NonNullable<DialogSpec["confirmInput"]> {
  return {
    prompt: "△ Digite Hollow Knight para confirmar.",
    expectedValue: "Hollow Knight",
    placeholder: "Digite o nome do jogo",
    helperText: "Use Backspace para reiniciar a confirmação.",
    submitEffect: { kind: "openDialog", id: SWAP_DONE_ID },
  };
}

/**
 * 21 diálogos de ação e confirmação (Wave 1) extraídos fielmente do Figma
 * (fileKey ErLKUiRggvPIDUJjZeUaYu, nós 2:2810–2:3139).
 */
export const actionDialogs: Record<string, DialogSpec> = {
  "2:2810": {
    id: "2:2810",
    name: "Diálogo · Verificar agora",
    scope: "No servidor",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Verificar agora",
    blocks: previewSections(
      "Scanner do servidor · 4 jogos",
      "Catalogar versões novas sem substituir saves ativos.",
      "Snapshot do índice do catálogo antes da varredura."
    ),
    actions: [cancelAction, applyAction(SWAP_SCAN_RESULT_ID, "@swap-scanresult")],
  },
  "2:2826": {
    id: "2:2826",
    name: "Diálogo · Scan manual",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Scan manual",
    blocks: previewSections(
      "Pastas locais configuradas · Aurora",
      "Ler os caminhos e atualizar o índice local. Nenhum save ativo será modificado.",
      "Cópia do índice local anterior à varredura."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:2842": {
    id: "2:2842",
    name: "Diálogo · Sincronizar agora",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Sincronizar agora",
    blocks: previewSections(
      "Aurora · Hollow Knight e Stardew Valley",
      "Enviar novas versões ao catálogo. Celeste fica fora enquanto houver conflito.",
      "Snapshot dos saves ativos antes da sincronização."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:2858": {
    id: "2:2858",
    name: "Diálogo · Atualizar agente",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Atualizar agente",
    blocks: [
      ...(previewSections(
        "Agente Aurora · v1.7.2 → v1.8.4",
        "Origem: repositório do MemCard. Diff: atualizar agent.version; manter monitoramento desligado.",
        "Binário anterior e configuração agent.toml."
      ) ?? []),
      {
        kind: "mono",
        label: "Checksum SHA-256",
        value: "40f72b2c4e55aebf98b078810c56e9c3d42c2d1bc7975861e34b49ff184004f2",
      },
    ],
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:2875": {
    id: "2:2875",
    name: "Diálogo · Baixar para testar",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Baixar para testar",
    blocks: previewSections(
      "Candidata B · Hollow Knight · 388 KB",
      "Gravar uma cópia em ~/Downloads/MemCard/Hollow-Knight/ sem sobrescrever nada.",
      "Não se aplica: a cópia recebe um novo nome; arquivos existentes permanecem intactos."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:2891": {
    id: "2:2891",
    name: "Diálogo · Marcar como resolvido",
    scope: "No servidor",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Marcar como resolvido",
    blocks: previewSections(
      "Conflito de Hollow Knight · Slot 1",
      "Registrar a escolha da versão B na auditoria. Não restaura nem altera nenhum save.",
      "Não se aplica: nenhum arquivo será alterado."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:2907": {
    id: "2:2907",
    name: "Diálogo · Restaurar save ativo",
    scope: "No servidor",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Restaurar save ativo",
    blocks: previewSections(
      "Hollow Knight · Slot 1 · PC Nativo / Recomp",
      "Substituir o save ativo pela candidata B de 19 dez 2026 às 14:16.",
      "Snapshot recuperável do save ativo e metadados da versão anterior."
    ),
    confirmInput: hollowKnightConfirm(),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@strong", true)],
  },
  "2:2927": {
    id: "2:2927",
    name: "Diálogo · Revisar diff do parser",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Revisar diff do parser",
    blocks: [
      { kind: "section", label: "ALVOS AFETADOS", value: "SRM · userConfigurations.json · parser MemCard" },
      {
        kind: "lines",
        label: "MUDANÇAS",
        lines: [
          "+ MemCard: incluir 4 jogos",
          "~ Diretório: ~/.local/share/memcard/atalhos",
          "= Outros parsers: nenhuma alteração",
        ],
      },
      { kind: "section", label: "BACKUP", value: "userConfigurations.json.memcard.bak · criado antes da edição." },
    ],
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:2943": {
    id: "2:2943",
    name: "Diálogo · Criar atalhos .desktop",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Criar atalhos .desktop",
    blocks: previewSections(
      "~/.local/share/applications/ · 4 atalhos MemCard",
      "Criar ou atualizar somente arquivos memcard-*.desktop. Nenhum launcher antigo será apagado.",
      "Cópia dos atalhos MemCard existentes antes de atualizar."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:2959": {
    id: "2:2959",
    name: "Diálogo · Confirmar publicação",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Confirmar publicação",
    blocks: previewSections(
      "Steam e SRM · 4 resultados verificados",
      "Registrar a conclusão. Nenhum clique em Parse ou Save to Steam será executado pelo MemCard.",
      "Não se aplica: a confirmação não edita launchers."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:2975": {
    id: "2:2975",
    name: "Diálogo · Revisar limpeza",
    scope: "No servidor",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Revisar limpeza",
    blocks: previewSections(
      "Hollow Knight · 14 de 24 versões catalogadas",
      "Remover apenas estas 14 versões elegíveis. A simulação de 142 versões é do servidor inteiro. Saves ativos, versões fixadas e snapshots não entram na limpeza.",
      "Backup externo recuperável antes de remover qualquer versão."
    ),
    confirmInput: hollowKnightConfirm(),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@strong", true)],
  },
  "2:2995": {
    id: "2:2995",
    name: "Diálogo · Fixar versão",
    scope: "No servidor",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Fixar versão",
    blocks: previewSections(
      "Hollow Knight · versão selecionada",
      "Marcar a versão como fixada, protegendo-a da retenção.",
      "Não se aplica: apenas metadados serão alterados."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:3011": {
    id: "2:3011",
    name: "Diálogo · Revogar acesso do token",
    scope: "No servidor",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Revogar acesso do token",
    blocks: previewSections(
      "Token selecionado · valor mascarado",
      "Invalidar o token imediatamente. O dispositivo que o utiliza deve receber novas credenciais.",
      "Não se aplica: nenhum arquivo ou segredo será copiado."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:3027": {
    id: "2:3027",
    name: "Diálogo · Revisar preferências",
    scope: "No servidor",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Revisar preferências",
    blocks: previewSections(
      "Preferências do perfil Rafa Lima",
      "Gravar as preferências. A regra de restauração segura permanece ativa.",
      "Cópia da configuração atual antes de gravar."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:3043": {
    id: "2:3043",
    name: "Diálogo · Configurar WebDAV",
    scope: "No servidor",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Configurar WebDAV",
    blocks: previewSections(
      "Backup externo · destino WebDAV",
      "Salvar o endereço do serviço e manter a senha mascarada. A integração permanece desligada até autorização separada.",
      "Cópia da configuração anterior; o segredo não entra no backup."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@swap-done")],
  },
  "2:3059": {
    id: "2:3059",
    name: "Diálogo · Ativar monitoramento de saves",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Ativar monitoramento de saves",
    blocks: previewSections(
      "Monitoramento de saves",
      "Detectar alterações nas pastas de saves. Esta autorização é independente e pode ser revogada.",
      "Cópia da configuração local anterior."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@apply-auto1")],
    automationEffect: { key: "saveMonitoring", enabled: true },
  },
  "2:3075": {
    id: "2:3075",
    name: "Diálogo · Revogar automação",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Revogar automação",
    blocks: previewSections(
      "Monitoramento de saves",
      "Desligar somente esta automação. Nenhum save será removido.",
      "Cópia da configuração local anterior."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@apply-revokeauto1")],
    automationEffect: { key: "saveMonitoring", enabled: false },
  },
  "2:3091": {
    id: "2:3091",
    name: "Diálogo · Ativar descoberta periódica",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Ativar descoberta periódica",
    blocks: previewSections(
      "Descoberta periódica",
      "Procurar diretórios de saves a cada 6 horas. Esta autorização é independente e pode ser revogada.",
      "Cópia da configuração local anterior."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@apply-auto2")],
    automationEffect: { key: "periodicDiscovery", enabled: true },
  },
  "2:3107": {
    id: "2:3107",
    name: "Diálogo · Revogar automação",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Revogar automação",
    blocks: previewSections(
      "Descoberta periódica",
      "Desligar somente esta automação. Nenhum save será removido.",
      "Cópia da configuração local anterior."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@apply-revokeauto2")],
    automationEffect: { key: "periodicDiscovery", enabled: false },
  },
  "2:3123": {
    id: "2:3123",
    name: "Diálogo · Ativar atualização automática do agente",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Ativar atualização automática do agente",
    blocks: previewSections(
      "Atualização automática do agente",
      "Autorizar instalação futura de versões verificadas do agente. Esta autorização é independente e pode ser revogada.",
      "Cópia da configuração local anterior."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@apply-auto3")],
    automationEffect: { key: "agentAutoUpdate", enabled: true },
  },
  "2:3139": {
    id: "2:3139",
    name: "Diálogo · Revogar automação",
    scope: "No PC local",
    eyebrow: PREVIEW_EYEBROW,
    tone: "accent",
    title: "Revogar automação",
    blocks: previewSections(
      "Atualização automática do agente",
      "Desligar somente esta automação. Nenhum save será removido.",
      "Cópia da configuração local anterior."
    ),
    actions: [cancelAction, applyAction(SWAP_DONE_ID, "@apply-revokeauto3")],
    automationEffect: { key: "agentAutoUpdate", enabled: false },
  },
};
