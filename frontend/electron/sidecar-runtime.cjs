const path = require("node:path");

function hasEnvironmentKey(environment, expectedKey) {
  const normalized = expectedKey.toLowerCase();
  return Object.keys(environment).some((key) => key.toLowerCase() === normalized);
}

function deleteEnvironmentKey(environment, expectedKey) {
  const normalized = expectedKey.toLowerCase();
  for (const key of Object.keys(environment)) {
    if (key.toLowerCase() === normalized) {
      delete environment[key];
    }
  }
}

function sidecarEnvironment({
  baseEnvironment,
  runtimeRoot,
  resolveDirectory,
  portablePythonHome,
  pythonPath,
  buildId,
}) {
  const environment = { ...baseEnvironment };
  const inheritedPython3Home = hasEnvironmentKey(environment, "PYTHON3HOME");

  for (const key of ["PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"]) {
    deleteEnvironmentKey(environment, key);
  }
  if (portablePythonHome) {
    for (const key of ["PYTHON2HOME", "PYTHON3HOME"]) {
      deleteEnvironmentKey(environment, key);
    }
    environment.PYTHON3HOME = path.resolve(portablePythonHome);
    environment.RESOLVE_MV_PORTABLE_PYTHON_HOME = path.resolve(portablePythonHome);
    environment.PYTHONNOUSERSITE = "1";
  } else if (pythonPath) {
    environment.PYTHONPATH = pythonPath;
  }

  if (resolveDirectory) {
    const pathKey = Object.keys(environment).find((key) => key.toLowerCase() === "path") || "Path";
    const pathEntries = (environment[pathKey] || "").split(path.delimiter).filter(Boolean);
    if (!pathEntries.some((entry) => path.resolve(entry).toLowerCase() === path.resolve(resolveDirectory).toLowerCase())) {
      environment[pathKey] = [resolveDirectory, ...pathEntries].join(path.delimiter);
    }
    if (!environment.RESOLVE_INSTALL_DIR) {
      environment.RESOLVE_INSTALL_DIR = resolveDirectory;
    }
  }

  return {
    ...environment,
    RESOLVE_MV_BRIDGE: "resolve",
    RESOLVE_MV_BUILD_ID: buildId,
    RESOLVE_MV_PYTHON3HOME_INHERITED: inheritedPython3Home ? "1" : "0",
    RESOLVE_MV_RUNTIME_ROOT: runtimeRoot,
  };
}

module.exports = { sidecarEnvironment };
