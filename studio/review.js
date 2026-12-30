const byId = id => document.getElementById(id);
const root = byId("review");
const video = byId("review-player");
const thumb = byId("review-image");
const canvas = byId("review-canvas");
const ctx = canvas.getContext("2d");
const slider = byId("review-scrub");
const note = byId("review-note");
let current;
let target = "video";
let start = null;
let end = null;
let frame = null;
let drawing = false;
let strokes = [];
let stroke = null;
let sendToChat;
const handoff = byId("review-chat-handoff");
const chatMessage = byId("review-chat-message");
const chatLink = byId("review-chat-link");
let drafts = {};
const frameRate = 30;

function clock(seconds) {
  const mins = Math.floor(seconds / 60);
  return `${mins}:${Math.floor(seconds % 60).toString().padStart(2, "0")}`;
}

function describe() {
  byId("review-selection").textContent = target === "thumbnail"
    ? (strokes.length ? "Área marcada na thumbnail" : "Thumbnail inteira")
    : start !== null && end !== null ? `Trecho ${clock(start)} a ${clock(end)}`
      : frame !== null ? `Quadro em ${frame.toFixed(2)} s`
        : start !== null ? `Início em ${clock(start)}` : end !== null ? `Fim em ${clock(end)}` : "";
}

function repaint() {
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.lineWidth = Math.max(3, canvas.width / 180);
  ctx.lineCap = "round";
  ctx.lineJoin = "round";
  ctx.strokeStyle = "#c6ff79";
  ctx.fillStyle = "#c6ff79";
  for (const points of strokes) {
    const [first] = points;
    ctx.beginPath();
    ctx.moveTo(first[0] * canvas.width, first[1] * canvas.height);
    for (const [x, y] of points.slice(1)) ctx.lineTo(x * canvas.width, y * canvas.height);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(first[0] * canvas.width, first[1] * canvas.height, ctx.lineWidth / 2, 0, 2 * Math.PI);
    ctx.fill();
  }
}

function resize() {
  const stage = byId("review-stage");
  canvas.width = stage.clientWidth;
  canvas.height = stage.clientHeight;
  repaint();
}

function clearFrame() {
  frame = null;
  strokes = [];
  stroke = null;
  drawing = false;
  canvas.hidden = true;
  byId("review-draw").setAttribute("aria-pressed", "false");
  describe();
}

function resetSelection() {
  start = end = null;
  clearFrame();
}

function seekFrame(direction) {
  if (!Number.isFinite(video.duration) || video.duration <= 0) return;
  video.pause();
  clearFrame();
  const index = Math.floor(video.currentTime * frameRate + 0.0001);
  const last = Math.max(0, Math.ceil(video.duration * frameRate) - 1);
  const next = Math.max(0, Math.min(last, index + direction));
  video.currentTime = Math.min(video.duration - 0.0001, (next + 0.5) / frameRate);
  syncTime();
}

function syncTime() {
  slider.value = video.currentTime;
  const ff = Math.floor((video.currentTime % 1) * frameRate).toString().padStart(2, "0");
  byId("review-clock").textContent = `${clock(video.currentTime)}:${ff}`;
}
function syncPlayback() {
  const play = byId("review-play");
  play.textContent = video.paused ? "▶" : "❚❚";
  play.setAttribute("aria-label", video.paused ? "Reproduzir" : "Pausar");
}
function switchTarget(next) {
  drafts[target] = {start, end, frame, strokes, note: note.value};
  target = next;
  video.pause();
  video.hidden = target !== "video";
  thumb.hidden = target !== "thumbnail";
  byId("review-transport").hidden = video.hidden;
  byId("review-start").hidden = video.hidden;
  byId("review-end").hidden = video.hidden;
  byId("review-video").setAttribute("aria-pressed", String(!video.hidden));
  byId("review-thumbnail").setAttribute("aria-pressed", String(!thumb.hidden));
  resetSelection();
  const draft = drafts[target];
  note.value = draft?.note || "";
  if (draft) {
    ({start, end, frame, strokes} = draft);
    if (target === "video" && frame !== null) video.currentTime = frame;
    canvas.hidden = !strokes.length;
    canvas.style.pointerEvents = "none";
    resize();
    describe();
  }
  byId("review-feedback").textContent = "";
}

globalThis.showCorteReview = (job, transport) => {
  if (current?.id === job.id) return;
  current = job;
  sendToChat = transport;
  root.hidden = false;
  handoff.hidden = true;
  chatLink.hidden = !job.chatUrl;
  if (job.chatUrl) chatLink.href = job.chatUrl;
  byId("review-narrate").textContent = transport ? "Pedir narração do Sound"
    : "Preparar pedido para o Sound";
  video.src = job.video;
  thumb.src = job.thumbnail;
  resetSelection();
  note.value = "";
  drafts = {};
  target = "video";
  switchTarget("video");
  document.dispatchEvent(new CustomEvent("corte-review-open", {detail: job}));
  byId("review-send").textContent = transport ? "Enviar pedido ao chat" : "Copiar pedido";
};
globalThis.hideCorteReview = () => {
  video.pause();
  root.hidden = true;
  current = null;
};

