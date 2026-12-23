const apiClient = window.LOCALES_API_CLIENT;
const DEFAULT_BACKEND_URL = apiClient?.resolveConfiguredBaseUrl?.() || "";

const elements = {
  backendUrl: document.querySelector("#backendUrl"),
  docsLink: document.querySelector("#docsLink"),
  healthButton: document.querySelector("#healthButton"),
  healthStatus: document.querySelector("#healthStatus"),
  backendStatusDetail: document.querySelector("#backendStatusDetail"),
  mainTabs: document.querySelectorAll("[data-main-tab]"),
  mainPanels: document.querySelectorAll("[data-main-panel]"),
  chatForm: document.querySelector("#chatForm"),
  messageInput: document.querySelector("#messageInput"),
  modelSelect: document.querySelector("#modelSelect"),
  temperatureSelect: document.querySelector("#temperatureSelect"),
  topPInput: document.querySelector("#topPInput"),
  topPValue: document.querySelector("#topPValue"),
  topKInput: document.querySelector("#topKInput"),
  topKValue: document.querySelector("#topKValue"),
  conversationWindowSelect: document.querySelector("#conversationWindowSelect"),
  useRagInput: document.querySelector("#useRagInput"),
  createDocumentButton: document.querySelector("#createDocumentButton"),
  chatButton: document.querySelector("#chatButton"),
  chatStatus: document.querySelector("#chatStatus"),
  chatMessages: document.querySelector("#chatMessages"),
  retrievalStatus: document.querySelector("#retrievalStatus"),
  evidenceUsed: document.querySelector("#evidenceUsed"),
  fallbackUsed: document.querySelector("#fallbackUsed"),
  chunksFound: document.querySelector("#chunksFound"),
  providerModel: document.querySelector("#providerModel"),
  responseTemperature: document.querySelector("#responseTemperature"),
  responseTopP: document.querySelector("#responseTopP"),
  responseTopK: document.querySelector("#responseTopK"),
  traceId: document.querySelector("#traceId"),
  chatLatency: document.querySelector("#chatLatency"),
  warningsText: document.querySelector("#warningsText"),
  chatRaw: document.querySelector("#chatRaw"),
  evidenceList: document.querySelector("#evidenceList"),
  sideTabs: document.querySelectorAll("[data-side-tab]"),
  sidePanels: document.querySelectorAll("[data-side-panel]"),
  runsStatus: document.querySelector("#runsStatus"),
  runsFilterModel: document.querySelector("#runsFilterModel"),
  runsFilterProvider: document.querySelector("#runsFilterProvider"),
  runsFilterUseRag: document.querySelector("#runsFilterUseRag"),
  runsFilterStatus: document.querySelector("#runsFilterStatus"),
  runsFilterDateFrom: document.querySelector("#runsFilterDateFrom"),
  runsFilterDateTo: document.querySelector("#runsFilterDateTo"),
  runsTotalRuns: document.querySelector("#runsTotalRuns"),
  runsOkRuns: document.querySelector("#runsOkRuns"),
  runsErrorRate: document.querySelector("#runsErrorRate"),
  runsAvgLatency: document.querySelector("#runsAvgLatency"),
  runsP95Latency: document.querySelector("#runsP95Latency"),
  runsAvgTokensPerSecond: document.querySelector("#runsAvgTokensPerSecond"),
  runsRagHitRate: document.querySelector("#runsRagHitRate"),
  runsFallbackRate: document.querySelector("#runsFallbackRate"),
  runsLatencyByModel: document.querySelector("#runsLatencyByModel"),
  runsTokensByModel: document.querySelector("#runsTokensByModel"),
  runsErrorRateByModel: document.querySelector("#runsErrorRateByModel"),
  runsQuickSummary: document.querySelector("#runsQuickSummary"),
  runsTableBody: document.querySelector("#runsTableBody"),
  runDetailModal: document.querySelector("#runDetailModal"),
  runDetailStatus: document.querySelector("#runDetailStatus"),
  runDetailTraceId: document.querySelector("#runDetailTraceId"),
  runDetailProviderModel: document.querySelector("#runDetailProviderModel"),
  runDetailTemperature: document.querySelector("#runDetailTemperature"),
  runDetailTopP: document.querySelector("#runDetailTopP"),
  runDetailTopK: document.querySelector("#runDetailTopK"),
  runDetailUseRag: document.querySelector("#runDetailUseRag"),
  runDetailLatency: document.querySelector("#runDetailLatency"),
  runDetailTokensTotal: document.querySelector("#runDetailTokensTotal"),
  runDetailTokensPerSecond: document.querySelector("#runDetailTokensPerSecond"),
  runDetailRetrievalStatus: document.querySelector("#runDetailRetrievalStatus"),
  runDetailFallbackUsed: document.querySelector("#runDetailFallbackUsed"),
  runDetailErrorCode: document.querySelector("#runDetailErrorCode"),
  runDetailErrorMessage: document.querySelector("#runDetailErrorMessage"),
  runDetailChunkIds: document.querySelector("#runDetailChunkIds"),
  runDetailSourceFilenames: document.querySelector("#runDetailSourceFilenames"),
  runDetailConfig: document.querySelector("#runDetailConfig"),
  runDetailEvidence: document.querySelector("#runDetailEvidence"),
  runDetailError: document.querySelector("#runDetailError"),
  closeRunDetailButtons: document.querySelectorAll("[data-close-run-detail]"),
};

const fallbackModels = [
  {
    provider: "ollama",
    model: "hf.co/mradermacher/Ektome-Qwen3-VL-8Bi-PristinelyUncensored-GGUF:Q4_K_M",
    label: "Ollama / Ektome-Qwen3-VL-8Bi Q4_K_M",
    is_default: true,
  },
  { provider: "ollama", model: "granite4.1:8b", label: "Ollama / granite4.1:8b" },
  { provider: "ollama", model: "ibm/granite-3.2-8b", label: "Ollama / ibm/granite-3.2-8b" },
  { provider: "openai", model: "gpt-5.5", label: "OpenAI / gpt-5.5" },
  { provider: "openai", model: "gpt-5.4-mini", label: "OpenAI / gpt-5.4-mini" },
  { provider: "openai", model: "gpt-4o-mini", label: "OpenAI / gpt-4o-mini" },
];
const CREATE_DOCUMENT_PREFIX = "/creardoc";
const IMAGE_COMMAND_PREFIX = "/imagen";
const ANIME_COMMAND_PREFIX = "/anime";
const IMAGE_COMMAND_PREFIXES = new Set([IMAGE_COMMAND_PREFIX, ANIME_COMMAND_PREFIX]);
const IMAGE_REQUEST_TIMEOUT_MS = 180000;

const hiddenModelNames = new Set([
  "qwen2.5-coder:1.5b-base",
]);
const DEFAULT_CHAT_PROVIDER = "ollama";
const DEFAULT_CHAT_MODEL = "hf.co/mradermacher/Ektome-Qwen3-VL-8Bi-PristinelyUncensored-GGUF:Q4_K_M";
const DEFAULT_CHAT_TEMPERATURE = 0.2;
const DEFAULT_TOP_P = 0.9;
const DEFAULT_TOP_K = 40;
const TEMPERATURE_MIN = 0.0;
const TEMPERATURE_MAX = 1.5;
const TEMPERATURE_STEP = 0.1;
const TOP_P_MIN = 0.0;
const TOP_P_MAX = 1.0;
const TOP_P_STEP = 0.05;
const TOP_K_MIN = 1;
const TOP_K_MAX = 200;
const TOP_K_STEP = 1;
const DEFAULT_CONVERSATION_WINDOW = 0;

