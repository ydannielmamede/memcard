import { RouterProvider } from "react-router-dom";
import { UiPrefsProvider } from "./providers/UiPrefs";
import { createRouter } from "./router";

const router = createRouter();

export function App() {
  return (
    <UiPrefsProvider>
      <RouterProvider router={router} />
    </UiPrefsProvider>
  );
}
