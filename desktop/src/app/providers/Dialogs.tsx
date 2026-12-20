import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";
import { DialogHost } from "../../features/dialogs/DialogHost";

/**
 * Os diálogos são identificados pelo node ID do frame no Figma (ex.: "2:2810" = "Diálogo · Verificar agora").
 * O registro em features/dialogs/registry.tsx mapeia cada ID para o seu conteúdo.
 */
export type DialogId = string;

type DialogApi = {
  openDialog: (id: DialogId) => void;
  closeDialog: () => void;
};

const DialogContext = createContext<DialogApi | null>(null);

export function DialogProvider({ children }: { children: ReactNode }) {
  const [openId, setOpenId] = useState<DialogId | null>(null);
  const openDialog = useCallback((id: DialogId) => setOpenId(id), []);
  const closeDialog = useCallback(() => setOpenId(null), []);
  const api = useMemo(() => ({ openDialog, closeDialog }), [openDialog, closeDialog]);
  return (
    <DialogContext.Provider value={api}>
      {children}
      {openId ? <DialogHost key={openId} id={openId} onClose={closeDialog} onOpen={openDialog} /> : null}
    </DialogContext.Provider>
  );
}

export function useDialog(): DialogApi {
  const ctx = useContext(DialogContext);
  if (!ctx) throw new Error("useDialog deve ser usado dentro de DialogProvider");
  return ctx;
}
