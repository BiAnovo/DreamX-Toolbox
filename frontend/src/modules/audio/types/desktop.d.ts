export {}

declare global {
  interface Window {
    workbenchDesktop?: {
      platform: string
      runtimeBaseUrl: string
      runtimeToken: string
      getRuntimeBaseUrl: () => Promise<string>
      getRuntimeToken: () => Promise<string>
      pickImportDirectory: () => Promise<
        | { ok: true; canceled: false; rootPath: string }
        | { ok: false; canceled: true; error: { code: string; message: string } }
      >
      pickOutputDirectory: () => Promise<
        | { ok: true; canceled: false; outputPath: string }
        | { ok: false; canceled: true; error: { code: string; message: string } }
      >
    }
  }
}