const chatState = {
  messages: [],
  abortController: null,
  conversationId: "",
};

const runsState = {
  stats: null,
  runs: [],
  filteredRuns: [],
  loaded: false,
};

const fallbackGenerationOptions = {
  temperature: {
    default: DEFAULT_CHAT_TEMPERATURE,
    min: TEMPERATURE_MIN,
    max: TEMPERATURE_MAX,
    step: TEMPERATURE_STEP,
    presets: [
      { value: 0.0, label: "Deterministic" },
      { value: DEFAULT_CHAT_TEMPERATURE, label: "Technical default" },
      { value: 0.7, label: "Balanced" },
      { value: 1.0, label: "Exploratory" },
    ],
  },
  top_p: {
    default: DEFAULT_TOP_P,
    min: TOP_P_MIN,
    max: TOP_P_MAX,
    step: TOP_P_STEP,
  },
  top_k: {
    default: DEFAULT_TOP_K,
    min: TOP_K_MIN,
    max: TOP_K_MAX,
    step: TOP_K_STEP,
  },
};
function modelOptionKey(provider, model) {
  return `${provider || "ollama"}::${model || ""}`;
}

function normalizeProviderModel(provider, model) {
  // El servidor valida la pareja. El nombre del modelo no autoriza cambiar de proveedor.
  return {
    provider: String(provider || "").trim().toLowerCase() || DEFAULT_CHAT_PROVIDER,
    model: String(model || "").trim(),
  };
}

function backendBaseUrl() {
  const state = apiClient.normalizeBackendBaseUrl(elements.backendUrl.value || DEFAULT_BACKEND_URL);
  return state.ok ? state.baseUrl : "";
}

function backendBaseUrlState() {
  return apiClient.normalizeBackendBaseUrl(elements.backendUrl.value || DEFAULT_BACKEND_URL);
}

function createBackendBaseUrlError(state) {
  const error = new Error(state?.message || "Backend base URL inválida.");
  error.code = state?.code || "invalid_backend_base_url";
  error.isConfigError = true;
  error.baseUrl = state?.baseUrl || "";
  error.rawValue = state?.rawValue || "";
  error.extractedUrl = state?.extractedUrl || "";
  return error;
}

function endpoint(path) {
  const baseUrlState = backendBaseUrlState();
  if (!baseUrlState.ok) {
    throw createBackendBaseUrlError(baseUrlState);
  }
  return apiClient.buildUrl(path, baseUrlState.baseUrl);
}

function renderBackendStatusDetail(details = {}) {
  const lines = [
    `base_url: ${valueOrDash(details.baseUrl)}`,
    `endpoint: ${valueOrDash(details.endpoint)}`,
    `http_status: ${valueOrDash(details.httpStatus)}`,
    `technical: ${valueOrDash(details.technicalMessage)}`,
  ];

  if (details.warning) {
    lines.push(`warning: ${details.warning}`);
  }
  if (details.extractedUrl) {
    lines.push(`extracted_url: ${details.extractedUrl}`);
  }

  elements.backendStatusDetail.textContent = lines.join("\n");
}

function updateBackendLinks() {
  const rawValue = elements.backendUrl.value || DEFAULT_BACKEND_URL;
  const baseUrlState = backendBaseUrlState();
  const baseUrl = baseUrlState.ok ? baseUrlState.baseUrl : "";
  const docsUrl = baseUrl ? `${baseUrl}/docs` : "";
  const healthUrl = baseUrl ? `${baseUrl}/health` : "";

  localStorage.setItem("locales.backendUrl", String(rawValue).trim());
  console.info("[backend] raw base url", rawValue);
  console.info("[backend] normalized base url", baseUrl);
  console.info("[backend] health url", healthUrl);
  console.info("[backend] docs url", docsUrl);

  if (baseUrl) {
    elements.docsLink.href = `${baseUrl}/docs`;
    elements.docsLink.removeAttribute("aria-disabled");
  } else {
    elements.docsLink.href = "#";
    elements.docsLink.setAttribute("aria-disabled", "true");
  }

  renderBackendStatusDetail({
    baseUrl,
    endpoint: healthUrl || "-",
    technicalMessage: baseUrlState.message || (baseUrl ? "Pendiente de comprobación" : "Backend base URL no configurada"),
    warning: baseUrlState.code === "cloudflared_command_instead_of_public_url" ? baseUrlState.message : "",
    extractedUrl: baseUrlState.extractedUrl || "",
  });
}

function normalizeBackendUrlInputValue() {
  const baseUrlState = backendBaseUrlState();
  if (baseUrlState.ok) {
    elements.backendUrl.value = baseUrlState.baseUrl;
  }
}

function setStatus(node, text, kind) {
  node.textContent = text;
  node.className = `status ${kind}`;
}

function valueOrDash(value) {
  return value === undefined || value === null || value === "" ? "-" : String(value);
}

function metricOrNA(value, formatter = null) {
  if (value === undefined || value === null || Number.isNaN(value)) {
    return "n/a";
  }
  return formatter ? formatter(value) : String(value);
}

function numberOrNull(value) {
  if (value === undefined || value === null || value === "") {
    return null;
  }
  const numberValue = Number(value);
  return Number.isFinite(numberValue) ? numberValue : null;
}

