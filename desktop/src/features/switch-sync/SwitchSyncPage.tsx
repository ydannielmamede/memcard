import { PcSyncPage } from "../pc-sync/PcSyncPage";

/** Rota legada `/switch-sync` redirecionada para a aba Nativos / Recompilados em Jogos no PC. */
export function SwitchSyncPage() {
  return <PcSyncPage defaultTab="recomps" />;
}
