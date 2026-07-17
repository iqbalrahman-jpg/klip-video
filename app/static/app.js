const $ = (selector, parent = document) => parent.querySelector(selector);
const $$ = (selector, parent = document) => [...parent.querySelectorAll(selector)];

const state = {
  projectId: null, project: null, poller: null, health: null,
  previewEnd: null, previewClipId: null,
};

const SUBTITLE_PRESETS = {
  clean: {
    captionFont: "Arial", captionSize: 64, captionColor: "#FFFFFF", captionBold: true,
    captionOutlineColor: "#101010", captionOutlineWidth: 5,
    captionBackground: "shadow", captionBackgroundColor: "#000000", captionBackgroundOpacity: 50,
  },
  bold_social: {
    captionFont: "Impact", captionSize: 78, captionColor: "#FFD700", captionBold: true,
    captionOutlineColor: "#050505", captionOutlineWidth: 7,
    captionBackground: "none", captionBackgroundColor: "#000000", captionBackgroundOpacity: 0,
  },
  boxed: {
    captionFont: "Helvetica", captionSize: 58, captionColor: "#FFFFFF", captionBold: true,
    captionOutlineColor: "#000000", captionOutlineWidth: 0,
    captionBackground: "box", captionBackgroundColor: "#000000", captionBackgroundOpacity: 62,
  },
};

function beginProjectPolling() {
  clearInterval(state.poller);
  state.poller = setInterval(refreshProject, 2200);
}

function escapeHtml(value = "") {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
  })[character]);
}

async function api(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let message = `${response.status} ${response.statusText}`;
    try { message = (await response.json()).detail || message; } catch (_) {}
    throw new Error(message);
  }
  return response.status === 204 ? null : response.json();
}

function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.add("show");
  clearTimeout(element.timer);
  element.timer = setTimeout(() => element.classList.remove("show"), 2600);
}

