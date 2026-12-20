import type { DialogId } from "../../../app/providers/Dialogs";
import type { TagTone } from "../../../components/ui/Tag";

export type SteamSrmVariant = "default" | "srm-closed";

export type StepAction =
  | {
      kind: "dialog";
      label: string;
      scope: string;
      dialogId: DialogId;
    }
  | {
      kind: "link";
      label: string;
      scope: string;
      to: string;
    };

export type SetupStep = {
  number: string;
  title: string;
  statusLabel: string;
  statusTone: TagTone;
  description: string;
  descriptionMono?: boolean;
  action?: StepAction;
  showPublishResults?: boolean;
};

export type PublishResultTone = "default" | "warning" | "error";

export type PublishResultRow = {
  id: string;
  game: string;
  appId: string;
  iconOrigin: string;
  iconTone: PublishResultTone;
  destination: string;
  destinationMono: boolean;
};

export const STEAM_SRM_HEADER = {
  eyebrow: "SINCRONIZAÇÃO",
  title: "Biblioteca Steam",
  subtitle: "Publique atalhos do catálogo sem substituir seus launchers existentes.",
} as const;

export const PUBLISH_RESULTS: readonly PublishResultRow[] = [
  {
    id: "hollow-knight",
    game: "Hollow Knight",
    appId: "367520",
    iconOrigin: "SRM",
    iconTone: "default",
    destination: "~/.local/share/applications/memcard-hk.desktop · gerenciado pelo MemCard",
    destinationMono: true,
  },
  {
    id: "celeste",
    game: "Celeste",
    appId: "504230",
    iconOrigin: "SteamGridDB",
    iconTone: "default",
    destination: "~/.local/share/applications/memcard-celeste.desktop · gerenciado pelo MemCard",
    destinationMono: true,
  },
  {
    id: "zelda-oot",
    game: "Zelda: Ocarina of Time",
    appId: "3472891030",
    iconOrigin: "△ Ausente",
    iconTone: "warning",
    destination: "~/.local/share/applications/memcard-oot.desktop · gerenciado pelo MemCard",
    destinationMono: true,
  },
  {
    id: "stardew-valley",
    game: "Stardew Valley",
    appId: "413150",
    iconOrigin: "× Erro de rede",
    iconTone: "error",
    destination: "Atalho anterior mantido · gerenciado pelo MemCard",
    destinationMono: false,
  },
];

export function getSteamSrmSteps(variant: SteamSrmVariant): readonly SetupStep[] {
  const isSrmClosed = variant === "srm-closed";

  return [
    {
      number: "01",
      title: "Detectar Steam e SRM",
      statusLabel: "✓ Concluída",
      statusTone: "success",
      description: "Steam: ~/.local/share/Steam   ·   SRM: ~/.local/bin/steam-rom-manager",
      descriptionMono: true,
      action: {
        kind: "dialog",
        label: "Detectar novamente",
        scope: "No PC local",
        dialogId: "2:3255",
      },
    },
    {
      number: "02",
      title: "Feche o SRM antes de continuar",
      statusLabel: isSrmClosed ? "✓ Concluída" : "△ Bloqueada",
      statusTone: isSrmClosed ? "success" : "warning",
      description: isSrmClosed
        ? "SRM fechado. Agora é possível revisar o diff e criar uma cópia de segurança do parser."
        : "O SRM está aberto. Feche-o para evitar que ele sobrescreva as mudanças e depois verifique novamente.",
      action: {
        kind: "link",
        label: "Verificar novamente",
        scope: "No PC local",
        to: isSrmClosed ? "/steam-srm" : "/steam-srm/closed",
      },
    },
    {
      number: "03",
      title: "Criar ou atualizar o parser MemCard",
      statusLabel: isSrmClosed ? "◌ Em andamento" : "○ Pendente",
      statusTone: "neutral",
      description:
        "O diff altera apenas o parser MemCard. Uma cópia de segurança é criada antes da gravação.",
      action: {
        kind: "dialog",
        label: "Revisar diff do parser",
        scope: "No PC local",
        dialogId: isSrmClosed ? "2:2927" : "2:3263",
      },
    },
    {
      number: "04",
      title: "Executar Parse e Save to Steam",
      statusLabel: "○ Pendente",
      statusTone: "neutral",
      description:
        "No SRM, selecione o parser MemCard, clique em Parse, confira a lista e depois use Save to Steam. O MemCard não clica por você.",
      action: {
        kind: "dialog",
        label: "Abrir o SRM",
        scope: "Dentro do Steam ROM Manager",
        dialogId: "2:3273",
      },
    },
    {
      number: "05",
      title: "Criar atalhos .desktop",
      statusLabel: "○ Pendente",
      statusTone: "neutral",
      description:
        "Crie apenas atalhos gerenciados pelo MemCard; launchers antigos são preservados.",
      action: {
        kind: "dialog",
        label: "Revisar atalhos",
        scope: "No PC local",
        dialogId: "2:2943",
      },
    },
    {
      number: "06",
      title: "Revisar resultado por jogo",
      statusLabel: "○ Pendente",
      statusTone: "neutral",
      description:
        "Resultados da última publicação · o AppID identifica cada atalho no Steam.",
      showPublishResults: true,
    },
    {
      number: "07",
      title: "Confirmar publicação",
      statusLabel: "○ Pendente",
      statusTone: "neutral",
      description:
        "Confira os resultados. Se algum ícone falhar, mantenha o atalho existente e tente novamente mais tarde.",
      action: {
        kind: "dialog",
        label: "Confirmar publicação",
        scope: "No PC local",
        dialogId: "2:2959",
      },
    },
  ];
}
