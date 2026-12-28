import type { DialogAction, DialogSpec } from "./types";

const closeAction: DialogAction = {
  label: "Fechar",
  tone: "default",
  effect: { kind: "close" },
  figmaName: "@close",
};

const backAction: DialogAction = {
  label: "Voltar",
  tone: "default",
  effect: { kind: "close" },
  figmaName: "@close",
};

function navigateAction(
  label: string,
  to: string,
  tone: DialogAction["tone"],
  figmaName: string
): DialogAction {
  return {
    label,
    tone,
    effect: { kind: "navigate", to },
    figmaName,
  };
}

/**
 * 21 diálogos de feedback, status e filtro (Wave 2) extraídos fielmente do Figma
 * (fileKey ErLKUiRggvPIDUJjZeUaYu, nós 2:3155–2:3323).
 */
export const feedbackDialogs: Record<string, DialogSpec> = {
  "2:3155": {
    id: "2:3155",
    name: "Diálogo · ✓ Varredura solicitada",
    scope: "No servidor",
    tone: "success",
    title: "✓ Varredura solicitada",
    description:
      "A tarefa foi incluída na fila. Acompanhe o progresso em Armazenamento e tarefas.",
    actions: [backAction, navigateAction("Ver fila", "/storage", "accent", "@go-storage")],
  },
  "2:3165": {
    id: "2:3165",
    name: "Diálogo · ✓ Aplicação confirmada",
    scope: "MemCard · Simulação",
    tone: "success",
    title: "✓ Aplicação confirmada",
    description:
      "Você concluiu a etapa de revisão. Neste protótipo, nenhuma ação é executada no computador ou servidor.",
    actions: [closeAction],
  },
  "2:3173": {
    id: "2:3173",
    name: "Diálogo · ✓ Conexão verificada",
    scope: "No servidor",
    tone: "success",
    title: "✓ Conexão verificada",
    description:
      "API v1.8.4 · HTTPS válido · Rafa Lima · Administrador. Escopos disponíveis: readonly, scan e agent.",
    actions: [
      backAction,
      navigateAction("Ir à visão geral", "/overview", "accent", "@go-home"),
    ],
  },
  "2:3183": {
    id: "2:3183",
    name: "Diálogo · × Token inválido",
    scope: "No servidor",
    tone: "error",
    title: "× Token inválido",
    description:
      "O servidor rejeitou a credencial. Gere ou copie um token válido e teste novamente. Nenhum segredo aparece neste aviso.",
    actions: [closeAction],
  },
  "2:3191": {
    id: "2:3191",
    name: "Diálogo · × Servidor incompatível",
    scope: "No servidor",
    tone: "error",
    title: "× Servidor incompatível",
    description:
      "A API encontrada é v0.9. O cliente precisa de v1.8 ou superior. Atualize o servidor, depois teste novamente.",
    actions: [closeAction],
  },
  "2:3114": {
    id: "2:3114",
    name: "Diálogo · Restauração protegida pelo servidor",
    scope: "No servidor",
    tone: "warning",
    title: "Restauração protegida pelo servidor",
    description:
      "O servidor bloqueou a restauração ou o envio direto de saves. Habilite a restauração em Configurações do Painel Web para continuar.",
    actions: [closeAction],
  },
  "2:3199": {
    id: "2:3199",
    name: "Diálogo · △ Rede local sem HTTPS",
    scope: "No servidor",
    tone: "warning",
    title: "△ Rede local sem HTTPS",
    description:
      "A conexão não é criptografada. Configure HTTPS no servidor antes de enviar um token real.",
    actions: [closeAction],
  },
  "2:3207": {
    id: "2:3207",
    name: "Diálogo · Visualização de token",
    scope: "No PC local",
    tone: "info",
    title: "Visualização de token",
    description:
      "Exemplo de valor fictício: mc_exemplo_sem_acesso. Um token real só deve ser revelado sob demanda e nunca é incluído em erros.",
    actions: [closeAction],
  },
  "2:3215": {
    id: "2:3215",
    name: "Diálogo · △ Cofre do sistema não encontrado",
    scope: "No PC local",
    tone: "warning",
    title: "△ Cofre do sistema não encontrado",
    description:
      "Use uma senha mestra para proteger os segredos locais ou habilite o cofre do Linux antes de continuar.",
    actions: [closeAction],
  },
  "2:3223": {
    id: "2:3223",
    name: "Diálogo · ⛨ Ação restrita",
    scope: "No servidor",
    tone: "restricted",
    title: "⛨ Ação restrita",
    description:
      "Seu papel é Somente leitura. Solicite a um administrador a mudança ou a execução da ação.",
    actions: [closeAction],
  },
  "2:3231": {
    id: "2:3231",
    name: "Diálogo · ⛨ Restauração desabilitada",
    scope: "No servidor",
    tone: "restricted",
    title: "⛨ Restauração desabilitada",
    description:
      "A política segura bloqueia a substituição do save ativo. Baixe uma cópia para testar.",
    actions: [closeAction],
  },
  "2:3239": {
    id: "2:3239",
    name: "Diálogo · ⛨ Ação desabilitada",
    scope: "No servidor",
    tone: "restricted",
    title: "⛨ Ação desabilitada",
    description:
      "A sessão não está ativa. Reconecte-se antes de enviar comandos ao servidor.",
    actions: [closeAction],
  },
  "2:3247": {
    id: "2:3247",
    name: "Diálogo · × Agente local com falha",
    scope: "No PC local",
    tone: "error",
    title: "× Agente local com falha",
    description:
      "O agente não conseguiu ler a pasta de Stardew Valley. Verifique as permissões da pasta; os saves continuam intactos.",
    actions: [closeAction],
  },
  "2:3255": {
    id: "2:3255",
    name: "Diálogo · ✓ Detecção concluída",
    scope: "No PC local",
    tone: "success",
    title: "✓ Detecção concluída",
    blocks: [
      {
        kind: "lines",
        tone: "secondary",
        lines: [
          "Steam: ~/.local/share/Steam",
        ],
      },
    ],
    actions: [closeAction],
  },
  "2:3263": {
    id: "2:3263",
    name: "Diálogo · ⛨ Feche a Steam antes de continuar",
    scope: "No PC local",
    tone: "restricted",
    title: "⛨ Feche a Steam antes de continuar",
    description:
      "Os atalhos ficam bloqueados enquanto a Steam estiver aberta. Feche a Steam e aplique a fila pendente em Este PC.",
    actions: [
      backAction,
      navigateAction(
        "Ir para Este PC",
        "/pc-sync",
        "accent",
        "@go-srmready"
      ),
    ],
  },
  "2:3273": {
    id: "2:3273",
    name: "Diálogo · Engine nativa Steam",
    scope: "No PC local",
    tone: "info",
    title: "Engine nativa Steam",
    description:
      "O MemCard gerencia atalhos shortcuts.vdf e lançadores .desktop diretamente, sem aplicativos externos.",
    actions: [closeAction],
  },
  "2:3281": {
    id: "2:3281",
    name: "Diálogo · Prévia da retenção",
    scope: "No servidor",
    tone: "info",
    title: "Prévia da retenção",
    description:
      "Isto afetaria 142 versões e liberaria 3,2 GB. Saves ativos, versões fixadas e snapshots ficam intactos. A simulação não remove arquivos.",
    actions: [closeAction],
  },
  "2:3289": {
    id: "2:3289",
    name: "Diálogo · Filtrar por plataforma",
    scope: "No servidor",
    tone: "default",
    title: "Filtrar por plataforma",
    description: "Plataformas disponíveis: Windows (Proton), Recompilados, N64, RetroArch e Android.",
    actions: [
      closeAction,
      navigateAction(
        "Filtrar por PC",
        "/games/platform-pc",
        "default",
        "Aplicar filtro"
      ),
    ],
  },
  "2:3297": {
    id: "2:3297",
    name: "Diálogo · Favoritos",
    scope: "No servidor",
    tone: "default",
    title: "Favoritos",
    description:
      "Consulte os jogos marcados como favoritos. Nenhum save será alterado.",
    actions: [
      closeAction,
      navigateAction(
        "Mostrar favoritos",
        "/games/favorites",
        "default",
        "Aplicar filtro"
      ),
    ],
  },
  "2:3305": {
    id: "2:3305",
    name: "Diálogo · Filtrar por atividade",
    scope: "No servidor",
    tone: "default",
    title: "Filtrar por atividade",
    description: "Opções de atividade: hoje, últimos 7 dias e sem atividade recente.",
    actions: [
      closeAction,
      navigateAction(
        "Mostrar atividade de hoje",
        "/games/today",
        "default",
        "Aplicar filtro"
      ),
    ],
  },
  "2:3313": {
    id: "2:3313",
    name: "Diálogo · Buscar jogo",
    scope: "No servidor",
    tone: "default",
    title: "Buscar jogo",
    description: "Exemplo: Hollow Knight. A busca consulta apenas o catálogo.",
    actions: [
      backAction,
      navigateAction(
        "Abrir Hollow Knight",
        "/games/hollow-knight",
        "accent",
        "@go-detail"
      ),
    ],
  },
  "2:3323": {
    id: "2:3323",
    name: "Diálogo · △ Celeste · Slot 1",
    scope: "No servidor",
    tone: "warning",
    title: "△ Celeste · Slot 1",
    blocks: [
      {
        kind: "lines",
        tone: "secondary",
        lines: [
          "Aurora · 19 dez, 12:30 · 28 KB",
          "PC Nativo / Recomp · 19 dez, 12:54 · 29 KB",
          "Use a comparação para decidir; nenhum save será modificado automaticamente.",
        ],
      },
    ],
    actions: [closeAction],
  },
};