function formatDuration(seconds) {
  if (!Number.isFinite(Number(seconds))) return "—";
  const total = Math.round(Number(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  return hours ? `${hours}h ${minutes}m` : `${minutes}:${String(secs).padStart(2, "0")}`;
}

function formatBytes(bytes) {
  if (!bytes) return "0 MB";
  const units = ["B", "KB", "MB", "GB", "TB"];
  const index = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  return `${(bytes / 1024 ** index).toFixed(index > 2 ? 1 : 0)} ${units[index]}`;
}

function statusLabel(status) {
  return ({
    uploading: "Uploading", uploaded: "Queued", downloading: "Downloading",
    extracting: "Extracting audio", transcribing: "Transcribing",
    ranking: "Finding highlights", candidates_ready: "Ready to review",
    completed: "Completed", failed: "Failed", budget_blocked: "Budget blocked",
  })[status] || status.replaceAll("_", " ");
}

function showHome() {
  state.projectId = null;
  clearInterval(state.poller);
  $("#homeView").classList.remove("hidden");
  $("#projectView").classList.add("hidden");
  history.replaceState({}, "", "/");
  refreshHome();
}

async function openProject(projectId) {
  state.projectId = projectId;
  $("#homeView").classList.add("hidden");
  $("#projectView").classList.remove("hidden");
  history.replaceState({}, "", `/#${projectId}`);
  await refreshProject();
  if (state.project && !["candidates_ready", "completed"].includes(state.project.status)) beginProjectPolling();
}

async function refreshGlobal() {
  try {
    const [health, budget, storage] = await Promise.all([
      api("/api/health"), api("/api/budget"), api("/api/storage").catch(() => null),
    ]);
    state.health = health;
    $("#budgetText").textContent = `$${budget.spent.toFixed(2)} of $${budget.cap.toFixed(0)} AI budget`;
    $("#budgetDot").classList.toggle("warn", budget.remaining < budget.cap * 0.2);
    if (storage) $("#storageText").textContent = `${formatBytes(storage.bytes)} in ${storage.backend.toUpperCase()}`;
    const issues = [];
    if (!health.ffmpeg) issues.push("FFmpeg Full is missing — install it with brew install ffmpeg-full.");
    if (!health.openai) issues.push("OPENAI_API_KEY is missing from .env.");
    if (!health.storage) issues.push(health.storage_error || "Storage is not configured.");
    if (health.disk_free_bytes < 10 * 1024 ** 3) issues.push(`Only ${formatBytes(health.disk_free_bytes)} of local disk is free; 10 GB is recommended for safe rendering.`);
    const warning = $("#setupWarning");
    warning.textContent = issues.join(" ");
    warning.classList.toggle("hidden", !issues.length);
  } catch (error) {
    console.error(error);
  }
}

async function refreshHome() {
  await refreshGlobal();
  try {
    const { projects } = await api("/api/projects");
    const list = $("#projectList");
    list.innerHTML = projects.map((project) => `
      <article class="project-row" data-project="${project.id}">
        <div>
          <div class="project-title">${escapeHtml(project.title)}</div>
          <div class="project-subtitle">${formatDuration(project.duration)} · ${new Date(project.created_at).toLocaleDateString()}</div>
        </div>
        <span class="status-badge ${project.status}">${escapeHtml(statusLabel(project.status))}</span>
        <span class="row-arrow">→</span>
      </article>`).join("");
    $("#emptyProjects").classList.toggle("hidden", projects.length > 0);
    $$("[data-project]", list).forEach((row) => row.addEventListener("click", () => openProject(row.dataset.project)));
  } catch (error) { toast(error.message); }
}

function processingCopy(status) {
  const copy = {
    uploading: ["Waiting for upload", "Your browser sends the video directly to private storage."],
    uploaded: ["Queued for analysis", "The local worker will start as soon as it is free."],
    downloading: ["Fetching your video", "The source is being copied into private object storage."],
    extracting: ["Listening for structure", "FFmpeg is extracting audio and detecting natural pauses."],
    transcribing: ["Building the transcript", "OpenAI is transcribing timestamped audio sections."],
    ranking: ["Finding the strongest moments", "AI is judging hooks, clarity, emotion, and payoff."],
    failed: ["Analysis stopped", "Review the error below and retry when the issue is fixed."],
    budget_blocked: ["Monthly budget protected", "This job was stopped before it could exceed your cap."],
  };
  return copy[status] || ["Preparing your video", "One job runs at a time to keep your Mac responsive."];
}

function clipRenderSettings(clip) {
  const settings = clip.render_settings || {};
  return {
    format: settings.format || "vertical_9_16",
    layout: settings.layout || "blur",
    cropFocus: settings.crop_focus || "center",
    captionPosition: settings.caption_position || "bottom",
    captionPreset: settings.caption_preset || "clean",
    captionFont: settings.caption_font || "Arial",
    captionSize: Number(settings.caption_size || 64),
    captionColor: settings.caption_color || "#FFFFFF",
    captionBold: settings.caption_bold ?? true,
    captionOutlineColor: settings.caption_outline_color || "#101010",
    captionOutlineWidth: Number(settings.caption_outline_width ?? 5),
    captionBackground: settings.caption_background || "shadow",
    captionBackgroundColor: settings.caption_background_color || "#000000",
    captionBackgroundOpacity: Number(settings.caption_background_opacity ?? 50),
  };
}

function subtitleStyleFromCard(card) {
  return {
    captionPreset: $(".clip-caption-preset", card).value,
    captionFont: $(".clip-caption-font", card).value,
    captionSize: Number($(".clip-caption-size", card).value),
    captionColor: $(".clip-caption-color", card).value,
    captionBold: $(".clip-caption-bold", card).checked,
    captionOutlineColor: $(".clip-outline-color", card).value,
    captionOutlineWidth: Number($(".clip-outline-width", card).value),
    captionBackground: $(".clip-caption-background", card).value,
    captionBackgroundColor: $(".clip-background-color", card).value,
    captionBackgroundOpacity: Number($(".clip-background-opacity", card).value),
    captionPosition: $(".clip-caption-position", card).value,
  };
}

function subtitleStylePayload(card) {
  const style = subtitleStyleFromCard(card);
  return {
    caption_preset: style.captionPreset,
    caption_font: style.captionFont,
    caption_size: style.captionSize,
    caption_color: style.captionColor,
    caption_bold: style.captionBold,
    caption_outline_color: style.captionOutlineColor,
    caption_outline_width: style.captionOutlineWidth,
    caption_background: style.captionBackground,
    caption_background_color: style.captionBackgroundColor,
    caption_background_opacity: style.captionBackgroundOpacity,
    caption_position: style.captionPosition,
  };
}

function setSubtitleStyleControls(card, style) {
  if (style.captionFont) $(".clip-caption-font", card).value = style.captionFont;
  if (style.captionSize !== undefined) $(".clip-caption-size", card).value = style.captionSize;
  if (style.captionColor) $(".clip-caption-color", card).value = style.captionColor;
  if (style.captionBold !== undefined) $(".clip-caption-bold", card).checked = style.captionBold;
  if (style.captionOutlineColor) $(".clip-outline-color", card).value = style.captionOutlineColor;
  if (style.captionOutlineWidth !== undefined) $(".clip-outline-width", card).value = style.captionOutlineWidth;
  if (style.captionBackground) $(".clip-caption-background", card).value = style.captionBackground;
  if (style.captionBackgroundColor) $(".clip-background-color", card).value = style.captionBackgroundColor;
  if (style.captionBackgroundOpacity !== undefined) $(".clip-background-opacity", card).value = style.captionBackgroundOpacity;
}

function hexToRgba(hex, opacity) {
  const value = hex.replace("#", "");
  const red = parseInt(value.slice(0, 2), 16);
  const green = parseInt(value.slice(2, 4), 16);
  const blue = parseInt(value.slice(4, 6), 16);
  return `rgba(${red},${green},${blue},${opacity / 100})`;
}

function updateSubtitleEditorState(card) {
  const style = subtitleStyleFromCard(card);
  $(".caption-size-value", card).textContent = style.captionSize;
  $(".outline-width-value", card).textContent = style.captionOutlineWidth;
  $(".background-opacity-value", card).textContent = `${style.captionBackgroundOpacity}%`;
  const boxMode = style.captionBackground === "box";
  const noBackground = style.captionBackground === "none";
  $(".clip-outline-color", card).disabled = boxMode;
  $(".clip-outline-width", card).disabled = boxMode;
  $(".clip-background-color", card).disabled = noBackground;
  $(".clip-background-opacity", card).disabled = noBackground;
}

function cardRenderSettings(card) {
  return {
    format: $(".clip-format", card).value,
    layout: $(".clip-layout", card).value,
    cropFocus: $(".clip-focus", card).value,
    ...subtitleStyleFromCard(card),
  };
}

function applyPreviewSettings(card) {
  const shell = $("#videoShell");
  const video = $("#sourceVideo");
  const background = $("#previewBackground");
  const captionGuide = $("#captionPlacementGuide");
  const settings = cardRenderSettings(card);
  const focus = { left: "left center", center: "center center", right: "right center" }[settings.cropFocus];
  state.previewClipId = Number(card.dataset.clip);
  $$(".clip-card").forEach((item) => item.classList.toggle("previewing", item === card));
  shell.classList.toggle("landscape", settings.format === "landscape_16_9");
  shell.classList.toggle("crop-layout", settings.layout === "crop");
  shell.classList.toggle("blur-layout", settings.layout === "blur");
  video.style.objectFit = settings.layout === "crop" ? "cover" : "contain";
  video.style.objectPosition = settings.layout === "crop" ? focus : "center center";
  background.classList.toggle("hidden", settings.layout !== "blur" || !state.project?.has_source);
  ["caption-top", "caption-middle", "caption-bottom"].forEach((name) => captionGuide.classList.remove(name));
  captionGuide.classList.add(`caption-${settings.captionPosition}`);
  captionGuide.classList.toggle("hidden", !state.project?.has_source);
  const landscape = settings.format === "landscape_16_9";
  const baseSize = landscape ? 1.9 : 5.9;
  captionGuide.style.fontFamily = `"${settings.captionFont}", sans-serif`;
  captionGuide.style.fontSize = `clamp(10px, ${baseSize * settings.captionSize / 64}cqw, 34px)`;
  captionGuide.style.color = settings.captionColor;
  captionGuide.style.fontWeight = settings.captionBold ? "800" : "400";
  const previewOutline = settings.captionBackground === "box" ? 0 : settings.captionOutlineWidth * 0.45;
  captionGuide.style.webkitTextStroke = `${previewOutline}px ${settings.captionOutlineColor}`;
  captionGuide.style.paintOrder = "stroke fill";
  captionGuide.style.background = settings.captionBackground === "box"
    ? hexToRgba(settings.captionBackgroundColor, settings.captionBackgroundOpacity) : "transparent";
  captionGuide.style.padding = settings.captionBackground === "box" ? ".3em .5em" : "0";
  captionGuide.style.borderRadius = settings.captionBackground === "box" ? ".22em" : "0";
  captionGuide.style.textShadow = settings.captionBackground === "shadow"
    ? `0 .16em .2em ${hexToRgba(settings.captionBackgroundColor, settings.captionBackgroundOpacity)}` : "none";
  const focusSelect = $(".clip-focus", card);
  focusSelect.disabled = settings.layout !== "crop";
  if (settings.layout !== "blur") background.pause();
  else if (!video.paused) {
    syncPreviewBackground();
    background.play().catch(() => {});
  }
}

function syncPreviewBackground() {
  const video = $("#sourceVideo");
  const background = $("#previewBackground");
  if (background.classList.contains("hidden") || !background.src) return;
  if (background.readyState > 0 && Number.isFinite(video.currentTime) && Math.abs(background.currentTime - video.currentTime) > 0.12) {
    try { background.currentTime = video.currentTime; } catch (_) {}
  }
}

async function refreshProject() {
  if (!state.projectId) return;
  try {
    const project = await api(`/api/projects/${state.projectId}`);
    state.project = project;
    $("#projectTitle").textContent = project.title;
    $("#projectEyebrow").textContent = `PROJECT · ${statusLabel(project.status).toUpperCase()}`;
    const ready = ["candidates_ready", "completed"].includes(project.status);
    $("#processingPanel").classList.toggle("hidden", ready);
    $("#reviewPanel").classList.toggle("hidden", !ready);
    const [title, description] = processingCopy(project.status);
    $("#processingTitle").textContent = title;
    $("#processingDescription").textContent = description;
    $("#projectProgress").style.width = `${project.progress || 0}%`;
    $("#projectStatus").textContent = statusLabel(project.status);
    $("#projectPercent").textContent = `${project.progress || 0}%`;
    const error = $("#projectError");
    error.textContent = project.error || "";
    error.classList.toggle("hidden", !project.error);
    $("#retryButton").classList.toggle("hidden", !["failed", "budget_blocked"].includes(project.status));
    const hasOutputs = project.clips.some(c => c.output_key);
    $("#qualityButton").classList.toggle("hidden", !(project.status === "candidates_ready" && project.has_source && !hasOutputs));
    $("#finalizeButton").classList.toggle("hidden", !(project.status === "candidates_ready" && hasOutputs));
    if (ready) renderReview(project);
    const hasActiveRender = project.clips.some((clip) => ["queued", "rendering"].includes(clip.status));
    if (project.status === "completed" || (project.status === "candidates_ready" && !hasActiveRender)) clearInterval(state.poller);
  } catch (error) { toast(error.message); }
}

function renderReview(project) {
  const video = $("#sourceVideo");
  const background = $("#previewBackground");
  const placeholder = $("#videoPlaceholder");
  if (project.preview_url && video.dataset.src !== project.preview_url) {
    const sourceUrl = `${project.preview_url}?v=${Date.now()}`;
    video.src = sourceUrl;
    background.src = sourceUrl;
    video.dataset.src = project.preview_url;
    background.dataset.src = project.preview_url;
  }
  if (!project.preview_url && video.dataset.src) {
    [video, background].forEach((item) => {
      item.removeAttribute("src");
      item.removeAttribute("data-src");
      item.load();
    });
    state.previewEnd = null;
  }
  video.classList.toggle("hidden", !project.preview_url);
  $("#captionPlacementGuide").classList.toggle("hidden", !project.preview_url);
  placeholder.classList.toggle("hidden", Boolean(project.preview_url));
  $("#sourceDuration").textContent = formatDuration(project.duration);
  $("#projectCost").textContent = `Estimated AI $${Number(project.estimated_cost || 0).toFixed(2)}`;
  $("#candidateCount").textContent = `${project.clips.length} clips`;
  const list = $("#clipList");
  list.innerHTML = project.clips.map((clip) => {
    const settings = clipRenderSettings(clip);
    const activeRender = ["queued", "rendering"].includes(clip.status);
    const renderLabel = activeRender ? "Rendering…" : (clip.output_key ? "Render again" : "Render");
    return `
    <article class="clip-card" data-clip="${clip.id}">
      <div class="clip-top">
        <div class="score">${Math.round(clip.score)}</div>
        <div>
          <input class="clip-title-input" maxlength="90" value="${escapeHtml(clip.title)}" aria-label="Clip title" />
          <p class="clip-reason">${escapeHtml(clip.reason)}</p>
        </div>
        <span class="clip-status">${escapeHtml(clip.status.replaceAll("_", " "))}</span>
      </div>
      <p class="clip-transcript">${escapeHtml(clip.transcript)}</p>
      <div class="render-options">
        <label class="select-field">Format
          <select class="clip-format">
            <option value="vertical_9_16" ${settings.format === "vertical_9_16" ? "selected" : ""}>TikTok / Shorts · 9:16</option>
            <option value="landscape_16_9" ${settings.format === "landscape_16_9" ? "selected" : ""}>YouTube · 16:9</option>
          </select>
        </label>
        <label class="select-field">Layout
          <select class="clip-layout">
            <option value="blur" ${settings.layout === "blur" ? "selected" : ""}>Full video + blur</option>
            <option value="crop" ${settings.layout === "crop" ? "selected" : ""}>Crop to fill</option>
          </select>
        </label>
        <label class="select-field">Crop focus
          <select class="clip-focus" ${settings.layout !== "crop" ? "disabled" : ""}>
            <option value="left" ${settings.cropFocus === "left" ? "selected" : ""}>Left</option>
            <option value="center" ${settings.cropFocus === "center" ? "selected" : ""}>Center</option>
            <option value="right" ${settings.cropFocus === "right" ? "selected" : ""}>Right</option>
          </select>
        </label>
        <label class="select-field">Subtitles
          <select class="clip-caption-position">
            <option value="top" ${settings.captionPosition === "top" ? "selected" : ""}>Top</option>
            <option value="middle" ${settings.captionPosition === "middle" ? "selected" : ""}>Middle</option>
            <option value="bottom" ${settings.captionPosition === "bottom" ? "selected" : ""}>Bottom</option>
          </select>
        </label>
      </div>
      <div class="subtitle-editor">
        <div class="subtitle-editor-heading">
          <label class="select-field preset-field">Subtitle style
            <select class="clip-caption-preset">
              <option value="clean" ${settings.captionPreset === "clean" ? "selected" : ""}>Clean</option>
              <option value="bold_social" ${settings.captionPreset === "bold_social" ? "selected" : ""}>Bold Social</option>
              <option value="boxed" ${settings.captionPreset === "boxed" ? "selected" : ""}>Boxed</option>
              <option value="custom" ${settings.captionPreset === "custom" ? "selected" : ""}>Custom</option>
            </select>
          </label>
          <button class="small-button apply-style-all" type="button" ${project.has_source ? "" : "disabled"}>Apply style to all clips</button>
        </div>
        <div class="subtitle-style-controls">
          <label class="select-field">Font
            <select class="clip-caption-font subtitle-custom-control">
              ${["Arial", "Helvetica", "Impact", "Georgia", "Courier New", "Avenir Next"].map((font) =>
                `<option value="${font}" ${settings.captionFont === font ? "selected" : ""}>${font}</option>`).join("")}
            </select>
          </label>
          <label class="range-field">Size <output class="caption-size-value">${settings.captionSize}</output>
            <input class="clip-caption-size subtitle-custom-control" type="range" min="36" max="96" step="1" value="${settings.captionSize}" />
          </label>
          <label class="color-field">Text color
            <input class="clip-caption-color subtitle-custom-control" type="color" value="${settings.captionColor}" />
          </label>
          <label class="check-field">
            <input class="clip-caption-bold subtitle-custom-control" type="checkbox" ${settings.captionBold ? "checked" : ""} />
            <span>Bold text</span>
          </label>
          <label class="color-field">Outline color
            <input class="clip-outline-color subtitle-custom-control" type="color" value="${settings.captionOutlineColor}" />
          </label>
          <label class="range-field">Outline <output class="outline-width-value">${settings.captionOutlineWidth}</output>
            <input class="clip-outline-width subtitle-custom-control" type="range" min="0" max="8" step="1" value="${settings.captionOutlineWidth}" />
          </label>
          <label class="select-field">Background
            <select class="clip-caption-background subtitle-custom-control">
              <option value="none" ${settings.captionBackground === "none" ? "selected" : ""}>None</option>
              <option value="shadow" ${settings.captionBackground === "shadow" ? "selected" : ""}>Shadow</option>
              <option value="box" ${settings.captionBackground === "box" ? "selected" : ""}>Box</option>
            </select>
          </label>
          <label class="color-field">Background color
            <input class="clip-background-color subtitle-custom-control" type="color" value="${settings.captionBackgroundColor}" />
          </label>
          <label class="range-field wide-control">Background opacity <output class="background-opacity-value">${settings.captionBackgroundOpacity}%</output>
            <input class="clip-background-opacity subtitle-custom-control" type="range" min="0" max="100" step="5" value="${settings.captionBackgroundOpacity}" />
          </label>
        </div>
      </div>
      <div class="clip-controls">
        <label class="time-field">Start <input class="clip-start" type="number" min="0" step="0.1" value="${Number(clip.start).toFixed(1)}" /></label>
        <label class="time-field">End <input class="clip-end" type="number" min="0" step="0.1" value="${Number(clip.end).toFixed(1)}" /></label>
        <div class="clip-actions">
          <button class="small-button preview-button" ${project.has_source ? "" : "disabled"}>Preview</button>
          ${clip.output_key ? `<a class="small-button download" href="${clip.download_url}" download>Download</a>` : ""}
          <button class="small-button accent render-button" ${project.has_source && !activeRender ? "" : "disabled"}>${renderLabel}</button>
        </div>
      </div>
    </article>`;
  }).join("");

  $$(".clip-card", list).forEach((card) => {
    const clipId = Number(card.dataset.clip);
    updateSubtitleEditorState(card);
    $$(".clip-format, .clip-layout, .clip-focus, .clip-caption-position", card).forEach((select) => {
      select.addEventListener("change", () => applyPreviewSettings(card));
    });
    $(".clip-caption-preset", card).addEventListener("change", (event) => {
      const preset = SUBTITLE_PRESETS[event.currentTarget.value];
      if (preset) setSubtitleStyleControls(card, preset);
      updateSubtitleEditorState(card);
      applyPreviewSettings(card);
    });
    $$(".subtitle-custom-control", card).forEach((control) => {
      control.addEventListener("input", () => {
        $(".clip-caption-preset", card).value = "custom";
        updateSubtitleEditorState(card);
        applyPreviewSettings(card);
      });
    });
    $(".apply-style-all", card).addEventListener("click", async (event) => {
      const button = event.currentTarget;
      button.disabled = true;
      button.textContent = "Applying…";
      try {
        const result = await api(`/api/projects/${project.id}/subtitle-style`, {
          method: "PUT", headers: { "Content-Type": "application/json" },
          body: JSON.stringify(subtitleStylePayload(card)),
        });
        state.project = result.project;
        renderReview(result.project);
        toast(`Style applied to ${result.updated} clips`);
      } catch (error) {
        toast(error.message);
        button.disabled = false;
        button.textContent = "Apply style to all clips";
      }
    });
    $(".preview-button", card).addEventListener("click", () => {
      const start = Number($(".clip-start", card).value);
      const end = Number($(".clip-end", card).value);
      if (!Number.isFinite(start) || !Number.isFinite(end) || end <= start) {
        toast("End time must be after start time");
        return;
      }
      applyPreviewSettings(card);
      state.previewEnd = end;
      video.currentTime = start;
      syncPreviewBackground();
      video.play().catch(() => {});
      card.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    const renderButton = $(".render-button", card);
    if (renderButton) renderButton.addEventListener("click", async () => {
      renderButton.disabled = true;
      renderButton.textContent = "Queued…";
      try {
        await api(`/api/clips/${clipId}/render`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            start: Number($(".clip-start", card).value),
            end: Number($(".clip-end", card).value),
            title: $(".clip-title-input", card).value,
            format: $(".clip-format", card).value,
            layout: $(".clip-layout", card).value,
            crop_focus: $(".clip-focus", card).value,
            ...subtitleStylePayload(card),
          }),
        });
        toast("Clip queued for rendering");
        beginProjectPolling();
        refreshProject();
      } catch (error) { toast(error.message); renderButton.disabled = false; }
    });
  });
  const previewCard = $(`.clip-card[data-clip="${state.previewClipId}"]`, list) || $(".clip-card", list);
  if (previewCard && project.has_source) applyPreviewSettings(previewCard);
}

function uploadWithProgress(url, method, file, headers = {}) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, url);
    Object.entries(headers).forEach(([key, value]) => xhr.setRequestHeader(key, value));
    xhr.upload.onprogress = (event) => {
      if (!event.lengthComputable) return;
      const percent = Math.round(event.loaded / event.total * 100);
      $("#uploadBar").style.width = `${percent}%`;
      $("#uploadStatus").textContent = `Uploading ${percent}%`;
    };
    xhr.onload = () => xhr.status >= 200 && xhr.status < 300 ? resolve() : reject(new Error(`Upload failed (${xhr.status})`));
    xhr.onerror = () => reject(new Error("Upload failed. For R2, verify the bucket CORS configuration."));
    if (method === "POST") {
      const data = new FormData();
      data.append("file", file);
      xhr.send(data);
    } else xhr.send(file);
  });
}