byId("review-video").onclick = () => switchTarget("video");
byId("review-thumbnail").onclick = () => switchTarget("thumbnail");
byId("review-play").onclick = async () => {
  if (video.paused) {
    if (drawing || frame !== null) clearFrame();
    try {
      await video.play();
    } catch {
      byId("review-feedback").textContent = "O vídeo não pôde ser reproduzido neste painel.";
    }
  } else video.pause();
};
byId("review-prev").onclick = () => seekFrame(-1);
byId("review-next").onclick = () => seekFrame(1);
video.onloadedmetadata = () => { slider.max = video.duration; syncTime(); resize(); };
video.ontimeupdate = syncTime;
video.onplay = video.onpause = syncPlayback;
thumb.onload = resize;
slider.oninput = () => {
  if (frame !== null) clearFrame();
  video.currentTime = Number(slider.value);
  syncTime();
};
byId("review-start").onclick = () => {
  video.pause();
  start = video.currentTime;
  if (end !== null && end <= start) end = null;
  describe();
};
byId("review-end").onclick = () => {
  video.pause();
  end = video.currentTime;
  if (start !== null && start >= end) start = null;
  describe();
};
byId("review-draw").onclick = () => {
  video.pause();
  drawing = !drawing;
  canvas.hidden = !drawing && !strokes.length;
  canvas.style.pointerEvents = drawing ? "auto" : "none";
  if (drawing && target === "video") frame = video.currentTime;
  byId("review-draw").setAttribute("aria-pressed", String(drawing));
  resize();
  describe();
};
byId("review-clear").onclick = resetSelection;
function point(event) {
  const box = canvas.getBoundingClientRect();
  const clamp = value => Math.max(0, Math.min(1, value));
  return [clamp((event.clientX - box.left) / box.width), clamp((event.clientY - box.top) / box.height)]
    .map(value => Number(value.toFixed(4)));
}
canvas.onpointerdown = event => {
  if (!drawing || strokes.length >= 24) return;
  canvas.setPointerCapture(event.pointerId);
  stroke = [point(event)];
  strokes.push(stroke);
  repaint();
  describe();
};
canvas.onpointermove = event => {
  if (!stroke || !canvas.hasPointerCapture(event.pointerId) || stroke.length >= 80) return;
  stroke.push(point(event));
  repaint();
};
canvas.onpointerup = canvas.onpointercancel = () => { stroke = null; };
if (globalThis.ResizeObserver) new ResizeObserver(resize).observe(byId("review-stage"));

async function copyChatMessage() {
  const feedback = byId("review-feedback");
  try {
    await navigator.clipboard.writeText(chatMessage.value);
    feedback.textContent = "Mensagem copiada. Abra a conversa, cole e envie.";
  } catch {
    chatMessage.focus();
    chatMessage.select();
    feedback.textContent = "Copie o texto selecionado, cole na conversa e envie.";
  }
}

byId("review-chat-copy").onclick = copyChatMessage;

async function submitReview(prompt) {
  const feedback = byId("review-feedback");
  if (sendToChat) {
    try {
      await sendToChat(prompt);
      feedback.textContent = "Pedido enviado ao chat.";
      handoff.hidden = true;
      return;
    } catch {
      feedback.textContent = "O chat não recebeu o pedido. Você pode copiar a mensagem abaixo.";
    }
  }
  chatMessage.value = prompt;
  handoff.hidden = false;
  await copyChatMessage();
}

byId("review-narrate").onclick = () => submitReview(
  `Use o Corte Pronto e o Sound para adicionar narração com loigi-dev v2 à edição ${current.id}. `
  + "Analise o vídeo editado, escreva a narração em português do Brasil, sincronize e preserve a versão anterior."
);

byId("review-send").onclick = async () => {
  const feedback = byId("review-feedback");
  if (!note.value.trim()) {
    feedback.textContent = "Descreva o ajuste que você quer pedir.";
    note.focus();
    return;
  }
  const prompt = "Use o Corte Pronto para revisar a edição indicada. Preserve a versão anterior. "
    + "Os traços são coordenadas normalizadas [x,y] sobre a imagem, com origem no canto superior esquerdo.\n"
    + JSON.stringify({id: current.id, alvo: target, inicio: start, fim: end, quadro: frame,
      tracos: strokes, montagem: globalThis.corteTimelineContext?.(), pedido: note.value.trim()});
  await submitReview(prompt);
};
