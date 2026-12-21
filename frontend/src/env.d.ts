/// <reference types="vite/client" />

interface Window {
  __rvmTestMetrics?: Partial<Record<
    | "initialRenderStartedAt"
    | "initialRenderEndedAt"
    | "initialRenderMs"
    | "columnBuilds"
    | "headerRenders"
    | "identityRenders"
    | "basenameRenders"
    | "cellRenders",
    number
  >>;
}