$("#uploadForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = $("#fileInput").files[0];
  if (!file) return toast("Choose a video first");
  const button = $("button[type=submit]", event.currentTarget);
  button.disabled = true;
  $("#uploadProgress").classList.remove("hidden");
  try {
    const intent = await api("/api/projects/upload-intent", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ filename: file.name, content_type: file.type || "video/mp4", title: $("#uploadTitle").value }),
    });
    await uploadWithProgress(intent.upload.url, intent.upload.method, file, intent.upload.headers);
    $("#uploadStatus").textContent = "Upload complete. Starting analysis…";
    await api(`/api/projects/${intent.project.id}/upload-complete`, { method: "POST" });
    openProject(intent.project.id);
  } catch (error) { toast(error.message); }
  finally { button.disabled = false; }
});

$("#urlForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("button[type=submit]", event.currentTarget);
  button.disabled = true;
  try {
    const project = await api("/api/projects/url", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: $("#urlInput").value, title: $("#urlTitle").value }),
    });
    openProject(project.id);
  } catch (error) { toast(error.message); }
  finally { button.disabled = false; }
});

$$('.tab').forEach((tab) => tab.addEventListener("click", () => {
  $$('.tab').forEach((item) => item.classList.toggle("active", item === tab));
  $$('.tab-panel').forEach((panel) => panel.classList.toggle("active", panel.id === `${tab.dataset.tab}Form`));
}));

