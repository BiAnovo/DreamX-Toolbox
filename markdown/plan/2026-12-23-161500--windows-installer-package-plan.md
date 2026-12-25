# Windows installer packaging plan

1. Build the Vue frontend and the bundled portable Python backend using the repository's `package:windows` workflow.
2. Package the Electron app as a Windows x64 NSIS installer without publishing.
3. Verify the generated installer, blockmap, and packaged runtime contents; report paths, sizes, and any validation gaps.
