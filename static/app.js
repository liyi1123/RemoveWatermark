const fileInput = document.getElementById("fileInput");
const uploadBtn = document.getElementById("uploadBtn");
const checkEnvBtn = document.getElementById("checkEnvBtn");
const mergeBtn = document.getElementById("mergeBtn");
const mergeUploadBtn = document.getElementById("mergeUploadBtn");
const mergeFileInput = document.getElementById("mergeFileInput");
const mergeQueueInfo = document.getElementById("mergeQueueInfo");
const mergeQueueList = document.getElementById("mergeQueueList");
const taskList = document.getElementById("taskList");
const statusEl = document.getElementById("status");
const mergeResult = document.getElementById("mergeResult");
const mergedVideo = document.getElementById("mergedVideo");
const mergedDownload = document.getElementById("mergedDownload");

const tasks = new Map();
let currentMergeBatchId = null;
let mergeQueueItems = [];

function setStatus(msg) {
  statusEl.textContent = msg;
}

async function checkEnvironment() {
  setStatus("Checking environment...");
  try {
    const res = await fetch("/check_env");
    const data = await res.json();
    if (!res.ok) throw new Error("Environment check failed");
    if (data.ffmpeg_ok) {
      setStatus(`ffmpeg OK: ${data.ffmpeg_path}`);
    } else {
      setStatus("ffmpeg NOT found. Add ffmpeg to PATH, or set FFMPEG_PATH.");
    }
  } catch (err) {
    setStatus(`Environment check failed: ${err.message}`);
  }
}

function syncQueueOrderFromDom() {
  const ids = Array.from(mergeQueueList.querySelectorAll(".merge-item")).map((el) => el.dataset.itemId);
  const map = new Map(mergeQueueItems.map((x) => [x.id, x]));
  mergeQueueItems = ids.map((id) => map.get(id)).filter(Boolean);
}

function getDragAfterElement(container, y) {
  const elements = [...container.querySelectorAll(".merge-item:not(.dragging)")];
  let closest = null;
  let closestOffset = Number.NEGATIVE_INFINITY;
  for (const el of elements) {
    const box = el.getBoundingClientRect();
    const offset = y - box.top - box.height / 2;
    if (offset < 0 && offset > closestOffset) {
      closestOffset = offset;
      closest = el;
    }
  }
  return closest;
}

function renderMergeQueue() {
  mergeQueueList.innerHTML = "";
  if (!mergeQueueItems.length) return;

  for (const item of mergeQueueItems) {
    const row = document.createElement("div");
    row.className = "merge-item";
    row.draggable = true;
    row.dataset.itemId = item.id;
    row.dataset.serverName = item.server_name || "";

    const video = document.createElement("video");
    video.src = item.preview_url;
    video.controls = true;

    const name = document.createElement("div");
    name.className = "merge-item-name";
    name.textContent = item.name;

    row.append(video, name);

    row.addEventListener("dragstart", () => row.classList.add("dragging"));
    row.addEventListener("dragend", () => {
      row.classList.remove("dragging");
      syncQueueOrderFromDom();
    });
    mergeQueueList.append(row);
  }
}

mergeQueueList.addEventListener("dragover", (evt) => {
  evt.preventDefault();
  const dragging = mergeQueueList.querySelector(".merge-item.dragging");
  if (!dragging) return;
  const afterElement = getDragAfterElement(mergeQueueList, evt.clientY);
  if (!afterElement) {
    mergeQueueList.appendChild(dragging);
  } else {
    mergeQueueList.insertBefore(dragging, afterElement);
  }
});