$("#fileInput").addEventListener("change", (event) => {
  const file = event.target.files[0];
  $("#fileLabel").textContent = file ? file.name : "Choose a long video";
});

const dropZone = $("#dropZone");
["dragenter", "dragover"].forEach((name) => dropZone.addEventListener(name, (event) => { event.preventDefault(); dropZone.classList.add("dragging"); }));
["dragleave", "drop"].forEach((name) => dropZone.addEventListener(name, (event) => { event.preventDefault(); dropZone.classList.remove("dragging"); }));
dropZone.addEventListener("drop", (event) => {
  if (event.dataTransfer.files.length) {
    $("#fileInput").files = event.dataTransfer.files;
    $("#fileLabel").textContent = event.dataTransfer.files[0].name;
  }
});

const sourceVideo = $("#sourceVideo");
const previewBackground = $("#previewBackground");
sourceVideo.addEventListener("play", () => {
  syncPreviewBackground();
  if (!previewBackground.classList.contains("hidden")) previewBackground.play().catch(() => {});
});
sourceVideo.addEventListener("pause", () => previewBackground.pause());
sourceVideo.addEventListener("seeking", syncPreviewBackground);
sourceVideo.addEventListener("ratechange", () => { previewBackground.playbackRate = sourceVideo.playbackRate; });
previewBackground.addEventListener("loadedmetadata", syncPreviewBackground);
sourceVideo.addEventListener("timeupdate", () => {
  syncPreviewBackground();
  if (state.previewEnd !== null && sourceVideo.currentTime >= state.previewEnd) {
    const previewEnd = state.previewEnd;
    state.previewEnd = null;
    sourceVideo.pause();
    sourceVideo.currentTime = previewEnd;
    syncPreviewBackground();
  }
});

