import type { DialogId } from "../../app/providers/Dialogs";
import { actionDialogs } from "./actionDialogs";
import { feedbackDialogs } from "./feedbackDialogs";
import type { DialogSpec } from "./types";

export const dialogRegistry: Record<string, DialogSpec> = {
  ...actionDialogs,
  ...feedbackDialogs,
};

export function getDialogSpec(id: DialogId): DialogSpec | undefined {
  return dialogRegistry[id];
}