function createTaskCard(job) {
  const card = document.createElement("article");
  card.className = "task-item";
  card.dataset.jobId = job.job_id;

  const head = document.createElement("div");
  head.className = "task-head";

  const name = document.createElement("div");
  name.className = "task-name";
  name.textContent = job.original_name || job.job_id;

  const meta = document.createElement("div");
  meta.className = "task-meta";
  meta.textContent = `${job.type} | ${job.width}x${job.height}`;
  head.append(name, meta);

  const viewer = document.createElement("div");
  viewer.className = "viewer-wrap";

  const img = document.createElement("img");
  img.alt = "preview";
  img.classList.add("hidden");
  const video = document.createElement("video");
  video.controls = true;
  video.classList.add("hidden");
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  viewer.append(img, video, canvas);

  const actions = document.createElement("div");
  actions.className = "task-actions";
  const processBtn = document.createElement("button");
  processBtn.type = "button";
  processBtn.textContent = "Process This Item";
  const coord = document.createElement("span");
  coord.textContent = "Rect: not selected";
  actions.append(processBtn, coord);

  const result = document.createElement("div");
  result.className = "task-result hidden";
  const download = document.createElement("a");
  download.href = "#";
  download.download = "";
  download.textContent = "Download Result";
  result.append(download);

  card.append(head, viewer, actions, result);
  taskList.append(card);

  const state = {
    job,
    img,
    video,
    canvas,
    ctx,
    coord,
    processBtn,
    result,
    download,
    startPoint: null,
    rect: null,
  };
  tasks.set(job.job_id, state);

  function drawSelection(tempRect = null) {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    const rect = tempRect || state.rect;
    if (!rect) return;
    const x = Math.min(rect.x1, rect.x2);
    const y = Math.min(rect.y1, rect.y2);
    const w = Math.abs(rect.x2 - rect.x1);
    const h = Math.abs(rect.y2 - rect.y1);
    ctx.fillStyle = "rgba(15, 118, 110, 0.18)";
    ctx.strokeStyle = "#0f766e";
    ctx.lineWidth = 2;
    ctx.fillRect(x, y, w, h);
    ctx.strokeRect(x, y, w, h);
  }

  function updateCanvasSize() {
    const target = job.type === "image" ? img : video;
    const rect = target.getBoundingClientRect();
    canvas.width = Math.max(1, Math.floor(rect.width));
    canvas.height = Math.max(1, Math.floor(rect.height));
    canvas.style.width = `${canvas.width}px`;
    canvas.style.height = `${canvas.height}px`;
    drawSelection();
  }

  function getCanvasPoint(evt) {
    const bounds = canvas.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(canvas.width, evt.clientX - bounds.left)),
      y: Math.max(0, Math.min(canvas.height, evt.clientY - bounds.top)),
    };
  }

  function getRealRect() {
    if (!state.rect) return null;
    const x = Math.min(state.rect.x1, state.rect.x2);
    const y = Math.min(state.rect.y1, state.rect.y2);
    const w = Math.abs(state.rect.x2 - state.rect.x1);
    const h = Math.abs(state.rect.y2 - state.rect.y1);
    if (w < 2 || h < 2) return null;
    const scaleX = job.width / canvas.width;
    const scaleY = job.height / canvas.height;
    return {
      x: Math.round(x * scaleX),
      y: Math.round(y * scaleY),
      w: Math.round(w * scaleX),
      h: Math.round(h * scaleY),
    };
  }

  canvas.addEventListener("mousedown", (evt) => {
    state.startPoint = getCanvasPoint(evt);
    state.rect = {
      x1: state.startPoint.x,
      y1: state.startPoint.y,
      x2: state.startPoint.x,
      y2: state.startPoint.y,
    };
    drawSelection();
  });

  canvas.addEventListener("mousemove", (evt) => {
    if (!state.startPoint) return;
    const p = getCanvasPoint(evt);
    drawSelection({ x1: state.startPoint.x, y1: state.startPoint.y, x2: p.x, y2: p.y });
  });

  window.addEventListener("mouseup", (evt) => {
    if (!state.startPoint) return;
    const p = getCanvasPoint(evt);
    state.rect = { x1: state.startPoint.x, y1: state.startPoint.y, x2: p.x, y2: p.y };
    state.startPoint = null;
    drawSelection();
    const rr = getRealRect();
    state.coord.textContent = rr ? `Rect: x=${rr.x}, y=${rr.y}, w=${rr.w}, h=${rr.h}` : "Rect: not selected";
  });

  processBtn.addEventListener("click", async () => {
    const rr = getRealRect();
    if (!rr) {
      setStatus(`[${job.original_name}] please select a valid rectangle first.`);
      return;
    }
    setStatus(`[${job.original_name}] processing...`);
    processBtn.disabled = true;
    try {
      const res = await fetch("/process", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          job_id: job.job_id,
          x: rr.x,
          y: rr.y,
          w: rr.w,
          h: rr.h,
        }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Processing failed");

      state.result.classList.remove("hidden");
      state.download.href = data.result_url;
      state.download.download = `${job.original_name || job.job_id}_processed`;
      setStatus(`[${job.original_name}] done.`);
    } catch (err) {
      setStatus(`[${job.original_name}] processing failed: ${err.message}`);
    } finally {
      processBtn.disabled = false;
    }
  });

  if (job.type === "image") {
    img.classList.remove("hidden");
    img.onload = updateCanvasSize;
    img.src = job.preview_url;
  } else {
    video.classList.remove("hidden");
    video.onloadedmetadata = updateCanvasSize;
    video.src = job.preview_url;
    video.currentTime = 0;
  }

  window.addEventListener("resize", updateCanvasSize);
}

