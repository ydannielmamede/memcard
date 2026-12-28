import { PcSyncPage } from "../pc-sync/PcSyncPage";

/** Rota legada `/switch-sync` redirecionada para Este PC. */
export function SwitchSyncPage() {
  return <PcSyncPage defaultTab="general" />;
}