function clampNumber(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

function generationOptionOrFallback(optionName, candidate) {
  const fallback = fallbackGenerationOptions[optionName];
  if (!candidate || typeof candidate !== "object") {
    return fallback;
  }
  return {
    ...fallback,
    ...candidate,
  };
}

function renderGenerationControlValues() {
  if (elements.topPInput && elements.topPValue) {
    elements.topPValue.textContent = Number(elements.topPInput.value).toFixed(2);
  }

  if (elements.topKInput && elements.topKValue) {
    elements.topKValue.textContent = String(Number.parseInt(elements.topKInput.value, 10));
  }
}

function normalizeTopPInputValue(options = null) {
  const topPOptions = generationOptionOrFallback("top_p", options);
  const rawValue = numberOrNull(elements.topPInput?.value);
  const normalized = rawValue === null
    ? topPOptions.default
    : clampNumber(rawValue, topPOptions.min, topPOptions.max);
  elements.topPInput.value = String(Number(normalized.toFixed(2)));
  renderGenerationControlValues();
  return normalized;
}

function normalizeTopKInputValue(options = null) {
  const topKOptions = generationOptionOrFallback("top_k", options);
  const rawValue = Number.parseInt(elements.topKInput?.value || "", 10);
  const normalized = Number.isFinite(rawValue)
    ? clampNumber(rawValue, topKOptions.min, topKOptions.max)
    : topKOptions.default;
  elements.topKInput.value = String(normalized);
  renderGenerationControlValues();
  return normalized;
}

function formatTemperature(value) {
  const numberValue = numberOrNull(value);
  return numberValue === null ? "n/a" : numberValue.toFixed(1).replace(".", ",");
}

function formatPercent(value) {
  const numberValue = numberOrNull(value);
  return numberValue === null ? "n/a" : `${(numberValue * 100).toFixed(1)}%`;
}

function formatMs(value) {
  const numberValue = numberOrNull(value);
  return numberValue === null ? "n/a" : `${Math.round(numberValue)} ms`;
}

function formatFloat(value, digits = 1) {
  const numberValue = numberOrNull(value);
  return numberValue === null ? "n/a" : numberValue.toFixed(digits);
}

function truncateText(value, limit = 1200) {
  if (typeof value !== "string") return valueOrDash(value);
  if (value.length <= limit) return value;
  return `${value.slice(0, limit)}\n...[truncated ${value.length - limit} chars]`;
}

function prettyJson(value) {
  return JSON.stringify(value, null, 2);
}

function createConversationId() {
  if (window.crypto?.randomUUID) {
    return window.crypto.randomUUID();
  }

  const timestamp = Date.now().toString(16).padStart(12, "0");
  const randomPart = Math.random().toString(16).slice(2).padEnd(20, "0");
  return `${timestamp.slice(0, 8)}-${timestamp.slice(8, 12)}-4000-8000-${randomPart.slice(0, 12)}`;
}

function ensureConversationId() {
  if (chatState.conversationId) {
    return chatState.conversationId;
  }

  const savedConversationId = sessionStorage.getItem("locales.chatConversationId");
  if (savedConversationId) {
    chatState.conversationId = savedConversationId;
    return chatState.conversationId;
  }

  chatState.conversationId = createConversationId();
  sessionStorage.setItem("locales.chatConversationId", chatState.conversationId);
  return chatState.conversationId;
}

function summarizeChatPayload(data) {
  const payload = { ...(data || {}) };
  if (Array.isArray(payload.chunks)) {
    payload.chunks = payload.chunks.map((chunk) => truncateText(chunk, 600));
  }
  if (typeof payload.answer === "string") {
    payload.answer = truncateText(payload.answer, 4000);
  }
  return payload;
}

function isCreateDocumentCommand(message) {
  return typeof message === "string" && message.trim().toLowerCase().split(/\s+/, 1)[0] === CREATE_DOCUMENT_PREFIX;
}

function parseImageCommand(message) {
  if (typeof message !== "string") return null;
  const normalizedMessage = message.trim();
  if (!normalizedMessage) return null;

  const prefix = normalizedMessage.toLowerCase().split(/\s+/, 1)[0];
  if (!IMAGE_COMMAND_PREFIXES.has(prefix)) return null;

  return {
    prefix,
    instruction: normalizedMessage.slice(prefix.length).trim(),
  };
}

function resolveChatImageUrl(imageUrl) {
  if (typeof imageUrl !== "string" || !imageUrl.startsWith("/api/images/output/")) {
    return "";
  }
  return endpoint(imageUrl);
}

async function fetchJsonWithLatency(path, options = {}) {
  const url = endpoint(path);
  return apiClient.fetchJson(url, {
    ...options,
  });
}

function visibleChatErrorMessage(error) {
  const detail = error?.data?.detail;
  if (detail && typeof detail === "object") {
    if (detail.code === "model_required") {
      return "El backend requiere un modelo explícito.";
    }
    return String(detail.message || detail.code || error.message);
  }
  if (error?.data?.message) return String(error.data.message);
  if (error?.status === 422) {
    return "Payload incompatible con ChatRequest.";
  }
  if (error?.code === "invalid_backend_base_url") {
    return "Backend base URL inválida. Pega solo la URL pública HTTPS del túnel.";
  }
  if (error?.code === "cloudflared_command_instead_of_public_url") {
    return "Has pegado el comando de cloudflared, no la URL pública del túnel.";
  }
  if (error?.code === "backend_base_url_missing") {
    return "Backend base URL no configurada. Define runtime-config.js o rellena el campo Backend base URL.";
  }
  if (error?.code === "request_timeout") {
    return "El backend ha tardado demasiado en responder.";
  }
  if (error?.status === 401) {
    return "401 Unauthorized. Revisa el Bearer token o la politica de acceso.";
  }
  if (error?.status === 403) {
    return "403 Forbidden. El backend ha rechazado el acceso.";
  }
  if (error?.status === 404 && String(error?.url || "").endsWith("/health")) {
    return "404 en /health. La URL base apunta a un backend incorrecto o incompleto.";
  }
  if (error?.status >= 500) {
    return "El backend ha devuelto un error interno.";
  }
  if (error?.name === "AbortError") return "Solicitud cancelada.";
  if (error?.code === "network_error" || error?.message === "Failed to fetch") {
    return "No se pudo conectar con el backend. Posible CORS, túnel caído o URL inaccesible.";
  }
  return error?.message || "Error inesperado llamando al backend.";
}

function selectedModelProvider() {
  const option = elements.modelSelect.selectedOptions[0];
  return normalizeProviderModel(option?.dataset.provider, option?.dataset.model || DEFAULT_CHAT_MODEL).provider;
}

function selectedProviderModel() {
  const option = elements.modelSelect.selectedOptions[0];
  const rawValue = typeof option?.value === "string" ? option.value : "";
  const explicitModel = option?.dataset.model
    || (rawValue.includes("|") ? rawValue.split("|").slice(1).join("|") : rawValue)
    || DEFAULT_CHAT_MODEL;
  const explicitProvider = option?.dataset.provider
    || (rawValue.includes("|") ? rawValue.split("|")[0] : "")
    || DEFAULT_CHAT_PROVIDER;
  const normalized = normalizeProviderModel(explicitProvider, explicitModel);
  return {
    provider: normalized.provider || DEFAULT_CHAT_PROVIDER,
    model: normalized.model || DEFAULT_CHAT_MODEL,
  };
}

function modelOptionValue(item) {
  return `${item.provider}|${item.model}`;
}

function replaceModelOptions(items) {
  elements.modelSelect.innerHTML = "";
  const models = (Array.isArray(items) && items.length ? items : fallbackModels)
    .filter((item) => item?.model && !hiddenModelNames.has(String(item.model).trim()));
  const seen = new Set();
  for (const item of models) {
    if (!item?.provider || !item?.model) continue;
    const optionValue = modelOptionValue(item);
    if (seen.has(optionValue)) continue;
    seen.add(optionValue);
    const option = document.createElement("option");
    option.value = optionValue;
    option.dataset.provider = item.provider;
    option.dataset.model = item.model;
    option.dataset.modelKey = modelOptionKey(item.provider, item.model);
    option.textContent = item.label || `${item.provider} / ${item.model}`;
    if (item.is_default) option.selected = true;
    elements.modelSelect.appendChild(option);
  }
  const options = Array.from(elements.modelSelect.options);
  const savedModelKey = localStorage.getItem("locales.chatModelKey");
  const savedModel = localStorage.getItem("locales.chatModel");
  const keyMatch = options.find((option) => option.dataset.modelKey === savedModelKey);
  if (keyMatch) {
    elements.modelSelect.selectedIndex = options.indexOf(keyMatch);
    return;
  }
  const modelMatches = savedModel ? options.filter((option) => option.value === savedModel) : [];
  if (modelMatches.length === 1) {
    elements.modelSelect.selectedIndex = options.indexOf(modelMatches[0]);
    localStorage.setItem("locales.chatModelKey", modelMatches[0].dataset.modelKey);
  }
}

function replaceTemperatureOptions(temperature) {
  const currentValue = localStorage.getItem("locales.chatTemperature");
  const temperatureOptions = generationOptionOrFallback("temperature", temperature);
  const presets = Array.isArray(temperatureOptions.presets) && temperatureOptions.presets.length
    ? temperatureOptions.presets
    : [{ value: temperatureOptions.default, label: "Default" }];

  elements.temperatureSelect.innerHTML = "";
  for (const preset of presets) {
    const option = document.createElement("option");
    option.value = Number(preset.value).toFixed(1);
    option.textContent = `${formatTemperature(preset.value)} - ${preset.label}`;
    elements.temperatureSelect.appendChild(option);
  }

  const preferred = currentValue || Number(temperatureOptions.default).toFixed(1);
  if (Array.from(elements.temperatureSelect.options).some((option) => option.value === preferred)) {
    elements.temperatureSelect.value = preferred;
  }
}

function applyTopPOptions(topP) {
  const topPOptions = generationOptionOrFallback("top_p", topP);
  elements.topPInput.min = String(topPOptions.min);
  elements.topPInput.max = String(topPOptions.max);
  elements.topPInput.step = String(topPOptions.step);

  const savedValue = localStorage.getItem("locales.chatTopP");
  if (savedValue !== null) {
    elements.topPInput.value = savedValue;
  } else {
    elements.topPInput.value = String(topPOptions.default);
  }
  normalizeTopPInputValue(topPOptions);
}

function applyTopKOptions(topK) {
  const topKOptions = generationOptionOrFallback("top_k", topK);
  elements.topKInput.min = String(topKOptions.min);
  elements.topKInput.max = String(topKOptions.max);
  elements.topKInput.step = String(topKOptions.step);

  const savedValue = localStorage.getItem("locales.chatTopK");
  if (savedValue !== null) {
    elements.topKInput.value = savedValue;
  } else {
    elements.topKInput.value = String(topKOptions.default);
  }
  normalizeTopKInputValue(topKOptions);
}

function replaceConversationOptions(conversation) {
  const currentValue = localStorage.getItem("locales.chatConversationWindow");
  const presets = Array.isArray(conversation?.presets) && conversation.presets.length
    ? conversation.presets
    : [{ value: conversation?.default ?? DEFAULT_CONVERSATION_WINDOW, label: "Sin memoria" }];

  elements.conversationWindowSelect.innerHTML = "";
  for (const preset of presets) {
    const option = document.createElement("option");
    option.value = String(Number(preset.value));
    option.textContent = `${Number(preset.value)} - ${preset.label}`;
    elements.conversationWindowSelect.appendChild(option);
  }

  const preferred = currentValue || String(Number(conversation?.default ?? DEFAULT_CONVERSATION_WINDOW));
  if (Array.from(elements.conversationWindowSelect.options).some((option) => option.value === preferred)) {
    elements.conversationWindowSelect.value = preferred;
  }
}

async function loadChatModels() {
  if (!backendBaseUrl()) {
    replaceModelOptions(fallbackModels);
    return;
  }
  try {
    const { data } = await fetchJsonWithLatency("/api/models/chat");
    replaceModelOptions(Array.isArray(data?.items) ? data.items : []);
  } catch (error) {
    replaceModelOptions(fallbackModels);
    setStatus(elements.chatStatus, `Modelos fallback: ${visibleChatErrorMessage(error)}`, "muted");
  }
}

async function loadChatOptions() {
  if (!backendBaseUrl()) {
    replaceTemperatureOptions(fallbackGenerationOptions.temperature);
    applyTopPOptions(fallbackGenerationOptions.top_p);
    applyTopKOptions(fallbackGenerationOptions.top_k);
    replaceConversationOptions({ default: DEFAULT_CONVERSATION_WINDOW });
    return;
  }
  try {
    const { data } = await fetchJsonWithLatency("/api/chat/options");
    const generationOptions = data?.generation;
    replaceTemperatureOptions(generationOptions?.temperature ?? data?.temperature);
    applyTopPOptions(generationOptions?.top_p);
    applyTopKOptions(generationOptions?.top_k);
    replaceConversationOptions(data?.conversation);
  } catch {
    replaceTemperatureOptions(fallbackGenerationOptions.temperature);
    applyTopPOptions(fallbackGenerationOptions.top_p);
    applyTopKOptions(fallbackGenerationOptions.top_k);
    replaceConversationOptions({ default: DEFAULT_CONVERSATION_WINDOW });
  }
}

function clearInspection() {
  elements.retrievalStatus.textContent = "-";
  elements.evidenceUsed.textContent = "-";
  elements.fallbackUsed.textContent = "-";
  elements.chunksFound.textContent = "-";
  elements.providerModel.textContent = "-";
  elements.responseTemperature.textContent = "-";
  elements.responseTopP.textContent = "-";
  elements.responseTopK.textContent = "-";
  elements.traceId.textContent = "-";
  elements.chatLatency.textContent = "-";
  elements.warningsText.textContent = "-";
}

function renderChatMessages() {
  elements.chatMessages.innerHTML = "";
  for (const message of chatState.messages) {
    const item = document.createElement("article");
    item.className = `chat-message ${message.role}`;

    const avatar = document.createElement("span");
    avatar.className = "chat-avatar";
    avatar.textContent = message.role === "user" ? "U" : "N";

    const bubble = document.createElement("div");
    bubble.className = "chat-bubble";

    const label = document.createElement("p");
    label.className = "chat-label";
    label.textContent = message.role === "user" ? "User input" : "NucleoChat response";

    const body = document.createElement("p");
    body.textContent = message.text;
    bubble.append(label, body);

    if (message.contentType === "image" && message.imageUrl) {
      const image = document.createElement("img");
      image.className = "chat-generated-image";
      image.src = message.imageUrl;
      image.alt = message.imageFilename ? `Imagen generada: ${message.imageFilename}` : "Imagen generada";
      image.loading = "lazy";
      bubble.appendChild(image);
    }

    if (message.meta?.length) {
      const meta = document.createElement("div");
      meta.className = "chat-meta";
      for (const [name, value] of message.meta) {
        const pill = document.createElement("span");
        pill.textContent = `${name}: ${valueOrDash(value)}`;
        meta.appendChild(pill);
      }
      bubble.appendChild(meta);
    }

    item.append(avatar, bubble);
    elements.chatMessages.appendChild(item);
  }
  elements.chatMessages.scrollTop = elements.chatMessages.scrollHeight;
}

function appendChatMessage(message) {
  chatState.messages.push(message);
  renderChatMessages();
}

function renderEvidence(data, useRag) {
  const chunks = Array.isArray(data.chunks) ? data.chunks : [];
  const filenames = Array.isArray(data.source_filenames) ? data.source_filenames : [];
  const chunkIds = Array.isArray(data.chunk_ids) ? data.chunk_ids : [];
  const scores = Array.isArray(data.scores) ? data.scores : [];
  const total = Math.max(chunks.length, filenames.length, chunkIds.length, scores.length);

  elements.evidenceList.innerHTML = "";
  if (!useRag) {
    elements.evidenceList.innerHTML = '<p class="muted-text">RAG desactivado para este mensaje.</p>';
    return;
  }
  if (!total) {
    elements.evidenceList.innerHTML = '<p class="muted-text">No hay evidencia documental en la respuesta.</p>';
    return;
  }

  for (let index = 0; index < total; index += 1) {
    const item = document.createElement("article");
    item.className = "evidence-item";
    item.innerHTML = `
      <div class="evidence-meta">
        <span>filename: ${valueOrDash(filenames[index])}</span>
        <span>chunk_id: ${valueOrDash(chunkIds[index])}</span>
        <span>score: ${valueOrDash(scores[index])}</span>
      </div>
    `;
    const snippet = document.createElement("pre");
    snippet.textContent = truncateText(chunks[index], 800);
    item.appendChild(snippet);
    elements.evidenceList.appendChild(item);
  }
}

function renderChatResponse(data, latencyMs, useRag) {
  const answer = data?.document_path
    ? `Documento creado: ${data.document_path}${data?.document_filename ? ` (${data.document_filename})` : ""}`
    : (data?.answer ?? data?.response ?? "");
  const traceId = data?.trace_id || data?.request_id;
  const chunks = Array.isArray(data?.chunks) ? data.chunks : [];
  const warnings = Array.isArray(data?.warnings) ? data.warnings : [];
  const effectiveUseRag = typeof data?.use_rag === "boolean" ? data.use_rag : useRag;

  elements.retrievalStatus.textContent = valueOrDash(data?.retrieval_status);
  elements.evidenceUsed.textContent = valueOrDash(data?.evidence_used);
  elements.fallbackUsed.textContent = valueOrDash(data?.fallback_used);
  elements.chunksFound.textContent = String(chunks.length);
  elements.providerModel.textContent = `${valueOrDash(data?.provider)} / ${valueOrDash(data?.model)}`;
  elements.responseTemperature.textContent = formatTemperature(data?.temperature);
  elements.responseTopP.textContent = formatFloat(data?.top_p, 2);
  elements.responseTopK.textContent = metricOrNA(data?.top_k, (value) => Number(value).toFixed(0));
  elements.traceId.textContent = valueOrDash(traceId);
  elements.chatLatency.textContent = String(data?.latency_ms ?? latencyMs);
  elements.warningsText.textContent = warnings.length ? warnings.map((warning) => typeof warning === "string" ? warning : prettyJson(warning)).join("\n") : "-";
  elements.chatRaw.textContent = prettyJson(summarizeChatPayload(data));
  renderEvidence(data || {}, effectiveUseRag);

  const contentType = data?.content_type === "image" ? "image" : "text";
  const imageUrl = contentType === "image" ? resolveChatImageUrl(data?.image_url) : "";

  appendChatMessage({
    role: "assistant",
    text: answer || "(respuesta vacia)",
    contentType,
    imageUrl,
    imageFilename: data?.image_filename,
    meta: [
      ["provider", data?.provider],
      ["model", data?.model],
      ["command", data?.command],
      ["tool", data?.tool_called],
      ["retrieval", data?.retrieval_status],
      ["latency_ms", data?.latency_ms ?? latencyMs],
      ["trace_id", traceId ? String(traceId).slice(0, 8) : "-"],
    ],
  });
}

function buildChatPayload(message) {
  const selected = selectedProviderModel();
  const selectedTemperature = numberOrNull(elements.temperatureSelect.value);
  const selectedTopP = normalizeTopPInputValue();
  const selectedTopK = normalizeTopKInputValue();
  const selectedConversationWindow = Number.parseInt(elements.conversationWindowSelect.value || "0", 10);
  return {
    message,
    provider: selected.provider || DEFAULT_CHAT_PROVIDER,
    model: selected.model || DEFAULT_CHAT_MODEL,
    temperature: selectedTemperature === null ? DEFAULT_CHAT_TEMPERATURE : selectedTemperature,
    top_p: selectedTopP,
    top_k: selectedTopK,
    use_rag: elements.useRagInput.checked,
    conversation_id: ensureConversationId(),
    conversation_window: Number.isFinite(selectedConversationWindow) ? selectedConversationWindow : DEFAULT_CONVERSATION_WINDOW,
  };
}

function prefillCreateDocumentCommand() {
  const currentMessage = elements.messageInput.value.trim();
  if (!currentMessage) {
    elements.messageInput.value = `${CREATE_DOCUMENT_PREFIX} `;
  } else if (!isCreateDocumentCommand(currentMessage)) {
    elements.messageInput.value = `${CREATE_DOCUMENT_PREFIX} ${currentMessage}`;
  }
  elements.useRagInput.checked = false;
  elements.messageInput.focus();
  elements.messageInput.style.height = "";
  elements.messageInput.style.height = `${Math.min(elements.messageInput.scrollHeight, 180)}px`;
}

function setChatPending(isPending, isImageRequest = false) {
  elements.chatButton.disabled = isPending;
  elements.chatButton.textContent = isPending ? (isImageRequest ? "Generando imagen..." : "Enviando...") : "Enviar";
}

async function sendChat(event) {
  event?.preventDefault();
  updateBackendLinks();
  const message = elements.messageInput.value.trim();
  if (!message) {
    setStatus(elements.chatStatus, "Escribe un mensaje antes de enviar", "error");
    return;
  }

  const payload = buildChatPayload(message);
  const imageCommand = parseImageCommand(message);
  const imageRequest = imageCommand !== null;
  if (imageRequest && !imageCommand.instruction) {
    setStatus(elements.chatStatus, `${imageCommand.prefix} necesita una descripción`, "error");
    return;
  }
  if (!payload.model) {
    setStatus(elements.chatStatus, "Selecciona un modelo valido antes de enviar", "error");
    return;
  }

  if (chatState.abortController) chatState.abortController.abort();
  chatState.abortController = new AbortController();
  setChatPending(true, false);
  setStatus(
    elements.chatStatus,
    imageRequest ? "Esperando la respuesta del modelo de texto..." : "Enviando a /chat...",
    "muted",
  );
  clearInspection();
  elements.chatRaw.textContent = prettyJson({ request: payload });
  appendChatMessage({ role: "user", text: payload.message });
  elements.messageInput.value = "";
  elements.messageInput.style.height = "";
  let requestPhase = imageRequest ? "text" : "chat";

  try {
    if (imageRequest) {
      const textPayload = {
        ...payload,
        message: imageCommand.instruction,
        use_rag: false,
      };
      console.info("[api] POST /chat text phase payload", textPayload);
      const textResult = await fetchJsonWithLatency("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: chatState.abortController.signal,
        body: JSON.stringify(textPayload),
      });
      if (typeof textResult.data?.answer !== "string" || !textResult.data.answer.trim()) {
        const error = new Error("El modelo de texto no devolvió una respuesta válida; no se activó /imagen.");
        error.code = "image_text_response_missing";
        throw error;
      }
      renderChatResponse(textResult.data, textResult.latencyMs, false);

      requestPhase = "image";
      setChatPending(true, true);
      setStatus(elements.chatStatus, "Texto recibido. Generando imagen con ComfyUI...", "muted");
      elements.chatRaw.textContent = prettyJson({ request: payload, phase: "image" });
      console.info("[api] POST /chat image phase payload", payload);
      const imageResult = await fetchJsonWithLatency("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: chatState.abortController.signal,
        timeoutMs: IMAGE_REQUEST_TIMEOUT_MS,
        body: JSON.stringify(payload),
      });
      renderChatResponse(imageResult.data, imageResult.latencyMs, false);
      setStatus(elements.chatStatus, "Respuesta e imagen recibidas", "ok");
    } else {
      console.info("[api] POST /chat payload", payload);
      const { data, latencyMs } = await fetchJsonWithLatency("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: chatState.abortController.signal,
        body: JSON.stringify(payload),
      });
      renderChatResponse(data, latencyMs, payload.use_rag);
      setStatus(elements.chatStatus, "Respuesta recibida", "ok");
    }
  } catch (error) {
    const messageText = visibleChatErrorMessage(error);
    const textWasAlreadyRendered = requestPhase === "image";
    setStatus(
      elements.chatStatus,
      textWasAlreadyRendered ? "La imagen ha fallado; la respuesta de texto se conserva" : "Error llamando a /chat",
      "error",
    );
    elements.chatLatency.textContent = error.latencyMs ? String(error.latencyMs) : "-";
    elements.warningsText.textContent = textWasAlreadyRendered
      ? "ComfyUI ha fallado después de completar la respuesta de texto."
      : "La llamada al backend ha fallado.";
    elements.chatRaw.textContent = error.data ? prettyJson(error.data) : messageText;
    if (!textWasAlreadyRendered) renderEvidence({}, payload.use_rag);
    appendChatMessage({
      role: "assistant",
      text: messageText,
      meta: [["provider", "fastapi"], ["retrieval", "error"], ["latency_ms", error.latencyMs || "-"]],
    });
  } finally {
    chatState.abortController = null;
    setChatPending(false);
  }
}

