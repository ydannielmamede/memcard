import { PcSyncPage } from "../pc-sync/PcSyncPage";

/** Rota legada `/switch-sync` redirecionada para a aba Switch Recomps unificada em Jogos no PC. */
export function SwitchSyncPage() {
  return <PcSyncPage defaultTab="recomps" />;
}
