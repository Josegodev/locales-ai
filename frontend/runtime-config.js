window.__LOCALES_RUNTIME_CONFIG__ = window.__LOCALES_RUNTIME_CONFIG__ || {
  BACKEND_BASE_URL: ["localhost", "127.0.0.1"].includes(window.location.hostname)
    ? "http://127.0.0.1:8000"
    : `${window.location.protocol}//${window.location.hostname}:8000`,
  AUTH_TOKEN: "",
  API_TIMEOUT_MS: 15000,
};