async function checkHealth() {
  updateBackendLinks();
  setStatus(elements.healthStatus, "Consultando /health...", "muted");
  const baseUrlState = backendBaseUrlState();
  if (!baseUrlState.ok) {
    const error = createBackendBaseUrlError(baseUrlState);
    console.error("[backend] health failed", error);
    renderBackendStatusDetail({
      baseUrl: baseUrlState.baseUrl || "-",
      endpoint: "-",
      technicalMessage: error.message,
      warning: baseUrlState.code === "cloudflared_command_instead_of_public_url" ? baseUrlState.message : "",
      extractedUrl: baseUrlState.extractedUrl || "",
    });
    setStatus(elements.healthStatus, visibleChatErrorMessage(error), "error");
    return;
  }

  const healthUrl = `${baseUrlState.baseUrl}/health`;
  try {
    const { data, latencyMs } = await fetchJsonWithLatency("/health");
    renderBackendStatusDetail({
      baseUrl: baseUrlState.baseUrl,
      endpoint: healthUrl,
      httpStatus: 200,
      technicalMessage: valueOrDash(data.status || "ok"),
    });
    setStatus(elements.healthStatus, `${valueOrDash(data.status || "ok")} (${latencyMs} ms)`, "ok");
  } catch (error) {
    console.error("[backend] health failed", error);
    renderBackendStatusDetail({
      baseUrl: baseUrlState.baseUrl,
      endpoint: healthUrl,
      httpStatus: error?.status ?? "-",
      technicalMessage: error?.data?.detail?.message || error?.message || "unknown_error",
    });
    setStatus(elements.healthStatus, visibleChatErrorMessage(error), "error");
  }
}

