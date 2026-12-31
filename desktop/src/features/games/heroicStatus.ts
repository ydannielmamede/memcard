import type { PcConfiguredGameDto } from "../../services/types";

export function heroicPauseReason(game?: PcConfiguredGameDto | null): string | null {
  switch (game?.wrapperState) {
    case "heroic_cloud":
      return "A nuvem da loja está ativa no Heroic. O MemCard aguarda você desativá-la para evitar conflitos.";
    case "heroic_flatpak":
      return "O Heroic Flatpak pode restringir o acesso ao agente. Use o Heroic nativo para a sincronização automática.";
    case "heroic_invalid":
      return "Não foi possível ler as configurações do jogo. Confira o jogo no Heroic.";
    case "heroic_uninstalled":
      return "Jogo desinstalado. O MemCard mantém o histórico para quando você reinstalar pelo Heroic.";
    case "heroic_unavailable":
      return "Instalação indisponível. Confira o disco e a biblioteca do Heroic.";
    default:
      return null;
  }
}