$("#homeButton").addEventListener("click", showHome);
$("#backButton").addEventListener("click", showHome);
$("#refreshButton").addEventListener("click", () => state.projectId ? refreshProject() : refreshHome());
$("#retryButton").addEventListener("click", async () => {
  try {
    await api(`/api/projects/${state.projectId}/retry`, { method: "POST" });
    toast("Analysis queued");
    beginProjectPolling();
    refreshProject();
  }
  catch (error) { toast(error.message); }
});
$("#qualityButton").addEventListener("click", async () => {
  if (!confirm("Re-transcribe with the higher-quality model? This costs about twice as much and replaces the current candidates.")) return;
  try {
    await api(`/api/projects/${state.projectId}/reanalyze-high-quality`, { method: "POST" });
    toast("Higher-quality transcription queued");
    beginProjectPolling();
    refreshProject();
  } catch (error) { toast(error.message); }
});
$("#finalizeButton").addEventListener("click", async () => {
  if (!confirm("Delete the source video from storage? Rendered clips will be kept.")) return;
  try { await api(`/api/projects/${state.projectId}/finalize`, { method: "POST" }); toast("Project finalized"); refreshProject(); }
  catch (error) { toast(error.message); }
});
$("#deleteButton").addEventListener("click", async () => {
  if (!confirm("Delete this project, its source, and all rendered clips?")) return;
  try { await api(`/api/projects/${state.projectId}`, { method: "DELETE" }); toast("Project deleted"); showHome(); }
  catch (error) { toast(error.message); }
});

const initialId = location.hash.slice(1);
if (initialId) openProject(initialId); else refreshHome();