function setActiveSidePanel(panelName) {
  elements.sideTabs.forEach((button) => {
    const isActive = button.dataset.sideTab === panelName;
    button.classList.toggle("active", isActive);
    button.setAttribute("aria-selected", String(isActive));
  });

  elements.sidePanels.forEach((panel) => {
    const isActive = panel.dataset.sidePanel === panelName;
    panel.classList.toggle("active", isActive);
    panel.hidden = !isActive;
  });
}

function setActiveMainPanel(panelName) {
  elements.mainTabs.forEach((button) => {
    const isActive = button.dataset.mainTab === panelName;
    button.classList.toggle("active", isActive);
    button.setAttribute("aria-selected", String(isActive));
  });

  elements.mainPanels.forEach((panel) => {
    const isActive = panel.dataset.mainPanel === panelName;
    panel.classList.toggle("active", isActive);
    panel.hidden = !isActive;
  });
}

function percentile(values, percentileValue) {
  const filtered = values.filter((value) => typeof value === "number" && Number.isFinite(value)).sort((a, b) => a - b);
  if (!filtered.length) {
    return null;
  }
  if (filtered.length === 1) {
    return filtered[0];
  }
  const position = (percentileValue / 100) * (filtered.length - 1);
  const lowerIndex = Math.floor(position);
  const upperIndex = Math.ceil(position);
  if (lowerIndex === upperIndex) {
    return filtered[lowerIndex];
  }
  const weight = position - lowerIndex;
  return filtered[lowerIndex] + (filtered[upperIndex] - filtered[lowerIndex]) * weight;
}

