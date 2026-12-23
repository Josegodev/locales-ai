(() => {
  "use strict";

  function configureLocalBackendFromPage() {
    const { hostname, protocol } = window.location;
    const isPrivateHost = hostname === "localhost"
      || hostname === "127.0.0.1"
      || hostname === "::1"
      || hostname === "[::1]"
      || /^10\./.test(hostname)
      || /^192\.168\./.test(hostname)
      || /^172\.(1[6-9]|2\d|3[01])\./.test(hostname);

    if (!isPrivateHost || !["http:", "https:"].includes(protocol)) return;

    const backendUrl = new URL(window.location.href);
    backendUrl.port = "8000";
    window.__LOCALES_RUNTIME_CONFIG__ = {
      ...(window.__LOCALES_RUNTIME_CONFIG__ || {}),
      BACKEND_BASE_URL: backendUrl.origin,
    };
  }

  configureLocalBackendFromPage();

  const apiClient = window.LOCALES_API_CLIENT;
  const $ = (selector) => document.querySelector(selector);
  const elements = {
    characterList: $("#characterList"),
    sessionList: $("#sessionList"),
    messageList: $("#messageList"),
    memoryList: $("#memoryList"),
    emptyState: $("#emptyState"),
    activeAvatar: $("#activeAvatar"),
    activeTitle: $("#activeTitle"),
    activeTagline: $("#activeTagline"),
    chatForm: $("#chatForm"),
    messageInput: $("#messageInput"),
    sendChat: $("#sendChat"),
    stopChat: $("#stopChat"),
    chatStatus: $("#chatStatus"),
    explicitImage: $("#explicitImage"),
    debugMode: $("#debugMode"),
    sceneEditor: $("#sceneEditor"),
    saveScene: $("#saveScene"),
    memoryForm: $("#memoryForm"),
    memoryType: $("#memoryType"),
    memoryContent: $("#memoryContent"),
    memoryPinned: $("#memoryPinned"),
    addMemory: $("#addMemory"),
    autoImage: $("#autoImage"),
    imageFrequency: $("#imageFrequency"),
    imageModel: $("#imageModel"),
    activeReference: $("#activeReference"),
    debugPanel: $("#debugPanel"),
    debugOutput: $("#debugOutput"),
    ollamaHealth: $("#ollamaHealth"),
    comfyHealth: $("#comfyHealth"),
    newCharacter: $("#newCharacter"),
    editCharacter: $("#editCharacter"),
    deleteCharacter: $("#deleteCharacter"),
    newSession: $("#newSession"),
    renameSession: $("#renameSession"),
    deleteSession: $("#deleteSession"),
    characterDialog: $("#characterDialog"),
    characterForm: $("#characterForm"),
    characterDialogTitle: $("#characterDialogTitle"),
    characterId: $("#characterId"),
    characterName: $("#characterName"),
    characterTagline: $("#characterTagline"),
    characterPersonality: $("#characterPersonality"),
    characterSpeech: $("#characterSpeech"),
    characterRules: $("#characterRules"),
    characterScenario: $("#characterScenario"),
    characterGreeting: $("#characterGreeting"),
    characterVisual: $("#characterVisual"),
    characterClothing: $("#characterClothing"),
    characterImageStyle: $("#characterImageStyle"),
    characterNegative: $("#characterNegative"),
    characterSeed: $("#characterSeed"),
    characterImageGrid: $("#characterImageGrid"),
    characterImageFile: $("#characterImageFile"),
    syncCharacterImages: $("#syncCharacterImages"),
    libraryPanel: $("#libraryPanel"),
    inspectorPanel: $("#inspectorPanel"),
    openLibrary: $("#openLibrary"),
    openInspector: $("#openInspector"),
    toast: $("#toast"),
  };

  const state = {
    characters: [],
    sessions: [],
    activeCharacterId: null,
    activeSessionId: null,
    activeSession: null,
    messages: [],
    memories: [],
    images: [],
    characterImages: [],
    imageModels: [],
    stream: null,
    pendingUserId: null,
    toastTimer: null,
  };

  function create(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function errorText(error) {
    return error?.data?.detail?.message
      || error?.data?.detail?.code
      || error?.message
      || "Error inesperado";
  }

  function toast(message, kind = "info") {
    window.clearTimeout(state.toastTimer);
    elements.toast.textContent = message;
    elements.toast.dataset.kind = kind;
    elements.toast.hidden = false;
    state.toastTimer = window.setTimeout(() => { elements.toast.hidden = true; }, 4500);
  }

  async function request(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (!(options.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    const result = await apiClient.fetchJson(path, {
      timeoutMs: options.timeoutMs || 20000,
      ...options,
      headers,
    });
    return result.data;
  }

  function activeCharacter() {
    return state.characters.find((item) => item.id === state.activeCharacterId) || null;
  }

  function activeSessionSummary() {
    return state.sessions.find((item) => item.id === state.activeSessionId) || null;
  }

  function initials(name) {
    return String(name || "RC").split(/\s+/).slice(0, 2).map((part) => part[0] || "").join("").toUpperCase();
  }

  async function loadCharacters(preferredId = state.activeCharacterId) {
    state.characters = await request("/api/roleplay/characters");
    const selected = state.characters.find((item) => item.id === preferredId) || state.characters[0] || null;
    state.activeCharacterId = selected?.id || null;
    renderCharacters();
    await loadCharacterImages();
    await loadSessions();
  }

  async function loadCharacterImages(characterId = state.activeCharacterId, { sync = false } = {}) {
    if (!characterId) {
      state.characterImages = [];
      renderReferenceSelector();
      renderCharacterImages();
      return;
    }
    if (sync) {
      await request(`/api/roleplay/characters/${encodeURIComponent(characterId)}/images/sync`, {
        method: "POST",
        body: "{}",
      });
    }
    const result = await request(`/api/roleplay/characters/${encodeURIComponent(characterId)}/images`);
    if (state.activeCharacterId === characterId || elements.characterId.value === characterId) {
      state.characterImages = result.images || [];
      renderReferenceSelector();
      renderCharacterImages();
    }
  }

  function renderCharacters() {
    elements.characterList.replaceChildren();
    for (const character of state.characters) {
      const button = create("button", `character-item${character.id === state.activeCharacterId ? " active" : ""}`);
      button.type = "button";
      const identity = create("span", "character-item-identity");
      if (character.primary_image?.url) {
        const thumbnail = create("img", "character-thumbnail");
        thumbnail.src = apiClient.buildUrl(character.primary_image.url);
        thumbnail.alt = "";
        identity.append(thumbnail);
      }
      const copy = create("span");
      copy.append(create("strong", "", character.name), create("small", "", character.tagline || "Sin descripción"));
      identity.append(copy);
      button.append(identity);
      button.addEventListener("click", async () => {
        if (state.activeCharacterId === character.id) return;
        abortCurrentStream();
        state.activeCharacterId = character.id;
        state.activeSessionId = null;
        renderCharacters();
        await loadCharacterImages();
        await loadSessions();
      });
      elements.characterList.append(button);
    }
    elements.newSession.disabled = !state.activeCharacterId;
    elements.editCharacter.disabled = !state.activeCharacterId;
  }

  async function loadSessions(preferredId = state.activeSessionId) {
    if (!state.activeCharacterId) {
      state.sessions = [];
      state.activeSessionId = null;
      renderSessions();
      clearSession();
      return;
    }
    state.sessions = await request(`/api/roleplay/sessions?character_id=${encodeURIComponent(state.activeCharacterId)}`);
    const selected = state.sessions.find((item) => item.id === preferredId) || state.sessions[0] || null;
    state.activeSessionId = selected?.id || null;
    renderSessions();
    if (selected) await loadSession(selected.id);
    else clearSession();
  }

  function renderSessions() {
    elements.sessionList.replaceChildren();
    for (const session of state.sessions) {
      const button = create("button", `session-item${session.id === state.activeSessionId ? " active" : ""}`);
      button.type = "button";
      button.append(create("strong", "", session.title), create("small", "", `${session.turn_count} turno(s) · ${session.image_frequency}`));
      button.addEventListener("click", () => selectSession(session.id));
      elements.sessionList.append(button);
    }
  }

  async function selectSession(sessionId) {
    if (state.activeSessionId === sessionId && state.activeSession) return;
    abortCurrentStream();
    state.activeSessionId = sessionId;
    renderSessions();
    await loadSession(sessionId);
    elements.libraryPanel.classList.remove("open");
  }

  async function loadSession(sessionId) {
    const detail = await request(`/api/roleplay/sessions/${sessionId}`);
    if (state.activeSessionId !== sessionId) return;
    state.activeSession = detail;
    state.messages = detail.messages || [];
    state.memories = detail.memories || [];
    state.images = detail.images || [];
    renderSession();
  }

  function clearSession() {
    state.activeSession = null;
    state.messages = [];
    state.memories = [];
    state.images = [];
    renderSession();
  }

  function setSessionControls(enabled) {
    for (const control of [
      elements.messageInput, elements.sendChat, elements.renameSession, elements.deleteSession,
      elements.sceneEditor, elements.saveScene, elements.memoryType, elements.memoryContent,
      elements.memoryPinned, elements.addMemory, elements.autoImage, elements.imageFrequency,
      elements.activeReference,
    ]) control.disabled = !enabled;
  }

  function renderSession() {
    const session = state.activeSession;
    const character = session?.character || activeCharacter();
    elements.activeAvatar.replaceChildren();
    if (character?.primary_image?.url) {
      const avatar = create("img");
      avatar.src = apiClient.buildUrl(character.primary_image.url);
      avatar.alt = `Referencia principal de ${character.name}`;
      elements.activeAvatar.append(avatar);
    } else {
      elements.activeAvatar.textContent = initials(character?.name);
    }
    elements.activeTitle.textContent = session?.title || character?.name || "RolChat";
    elements.activeTagline.textContent = character?.tagline || (character ? "Sin sesión activa" : "Selecciona una sesión");
    elements.emptyState.hidden = Boolean(session);
    elements.messageList.hidden = !session;
    setSessionControls(Boolean(session));
    elements.chatStatus.textContent = session ? "Listo" : "Sin sesión";
    elements.sceneEditor.value = JSON.stringify(session?.scene_state || {}, null, 2);
    elements.autoImage.checked = Boolean(session?.auto_image_enabled);
    elements.imageFrequency.value = session?.image_frequency || "medium";
    renderReferenceSelector();
    renderMessages();
    renderMemories();
  }

  function renderReferenceSelector() {
    const references = state.characterImages.filter((item) => item.image_type === "reference");
    elements.activeReference.replaceChildren();
    const primary = references.find((item) => item.is_primary) || references[0] || null;
    const automatic = create(
      "option",
      "",
      primary ? `Automática · ${primary.filename} (primary)` : "Sin referencias",
    );
    automatic.value = "";
    elements.activeReference.append(automatic);
    for (const image of references) {
      const option = create("option", "", `${image.is_primary ? "●" : "○"} ${image.filename}`);
      option.value = String(image.id);
      elements.activeReference.append(option);
    }
    elements.activeReference.value = state.activeSession?.active_reference_image_id
      ? String(state.activeSession.active_reference_image_id)
      : "";
    elements.activeReference.disabled = !state.activeSession || references.length === 0;
  }

  function renderCharacterImages() {
    elements.characterImageGrid.replaceChildren();
    const editingCharacterId = elements.characterId.value;
    const references = editingCharacterId
      ? state.characterImages.filter(
        (item) => item.image_type === "reference" && item.character_id === editingCharacterId,
      )
      : [];
    if (!references.length) {
      elements.characterImageGrid.append(create("p", "status-text", "Todavía no hay referencias."));
      return;
    }
    for (const image of references) {
      const card = create("article", `reference-card${image.is_primary ? " primary" : ""}`);
      const preview = create("img");
      preview.src = apiClient.buildUrl(image.url);
      preview.alt = image.filename;
      preview.loading = "lazy";
      const name = create("small", "", image.filename);
      const actions = create("div", "reference-actions");
      const primary = create("button", "", image.is_primary ? "★ Primary" : "☆ Primary");
      primary.type = "button";
      primary.disabled = image.is_primary;
      primary.addEventListener("click", () => setPrimaryImage(image.id));
      const remove = create("button", "danger", "Eliminar");
      remove.type = "button";
      remove.addEventListener("click", () => removeCharacterImage(image.id));
      actions.append(primary, remove);
      card.append(preview, name, actions);
      elements.characterImageGrid.append(card);
    }
  }

  function renderMessages() {
    elements.messageList.replaceChildren();
    for (const message of state.messages) {
      const row = create("article", `message ${message.role} ${message.status || "completed"}`);
      row.dataset.messageId = message.id;
      const bubble = create("div", "bubble", message.content || (message.status === "generating" ? "" : "(sin contenido)"));
      row.append(bubble);
      if (message.status === "completed") {
        const tools = create("div", "message-tools");
        if (message.role === "assistant") {
          const regenerate = create("button", "", "Regenerar");
          regenerate.type = "button";
          regenerate.addEventListener("click", () => regenerateMessage(message.id));
          tools.append(regenerate);
        }
        const image = create("button", "", "Generar imagen de este texto");
        image.type = "button";
        image.addEventListener("click", () => generateMessageImage(message.id));
        tools.append(image);
        row.append(tools);
      }
      for (const image of state.images.filter((item) => item.source_message_id === message.id)) {
        row.append(renderImageCard(image));
      }
      elements.messageList.append(row);
    }
    elements.messageList.scrollTop = elements.messageList.scrollHeight;
  }

  function renderImageCard(image) {
    const card = create("section", "image-card");
    card.dataset.imageId = image.id;
    const header = create("div", "image-state");
    const configuredModel = state.imageModels.find((item) => item.model === image.model);
    const modelLabel = configuredModel?.checkpoint || image.model;
    header.append(create("strong", "", `Imagen · ${image.status}`), create("span", "", `${modelLabel} · seed ${image.seed}`));
    card.append(header);
    if (image.prompt) {
      card.append(create("p", "image-prompt", `Prompt enviado a ComfyUI: ${image.prompt}`));
    }
    if (image.status === "completed" && image.output_filename) {
      const path = image.character_image_id && state.activeSession?.character_id
        ? `/api/roleplay/images/${encodeURIComponent(state.activeSession.character_id)}/${image.character_image_id}`
        : `/api/images/output/${encodeURIComponent(image.output_filename)}`;
      const imageNode = create("img");
      imageNode.src = apiClient.buildUrl(path);
      imageNode.alt = `Escena generada para el mensaje ${image.source_message_id}`;
      imageNode.loading = "lazy";
      const actions = create("div", "image-actions");
      const open = create("a", "quiet-link", "Abrir / guardar");
      open.href = imageNode.src;
      open.target = "_blank";
      open.rel = "noreferrer";
      actions.append(open);
      if (image.character_image_id) {
        const useAsReference = create("button", "", "Usar como referencia");
        useAsReference.type = "button";
        useAsReference.addEventListener("click", () => promoteGeneratedImage(image.character_image_id));
        actions.append(useAsReference);
      }
      card.append(imageNode, actions);
    } else if (image.status === "failed") {
      card.append(create("p", "status-text", image.error_message || image.error_code || "La imagen ha fallado"));
      const retry = create("button", "", "Reintentar");
      retry.type = "button";
      retry.addEventListener("click", () => retryImage(image.id));
      card.append(retry);
    } else if (image.status === "cancelled") {
      card.append(create("p", "status-text", "Esta imagen pertenece a una respuesta regenerada."));
    } else {
      card.append(create("p", "status-text", image.status === "queued" ? "En cola…" : "ComfyUI está generando…"));
    }
    return card;
  }

  function renderMemories() {
    elements.memoryList.replaceChildren();
    for (const memory of state.memories.filter((item) => item.active)) {
      const card = create("article", "memory-item");
      const meta = create("div", "memory-meta");
      meta.append(create("span", "", memory.type), create("span", "", `imp. ${memory.importance.toFixed(2)} · conf. ${memory.confidence.toFixed(2)}`));
      const text = create("p", "", memory.content);
      const actions = create("div", "memory-actions");
      const pin = create("button", "", memory.pinned ? "Desfijar" : "Fijar");
      pin.type = "button";
      pin.addEventListener("click", () => patchMemory(memory.id, { pinned: !memory.pinned }));
      const edit = create("button", "", "Editar");
      edit.type = "button";
      edit.addEventListener("click", async () => {
        const content = window.prompt("Contenido de la memoria", memory.content);
        if (content?.trim()) await patchMemory(memory.id, { content: content.trim() });
      });
      const remove = create("button", "danger", "Eliminar");
      remove.type = "button";
      remove.addEventListener("click", () => deleteMemory(memory.id));
      actions.append(pin, edit, remove);
      card.append(meta, text, actions);
      elements.memoryList.append(card);
    }
  }

  function setStreaming(active, message = "") {
    elements.sendChat.disabled = active || !state.activeSessionId;
    elements.messageInput.disabled = active || !state.activeSessionId;
    elements.stopChat.hidden = !active;
    elements.chatStatus.textContent = message || (active ? "Generando…" : "Listo");
  }

  function abortCurrentStream() {
    if (state.stream?.controller) state.stream.controller.abort();
    state.stream = null;
    setStreaming(false);
  }

  async function startStream(path, body, { localUserText = null } = {}) {
    if (!state.activeSessionId) return;
    abortCurrentStream();
    const sessionId = state.activeSessionId;
    const controller = new AbortController();
    state.stream = { controller, sessionId };
    if (localUserText) {
      state.pendingUserId = `pending-${Date.now()}`;
      state.messages.push({ id: state.pendingUserId, role: "user", content: localUserText, status: "completed" });
      renderMessages();
    }
    setStreaming(true, "Ollama está respondiendo…");
    try {
      const headers = new Headers({ "Content-Type": "application/json", Accept: "text/event-stream" });
      const token = apiClient.resolveAuthToken();
      if (token) headers.set("Authorization", `Bearer ${token}`);
      const response = await fetch(apiClient.buildUrl(path), {
        method: "POST",
        headers,
        body: JSON.stringify(body),
        signal: controller.signal,
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw Object.assign(new Error(`HTTP ${response.status}`), { data });
      }
      if (!response.body) throw new Error("El navegador no expone el stream de respuesta");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        buffer += decoder.decode(value || new Uint8Array(), { stream: !done }).replace(/\r\n/g, "\n");
        let boundary;
        while ((boundary = buffer.indexOf("\n\n")) >= 0) {
          const block = buffer.slice(0, boundary);
          buffer = buffer.slice(boundary + 2);
          consumeSseBlock(block, sessionId);
        }
        if (done) break;
      }
    } catch (error) {
      if (error.name !== "AbortError") toast(errorText(error), "error");
    } finally {
      if (state.stream?.controller === controller) {
        state.stream = null;
        setStreaming(false);
        await refreshActiveSession();
      }
    }
  }

  function consumeSseBlock(block, sessionId) {
    if (state.activeSessionId !== sessionId) return;
    let eventName = "message";
    const dataLines = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event: ")) eventName = line.slice(7);
      if (line.startsWith("data: ")) dataLines.push(line.slice(6));
    }
    if (!dataLines.length) return;
    const data = JSON.parse(dataLines.join("\n"));
    reconcileEvent(eventName, data);
  }

  function reconcileEvent(eventName, data) {
    if (eventName === "message.started") {
      if (state.pendingUserId && data.user_message_id) {
        const pending = state.messages.find((item) => item.id === state.pendingUserId);
        if (pending) pending.id = data.user_message_id;
        state.pendingUserId = null;
      }
      const existing = state.messages.find((item) => item.id === data.message_id);
      if (existing) {
        existing.content = "";
        existing.status = "generating";
      } else {
        state.messages.push({ id: data.message_id, role: "assistant", content: "", status: "generating" });
      }
      renderMessages();
    } else if (eventName === "message.delta") {
      const message = state.messages.find((item) => item.id === data.message_id);
      if (message) message.content += data.delta || "";
      renderMessages();
    } else if (eventName === "message.completed") {
      const message = data.message;
      const index = state.messages.findIndex((item) => item.id === message.id);
      if (index >= 0) state.messages[index] = message;
      else state.messages.push(message);
      elements.chatStatus.textContent = "Analizando continuidad…";
      renderMessages();
    } else if (eventName === "analysis.completed") {
      if (data.scene_state) {
        state.activeSession.scene_state = data.scene_state;
        elements.sceneEditor.value = JSON.stringify(data.scene_state, null, 2);
      }
      if (data.context) {
        elements.debugPanel.hidden = false;
        elements.debugOutput.textContent = JSON.stringify(data, null, 2);
      }
      loadMemories();
    } else if (eventName.startsWith("image.")) {
      if (data.image) upsertImage(data.image);
      if (eventName === "image.failed" && !data.image) toast(data.code || "No se pudo generar la imagen", "error");
    } else if (eventName === "message.failed") {
      const message = state.messages.find((item) => item.id === data.message_id);
      if (message) message.status = "failed";
      elements.chatStatus.textContent = `Error: ${data.code || "generation_failed"}`;
      renderMessages();
    }
  }

  function upsertImage(image) {
    const index = state.images.findIndex((item) => item.id === image.id);
    if (index >= 0) state.images[index] = image;
    else state.images.push(image);
    renderMessages();
  }

  async function refreshActiveSession() {
    if (!state.activeSessionId) return;
    try {
      await loadSessions(state.activeSessionId);
    } catch (error) {
      toast(errorText(error), "error");
    }
  }

  async function loadMemories() {
    if (!state.activeSessionId) return;
    try {
      state.memories = await request(`/api/roleplay/sessions/${state.activeSessionId}/memories`);
      renderMemories();
    } catch (error) {
      toast(errorText(error), "error");
    }
  }

  async function regenerateMessage(messageId) {
    await startStream(`/api/roleplay/messages/${messageId}/regenerate`, { debug: elements.debugMode.checked });
  }

  async function generateMessageImage(messageId) {
    try {
      const selectedReference = elements.activeReference.value;
      const image = await request(`/api/roleplay/messages/${messageId}/image`, {
        method: "POST",
        body: JSON.stringify({
          reference_image_id: selectedReference ? Number(selectedReference) : null,
        }),
        timeoutMs: 60000,
      });
      upsertImage(image);
      pollImage(image.id);
    } catch (error) {
      toast(errorText(error), "error");
    }
  }

  async function setPrimaryImage(imageId) {
    const characterId = elements.characterId.value || state.activeCharacterId;
    if (!characterId) return;
    try {
      await request(`/api/roleplay/characters/${characterId}/images/${imageId}`, {
        method: "PATCH",
        body: JSON.stringify({ is_primary: true }),
      });
      await loadCharacters(characterId);
      await loadCharacterImages(characterId);
      toast("Referencia principal actualizada");
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function removeCharacterImage(imageId) {
    const characterId = elements.characterId.value || state.activeCharacterId;
    if (!characterId || !window.confirm("¿Eliminar esta imagen de referencia?")) return;
    try {
      await request(`/api/roleplay/characters/${characterId}/images/${imageId}`, {
        method: "DELETE",
      });
      await loadCharacters(characterId);
      await loadCharacterImages(characterId);
      toast("Imagen eliminada");
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function promoteGeneratedImage(imageId) {
    if (!state.activeCharacterId) return;
    try {
      await request(`/api/roleplay/characters/${state.activeCharacterId}/images/${imageId}`, {
        method: "PATCH",
        body: JSON.stringify({ image_type: "reference" }),
      });
      await loadCharacters(state.activeCharacterId);
      toast("La imagen ya puede usarse como referencia");
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function retryImage(imageId) {
    try {
      const image = await request(`/api/roleplay/images/${imageId}/retry`, { method: "POST", body: "{}" });
      upsertImage(image);
      pollImage(image.id);
    } catch (error) {
      toast(errorText(error), "error");
    }
  }

  async function pollImage(imageId, attempts = 90) {
    for (let attempt = 0; attempt < attempts; attempt += 1) {
      await new Promise((resolve) => window.setTimeout(resolve, 2000));
      try {
        const image = await request(`/api/roleplay/images/${imageId}`);
        upsertImage(image);
        if (["completed", "failed", "cancelled"].includes(image.status)) return;
      } catch (error) {
        toast(errorText(error), "error");
        return;
      }
    }
  }

  async function openCharacterDialog(character = null) {
    const value = character || {};
    elements.characterDialogTitle.textContent = character ? "Editar personaje" : "Nuevo personaje";
    elements.characterId.value = value.id || "";
    elements.characterName.value = value.name || "";
    elements.characterTagline.value = value.tagline || "";
    elements.characterPersonality.value = value.personality || "";
    elements.characterSpeech.value = value.speech_style || "";
    elements.characterRules.value = (value.behavior_rules || []).join("\n");
    elements.characterScenario.value = value.scenario || "";
    elements.characterGreeting.value = value.greeting || "";
    elements.characterVisual.value = value.visual_identity || "";
    elements.characterClothing.value = value.default_clothing || "";
    elements.characterImageStyle.value = value.image_style || "";
    elements.characterNegative.value = value.negative_prompt || "";
    elements.characterSeed.value = value.default_seed ?? "";
    elements.characterImageFile.value = "";
    elements.deleteCharacter.hidden = !character;
    elements.syncCharacterImages.hidden = !character;
    if (character) {
      try {
        await loadCharacterImages(character.id, { sync: true });
      } catch (error) {
        toast(errorText(error), "error");
      }
    } else {
      renderCharacterImages();
    }
    elements.characterDialog.showModal();
  }

  function characterPayload() {
    return {
      name: elements.characterName.value,
      tagline: elements.characterTagline.value,
      personality: elements.characterPersonality.value,
      speech_style: elements.characterSpeech.value,
      behavior_rules: elements.characterRules.value.split("\n").map((item) => item.trim()).filter(Boolean),
      scenario: elements.characterScenario.value,
      greeting: elements.characterGreeting.value,
      visual_identity: elements.characterVisual.value,
      default_clothing: elements.characterClothing.value,
      image_style: elements.characterImageStyle.value,
      negative_prompt: elements.characterNegative.value,
      avatar_path: null,
      default_seed: elements.characterSeed.value === "" ? null : Number(elements.characterSeed.value),
    };
  }

  async function saveCharacter(event) {
    event.preventDefault();
    const id = elements.characterId.value;
    try {
      const character = await request(id ? `/api/roleplay/characters/${id}` : "/api/roleplay/characters", {
        method: id ? "PATCH" : "POST",
        body: JSON.stringify(characterPayload()),
      });
      const selectedImage = elements.characterImageFile.files[0];
      if (selectedImage) {
        const form = new FormData();
        form.append("file", selectedImage);
        form.append("image_type", "reference");
        form.append("is_primary", String(!id || state.characterImages.length === 0));
        try {
          await request(`/api/roleplay/characters/${character.id}/images`, {
            method: "POST",
            body: form,
            timeoutMs: 60000,
          });
        } catch (imageError) {
          elements.characterDialog.close();
          await loadCharacters(character.id);
          toast(`Personaje guardado, pero la imagen falló: ${errorText(imageError)}`, "error");
          return;
        }
      }
      elements.characterDialog.close();
      await loadCharacters(character.id);
      toast("Personaje guardado");
    } catch (error) {
      toast(errorText(error), "error");
    }
  }

  async function removeCharacter() {
    const id = elements.characterId.value;
    if (!id || !window.confirm("Se eliminarán también sus sesiones, mensajes, memorias e imágenes. ¿Continuar?")) return;
    try {
      await request(`/api/roleplay/characters/${id}`, { method: "DELETE" });
      elements.characterDialog.close();
      state.activeCharacterId = null;
      state.activeSessionId = null;
      await loadCharacters();
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function createSession() {
    if (!state.activeCharacterId) return;
    const title = window.prompt("Título de la sesión", "Nueva escena");
    if (!title?.trim()) return;
    try {
      const session = await request("/api/roleplay/sessions", {
        method: "POST",
        body: JSON.stringify({ character_id: state.activeCharacterId, title: title.trim() }),
      });
      await loadSessions(session.id);
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function renameSession() {
    const session = activeSessionSummary();
    if (!session) return;
    const title = window.prompt("Nuevo título", session.title);
    if (!title?.trim()) return;
    try {
      await request(`/api/roleplay/sessions/${session.id}`, { method: "PATCH", body: JSON.stringify({ title: title.trim() }) });
      await loadSessions(session.id);
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function removeSession() {
    if (!state.activeSessionId || !window.confirm("¿Eliminar esta sesión y todo su historial?")) return;
    try {
      await request(`/api/roleplay/sessions/${state.activeSessionId}`, { method: "DELETE" });
      state.activeSessionId = null;
      await loadSessions();
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function patchSession(changes) {
    if (!state.activeSessionId) return;
    try {
      const updated = await request(`/api/roleplay/sessions/${state.activeSessionId}`, {
        method: "PATCH",
        body: JSON.stringify(changes),
      });
      Object.assign(state.activeSession, updated);
      const index = state.sessions.findIndex((item) => item.id === updated.id);
      if (index >= 0) state.sessions[index] = updated;
      renderSessions();
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function saveScene() {
    try {
      await patchSession({ scene_state: JSON.parse(elements.sceneEditor.value) });
      toast("Escena guardada");
    } catch (error) { toast("El estado de escena no es JSON válido", "error"); }
  }

  async function addMemory(event) {
    event.preventDefault();
    const content = elements.memoryContent.value.trim();
    if (!content || !state.activeSessionId) return;
    try {
      const memory = await request(`/api/roleplay/sessions/${state.activeSessionId}/memories`, {
        method: "POST",
        body: JSON.stringify({ type: elements.memoryType.value, content, pinned: elements.memoryPinned.checked }),
      });
      state.memories.push(memory);
      elements.memoryContent.value = "";
      elements.memoryPinned.checked = false;
      renderMemories();
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function patchMemory(memoryId, changes) {
    try {
      const updated = await request(`/api/roleplay/memories/${memoryId}`, { method: "PATCH", body: JSON.stringify(changes) });
      const index = state.memories.findIndex((item) => item.id === memoryId);
      if (index >= 0) state.memories[index] = updated;
      renderMemories();
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function deleteMemory(memoryId) {
    if (!window.confirm("¿Eliminar esta memoria?")) return;
    try {
      await request(`/api/roleplay/memories/${memoryId}`, { method: "DELETE" });
      state.memories = state.memories.filter((item) => item.id !== memoryId);
      renderMemories();
    } catch (error) { toast(errorText(error), "error"); }
  }

  async function checkHealth() {
    try {
      const models = await request("/api/models/chat", { timeoutMs: 5000 });
      const ollama = models.items?.filter((item) => item.provider === "ollama") || [];
      const selected = ollama.find((item) => item.is_default) || ollama[0];
      elements.ollamaHealth.textContent = selected ? `Ollama · ${selected.model}` : "Ollama · sin modelos";
      elements.ollamaHealth.className = `health-pill ${selected ? "ok" : "error"}`;
    } catch {
      elements.ollamaHealth.textContent = "Ollama · no disponible";
      elements.ollamaHealth.className = "health-pill error";
    }
    try {
      const models = await request("/api/models/image", { timeoutMs: 5000 });
      if (models.status !== "ok") {
        throw new Error(models.error_message || "ComfyUI no disponible");
      }
      state.imageModels = models.items || [];
      const selected = state.imageModels.find((item) => item.is_default) || state.imageModels[0];
      elements.comfyHealth.textContent = "ComfyUI · conectado";
      elements.comfyHealth.className = "health-pill ok";
      elements.imageModel.textContent = selected?.checkpoint
        ? `Modelo visual: ${selected.checkpoint}`
        : "Modelo visual: sin checkpoint configurado";
    } catch {
      elements.comfyHealth.textContent = "ComfyUI · no disponible";
      elements.comfyHealth.className = "health-pill error";
      elements.imageModel.textContent = "Modelo visual: no disponible";
    }
  }

  elements.chatForm.addEventListener("submit", (event) => {
    event.preventDefault();
    const message = elements.messageInput.value.trim();
    if (!message || !state.activeSessionId) return;
    elements.messageInput.value = "";
    startStream(
      `/api/roleplay/sessions/${state.activeSessionId}/chat/stream`,
      { message, explicit_image: elements.explicitImage.checked, debug: elements.debugMode.checked },
      { localUserText: message },
    );
    elements.explicitImage.checked = false;
  });
  elements.messageInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      elements.chatForm.requestSubmit();
    }
  });
  elements.stopChat.addEventListener("click", abortCurrentStream);
  elements.newCharacter.addEventListener("click", () => openCharacterDialog());
  elements.editCharacter.addEventListener("click", () => openCharacterDialog(activeCharacter()));
  elements.characterForm.addEventListener("submit", saveCharacter);
  elements.deleteCharacter.addEventListener("click", removeCharacter);
  elements.newSession.addEventListener("click", createSession);
  elements.renameSession.addEventListener("click", renameSession);
  elements.deleteSession.addEventListener("click", removeSession);
  elements.saveScene.addEventListener("click", saveScene);
  elements.memoryForm.addEventListener("submit", addMemory);
  elements.autoImage.addEventListener("change", () => patchSession({ auto_image_enabled: elements.autoImage.checked }));
  elements.imageFrequency.addEventListener("change", () => patchSession({ image_frequency: elements.imageFrequency.value }));
  elements.activeReference.addEventListener("change", () => patchSession({
    active_reference_image_id: elements.activeReference.value
      ? Number(elements.activeReference.value)
      : null,
  }));
  elements.syncCharacterImages.addEventListener("click", async () => {
    const characterId = elements.characterId.value;
    if (!characterId) return;
    try {
      await loadCharacterImages(characterId, { sync: true });
      await loadCharacters(characterId);
      toast("Carpeta sincronizada");
    } catch (error) { toast(errorText(error), "error"); }
  });
  elements.debugMode.addEventListener("change", () => {
    if (!elements.debugMode.checked) elements.debugPanel.hidden = true;
  });
  elements.openLibrary.addEventListener("click", () => elements.libraryPanel.classList.toggle("open"));
  elements.openInspector.addEventListener("click", () => elements.inspectorPanel.classList.toggle("open"));

  Promise.all([loadCharacters(), checkHealth()]).catch((error) => toast(errorText(error), "error"));
})();