async function uploadSingle(file) {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch("/upload", { method: "POST", body: formData });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Upload failed");
  return data;
}

uploadBtn.addEventListener("click", async () => {
  const files = Array.from(fileInput.files || []);
  if (!files.length) {
    setStatus("Please select at least one file.");
    return;
  }

  setStatus(`Uploading ${files.length} file(s)...`);
  let ok = 0;
  let fail = 0;
  for (const f of files) {
    try {
      const job = await uploadSingle(f);
      createTaskCard(job);
      ok += 1;
    } catch (err) {
      fail += 1;
      setStatus(`Upload error on ${f.name}: ${err.message}`);
    }
  }
  setStatus(`Upload finished. success=${ok}, failed=${fail}`);
});

mergeUploadBtn.addEventListener("click", async () => {
  const file = mergeFileInput.files?.[0];
  if (!file) {
    setStatus("Please choose 1 video file first.");
    return;
  }

  setStatus(`Uploading merge video: ${file.name} ...`);
  mergeUploadBtn.disabled = true;
  try {
    const formData = new FormData();
    formData.append("files", file);
    if (currentMergeBatchId) {
      formData.append("batch_id", currentMergeBatchId);
    }

    const res = await fetch("/merge_upload", {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Merge upload failed");

    currentMergeBatchId = data.batch_id;
    mergeQueueItems = data.items || [];
    renderMergeQueue();
    mergeQueueInfo.textContent = `Uploaded ${data.total_count} video(s). Drag to reorder if needed.`;
    mergeFileInput.value = "";
    setStatus(`Merge queue updated: total ${data.total_count}.`);
  } catch (err) {
    setStatus(`Merge upload failed: ${err.message}`);
  } finally {
    mergeUploadBtn.disabled = false;
  }
});

mergeBtn.addEventListener("click", async () => {
  if (!currentMergeBatchId || mergeQueueItems.length < 2) {
    setStatus("Please upload at least 2 merge videos first.");
    return;
  }

  const orderedItemIds = mergeQueueItems.map((x) => x.id);
  const orderedServerNames = mergeQueueItems.map((x) => x.server_name).filter(Boolean);
  setStatus("Merging uploaded videos...");
  mergeBtn.disabled = true;
  try {
    const res = await fetch("/merge_run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        batch_id: currentMergeBatchId,
        ordered_item_ids: orderedItemIds,
        ordered_server_names: orderedServerNames,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Merge failed");

    mergeResult.classList.remove("hidden");
    mergedVideo.src = data.result_url;
    mergedDownload.href = data.result_url;
    currentMergeBatchId = null;
    mergeQueueItems = [];
    renderMergeQueue();
    mergeQueueInfo.textContent = "No merge batch uploaded.";
    setStatus("Merge done.");
  } catch (err) {
    setStatus(`Merge failed: ${err.message}`);
  } finally {
    mergeBtn.disabled = false;
  }
});

checkEnvBtn.addEventListener("click", checkEnvironment);