function mean(values) {
  const filtered = values.filter((value) => typeof value === "number" && Number.isFinite(value));
  if (!filtered.length) {
    return null;
  }
  return filtered.reduce((sum, value) => sum + value, 0) / filtered.length;
}

function rate(count, total) {
  if (!total) {
    return null;
  }
  return count / total;
}

function parseRunDate(run) {
  const rawValue = run?.created_at || run?.timestamp;
  if (typeof rawValue !== "string" || !rawValue.trim()) {
    return null;
  }
  const parsed = new Date(rawValue);
  if (Number.isNaN(parsed.getTime())) {
    return null;
  }
  return parsed;
}

function matchesRunFilters(run) {
  if (elements.runsFilterModel.value !== "all" && (run.model || "") !== elements.runsFilterModel.value) {
    return false;
  }
  if (elements.runsFilterProvider.value !== "all" && (run.provider || "") !== elements.runsFilterProvider.value) {
    return false;
  }
  if (elements.runsFilterStatus.value !== "all" && (run.status || "") !== elements.runsFilterStatus.value) {
    return false;
  }
  if (elements.runsFilterUseRag.value !== "all") {
    const wanted = elements.runsFilterUseRag.value === "true";
    if (run.use_rag !== wanted) {
      return false;
    }
  }
  const runDate = parseRunDate(run);
  if (elements.runsFilterDateFrom.value) {
    if (runDate === null) {
      return false;
    }
    const fromDate = new Date(`${elements.runsFilterDateFrom.value}T00:00:00`);
    if (runDate < fromDate) {
      return false;
    }
  }
  if (elements.runsFilterDateTo.value) {
    if (runDate === null) {
      return false;
    }
    const toDate = new Date(`${elements.runsFilterDateTo.value}T23:59:59.999`);
    if (runDate > toDate) {
      return false;
    }
  }
  return true;
}

function filteredRuns() {
  return runsState.runs.filter(matchesRunFilters);
}

function setSelectOptions(select, values, placeholder = "All") {
  const current = select.value || "all";
  select.innerHTML = "";
  const allOption = document.createElement("option");
  allOption.value = "all";
  allOption.textContent = placeholder;
  select.appendChild(allOption);
  values.forEach((value) => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = value;
    select.appendChild(option);
  });
  if (Array.from(select.options).some((option) => option.value === current)) {
    select.value = current;
  } else {
    select.value = "all";
  }
}

function resetRunsFiltersToDefault() {
  elements.runsFilterModel.value = "all";
  elements.runsFilterProvider.value = "all";
  elements.runsFilterUseRag.value = "all";
  elements.runsFilterStatus.value = "all";
  elements.runsFilterDateFrom.value = "";
  elements.runsFilterDateTo.value = "";
}

function renderRunsFilters() {
  const modelValues = [...new Set(runsState.runs.map((run) => run.model).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  const providerValues = [...new Set(runsState.runs.map((run) => run.provider).filter(Boolean))].sort((a, b) => a.localeCompare(b));
  setSelectOptions(elements.runsFilterModel, modelValues, "All");
  setSelectOptions(elements.runsFilterProvider, providerValues, "All");
}

function renderRunsMetricCards(runs) {
  const totalRuns = runs.length;
  const okRuns = runs.filter((run) => String(run.status || "").toLowerCase() === "ok").length;
  const errorRuns = runs.filter((run) => String(run.status || "").toLowerCase() === "error").length;
  const avgLatency = mean(runs.map((run) => numberOrNull(run.latency_ms)));
  const p95Latency = percentile(runs.map((run) => numberOrNull(run.latency_ms)), 95);
  const avgTokensPerSecond = mean(runs.map((run) => numberOrNull(run.output_tokens_per_second)));
  const ragRuns = runs.filter((run) => run.use_rag === true);
  const ragHitRate = rate(ragRuns.filter((run) => run.retrieval_status === "EVIDENCE_FOUND").length, ragRuns.length);
  const fallbackRate = rate(runs.filter((run) => run.fallback_used === true).length, totalRuns);

  elements.runsTotalRuns.textContent = metricOrNA(totalRuns, String);
  elements.runsOkRuns.textContent = metricOrNA(okRuns, String);
  elements.runsErrorRate.textContent = metricOrNA(rate(errorRuns, totalRuns), formatPercent);
  elements.runsAvgLatency.textContent = metricOrNA(avgLatency, formatMs);
  elements.runsP95Latency.textContent = metricOrNA(p95Latency, formatMs);
  elements.runsAvgTokensPerSecond.textContent = metricOrNA(avgTokensPerSecond, (value) => `${value.toFixed(1)} tok/s`);
  elements.runsRagHitRate.textContent = metricOrNA(ragHitRate, formatPercent);
  elements.runsFallbackRate.textContent = metricOrNA(fallbackRate, formatPercent);
}

function renderBarChart(container, rows, formatter) {
  container.innerHTML = "";
  if (!rows.length) {
    container.className = "chart-list empty-state";
    container.textContent = "Sin datos";
    return;
  }

  container.className = "chart-list";
  const maxValue = Math.max(...rows.map((row) => row.value), 0);
  rows.forEach((row) => {
    const item = document.createElement("div");
    item.className = "chart-row";
    const width = maxValue > 0 ? Math.max(4, Math.round((row.value / maxValue) * 100)) : 4;
    item.innerHTML = `
      <span class="chart-label"></span>
      <span class="chart-track"><span class="chart-fill" style="width:${width}%"></span></span>
      <span class="chart-value"></span>
    `;
    item.querySelector(".chart-label").textContent = row.label;
    item.querySelector(".chart-value").textContent = formatter(row.value);
    container.appendChild(item);
  });
}

function buildModelRows(runs, valueSelector) {
  const grouped = new Map();
  runs.forEach((run) => {
    const key = `${run.provider || "n/a"} / ${run.model || "n/a"}`;
    if (!grouped.has(key)) {
      grouped.set(key, []);
    }
    grouped.get(key).push(run);
  });
  return [...grouped.entries()]
    .map(([label, modelRuns]) => ({ label, value: valueSelector(modelRuns) }))
    .filter((row) => row.value !== null && row.value !== undefined && !Number.isNaN(row.value))
    .sort((a, b) => b.value - a.value);
}

function renderRunsCharts(runs) {
  renderBarChart(
    elements.runsLatencyByModel,
    buildModelRows(runs, (modelRuns) => mean(modelRuns.map((run) => numberOrNull(run.latency_ms)))),
    formatMs
  );
  renderBarChart(
    elements.runsTokensByModel,
    buildModelRows(runs, (modelRuns) => mean(modelRuns.map((run) => numberOrNull(run.output_tokens_per_second)))),
    (value) => `${value.toFixed(1)} tok/s`
  );
  renderBarChart(
    elements.runsErrorRateByModel,
    buildModelRows(
      runs,
      (modelRuns) => rate(modelRuns.filter((run) => String(run.status || "").toLowerCase() === "error").length, modelRuns.length)
    ),
    formatPercent
  );
}

function renderRunsQuickSummary(runs) {
  if (!runs.length) {
    elements.runsQuickSummary.className = "empty-state";
    elements.runsQuickSummary.textContent = "Sin runs para resumir.";
    return;
  }
  elements.runsQuickSummary.className = "summary-list";
  elements.runsQuickSummary.innerHTML = "";
  runs.slice(0, 5).forEach((run) => {
    const row = document.createElement("div");
    row.className = "summary-row";
    row.innerHTML = `
      <span>${valueOrDash(run.created_at || run.timestamp)}</span>
      <span>${valueOrDash(run.provider)} / ${valueOrDash(run.model)}</span>
      <span>${valueOrDash(run.status)}</span>
    `;
    elements.runsQuickSummary.appendChild(row);
  });
}

function statusClassName(run) {
  const classes = [];
  if (String(run.status || "").toLowerCase() === "error") {
    classes.push("is-error");
  }
  if (run.fallback_used === true) {
    classes.push("is-fallback");
  }
  if (String(run.retrieval_status || "").toUpperCase() === "NO_EVIDENCE") {
    classes.push("is-no-evidence");
  }
  if (String(run.retrieval_status || "").toUpperCase() === "NO_EVIDENCE_FOR_ANSWER") {
    classes.push("is-no-evidence");
  }
  return classes.join(" ");
}

function runCellText(value, formatter = null) {
  if (value === null || value === undefined || value === "") {
    return "n/a";
  }
  return formatter ? formatter(value) : String(value);
}

function renderRunsTable(runs) {
  elements.runsTableBody.innerHTML = "";
  if (!runs.length) {
    elements.runsTableBody.innerHTML = '<tr><td colspan="11">No hay runs para los filtros actuales.</td></tr>';
    return;
  }

  runs.forEach((run) => {
    const row = document.createElement("tr");
    row.className = statusClassName(run);
    row.dataset.traceId = run.trace_id || "";
    row.innerHTML = `
      <td>${runCellText(run.created_at || run.timestamp)}</td>
      <td>${runCellText(run.trace_id)}</td>
      <td>${runCellText(run.model)}</td>
      <td>${runCellText(run.provider)}</td>
      <td>${runCellText(run.use_rag)}</td>
      <td>${runCellText(run.retrieval_status)}</td>
      <td>${runCellText(run.latency_ms, (value) => Math.round(value))}</td>
      <td>${runCellText(run.tokens_total, (value) => Number(value).toFixed(0))}</td>
      <td>${runCellText(run.output_tokens_per_second, (value) => Number(value).toFixed(1))}</td>
      <td>${runCellText(run.fallback_used)}</td>
      <td>${runCellText(run.status)}</td>
    `;
    row.addEventListener("click", () => openRunDetail(run.trace_id));
    elements.runsTableBody.appendChild(row);
  });
}

function applyRunsFilters() {
  runsState.filteredRuns = filteredRuns();
  renderRunsMetricCards(runsState.filteredRuns);
  renderRunsCharts(runsState.filteredRuns);
  renderRunsQuickSummary(runsState.filteredRuns);
  renderRunsTable(runsState.filteredRuns);
}

async function loadRunsDashboard() {
  if (!backendBaseUrl()) {
    runsState.stats = null;
    runsState.runs = [];
    runsState.filteredRuns = [];
    renderRunsFilters();
    applyRunsFilters();
    setStatus(elements.runsStatus, "Backend base URL no configurada", "error");
    return;
  }

  setStatus(elements.runsStatus, "Cargando runs guardados...", "muted");
  try {
    const [{ data: statsData }, { data: runsData }] = await Promise.all([
      fetchJsonWithLatency("/api/chat-runs/stats"),
      fetchJsonWithLatency("/api/chat-runs?limit=1000"),
    ]);
    runsState.stats = statsData;
    runsState.runs = Array.isArray(runsData?.items) ? runsData.items : [];
    if (!runsState.loaded) {
      resetRunsFiltersToDefault();
    }
    runsState.loaded = true;
    renderRunsFilters();
    applyRunsFilters();
    setStatus(elements.runsStatus, runsState.runs.length ? "Runs cargados" : "No hay runs guardados", "ok");
  } catch (error) {
    runsState.stats = null;
    runsState.runs = [];
    runsState.filteredRuns = [];
    if (!runsState.loaded) {
      resetRunsFiltersToDefault();
    }
    renderRunsFilters();
    applyRunsFilters();
    setStatus(elements.runsStatus, visibleChatErrorMessage(error), "error");
  }
}

function closeRunDetail() {
  elements.runDetailModal.hidden = true;
}

function renderRunDetail(detail) {
  elements.runDetailTraceId.textContent = valueOrDash(detail.trace_id);
  elements.runDetailProviderModel.textContent = `${valueOrDash(detail.provider)} / ${valueOrDash(detail.model)}`;
  elements.runDetailTemperature.textContent = formatTemperature(detail.temperature);
  elements.runDetailTopP.textContent = formatFloat(detail.top_p, 2);
  elements.runDetailTopK.textContent = metricOrNA(detail.top_k, (value) => Number(value).toFixed(0));
  elements.runDetailUseRag.textContent = valueOrDash(detail.use_rag);
  elements.runDetailLatency.textContent = metricOrNA(detail.latency_ms, formatMs);
  elements.runDetailTokensTotal.textContent = metricOrNA(detail.tokens_total, (value) => Number(value).toFixed(0));
  elements.runDetailTokensPerSecond.textContent = metricOrNA(detail.output_tokens_per_second, (value) => `${Number(value).toFixed(1)} tok/s`);
  elements.runDetailRetrievalStatus.textContent = valueOrDash(detail.retrieval_status);
  elements.runDetailFallbackUsed.textContent = valueOrDash(detail.fallback_used);
  elements.runDetailErrorCode.textContent = valueOrDash(detail.error_code);
  elements.runDetailErrorMessage.textContent = valueOrDash(detail.error_message);
  elements.runDetailChunkIds.textContent = Array.isArray(detail.chunk_ids) && detail.chunk_ids.length ? detail.chunk_ids.join(", ") : "n/a";
  elements.runDetailSourceFilenames.textContent = Array.isArray(detail.source_filenames) && detail.source_filenames.length ? detail.source_filenames.join(", ") : "n/a";
  elements.runDetailConfig.textContent = prettyJson({
    requested_model: detail.requested_model,
    temperature: detail.temperature,
    max_tokens: detail.max_tokens,
    top_p: detail.top_p,
    top_k: detail.top_k,
    generation_config: detail.generation_config,
    answer_mode: detail.answer_mode,
    warnings: detail.warnings || [],
  });
  elements.runDetailEvidence.textContent = prettyJson({
    retrieval_status: detail.retrieval_status,
    chunk_ids: detail.chunk_ids || [],
    document_ids: detail.document_ids || [],
    source_filenames: detail.source_filenames || [],
    evidence_used: detail.evidence_used,
    fallback_used: detail.fallback_used,
    fallback_reason: detail.fallback_reason,
  });
  elements.runDetailError.textContent = prettyJson({
    status: detail.status,
    error_code: detail.error_code,
    error_message: detail.error_message,
  });
}

async function openRunDetail(traceId) {
  if (!traceId) {
    return;
  }
  elements.runDetailModal.hidden = false;
  setStatus(elements.runDetailStatus, "Cargando detalle...", "muted");
  try {
    const { data } = await fetchJsonWithLatency(`/api/chat-runs/${encodeURIComponent(traceId)}`);
    renderRunDetail(data);
    setStatus(elements.runDetailStatus, "Detalle cargado", "ok");
  } catch (error) {
    setStatus(elements.runDetailStatus, visibleChatErrorMessage(error), "error");
    elements.runDetailConfig.textContent = "n/a";
    elements.runDetailEvidence.textContent = "n/a";
    elements.runDetailError.textContent = error.data ? prettyJson(error.data) : visibleChatErrorMessage(error);
  }
}

function init() {
  ensureConversationId();
  const savedBackendUrl = localStorage.getItem("locales.backendUrl");
  const savedTopP = localStorage.getItem("locales.chatTopP");
  const savedTopK = localStorage.getItem("locales.chatTopK");
  if (savedBackendUrl) elements.backendUrl.value = savedBackendUrl;
  if (savedTopP) elements.topPInput.value = savedTopP;
  if (savedTopK) elements.topKInput.value = savedTopK;
  if (!elements.backendUrl.value && DEFAULT_BACKEND_URL) elements.backendUrl.value = DEFAULT_BACKEND_URL;
  renderGenerationControlValues();
  normalizeTopPInputValue();
  normalizeTopKInputValue();

  updateBackendLinks();
  replaceModelOptions(fallbackModels);
  renderChatMessages();
  if (!backendBaseUrl()) {
    const backendError = createBackendBaseUrlError(backendBaseUrlState());
    setStatus(elements.healthStatus, visibleChatErrorMessage(backendError), "error");
    setStatus(elements.chatStatus, visibleChatErrorMessage(backendError), "error");
    setStatus(elements.runsStatus, visibleChatErrorMessage(backendError), "error");
  }
  loadChatModels();
  loadChatOptions();
  loadRunsDashboard();

  elements.backendUrl.addEventListener("change", () => {
    normalizeBackendUrlInputValue();
    updateBackendLinks();
    loadChatModels();
    loadChatOptions();
    loadRunsDashboard();
  });
  elements.backendUrl.addEventListener("input", updateBackendLinks);
  elements.modelSelect.addEventListener("change", () => {
    const selected = selectedProviderModel();
    localStorage.setItem("locales.chatModel", modelOptionValue(selected));
    localStorage.setItem("locales.chatModelKey", modelOptionKey(selected.provider, selected.model));
  });
  elements.temperatureSelect.addEventListener("change", () => localStorage.setItem("locales.chatTemperature", elements.temperatureSelect.value));
  elements.topPInput.addEventListener("input", () => {
    renderGenerationControlValues();
  });
  elements.topPInput.addEventListener("change", () => {
    localStorage.setItem("locales.chatTopP", String(normalizeTopPInputValue()));
  });
  elements.topKInput.addEventListener("input", () => {
    renderGenerationControlValues();
  });
  elements.topKInput.addEventListener("change", () => {
    localStorage.setItem("locales.chatTopK", String(normalizeTopKInputValue()));
  });
  elements.conversationWindowSelect.addEventListener("change", () => {
    localStorage.setItem("locales.chatConversationWindow", elements.conversationWindowSelect.value);
  });
  elements.healthButton.addEventListener("click", checkHealth);
  elements.chatForm.addEventListener("submit", sendChat);
  elements.createDocumentButton.addEventListener("click", prefillCreateDocumentCommand);
  elements.sideTabs.forEach((button) => {
    button.addEventListener("click", () => setActiveSidePanel(button.dataset.sideTab));
  });
  elements.mainTabs.forEach((button) => {
    button.addEventListener("click", () => setActiveMainPanel(button.dataset.mainTab));
  });
  [
    elements.runsFilterModel,
    elements.runsFilterProvider,
    elements.runsFilterUseRag,
    elements.runsFilterStatus,
    elements.runsFilterDateFrom,
    elements.runsFilterDateTo,
  ].forEach((select) => {
    select.addEventListener("change", applyRunsFilters);
  });
  elements.closeRunDetailButtons.forEach((button) => {
    button.addEventListener("click", closeRunDetail);
  });
  elements.messageInput.addEventListener("input", () => {
    elements.messageInput.style.height = "";
    elements.messageInput.style.height = `${Math.min(elements.messageInput.scrollHeight, 180)}px`;
  });
  elements.messageInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      elements.chatForm.requestSubmit();
    }
  });
}

init();
