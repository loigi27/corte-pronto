const form = document.querySelector("#upload");
const fileInput = document.querySelector("#video");
const send = document.querySelector("#send");
const progress = document.querySelector("#progress");
const status = document.querySelector("#status");
const ready = document.querySelector("#ready");
const editStatus = document.querySelector("#edit-status");
const outputs = document.querySelector("#outputs");
const links = document.querySelector("#links");
const labels = {"video-editado.mp4": "Vídeo editado", "thumbnail.jpg": "Thumbnail", "titulo.txt": "Título"};
const chunkSize = 8 * 1024 * 1024;
const fileLimit = 5_000_000_000;
let activeId;
let refreshTimer;

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: {"X-Corte-Studio": "1", ...options.headers},
  });
  if (!response.headers.get("Content-Type")?.includes("application/json")) {
    throw new Error("Não foi possível acessar o estúdio. Verifique a conexão e tente novamente.");
  }
  const data = await response.json();
  if (!response.ok) throw new Error(data.erro || "O envio falhou.");
  return data;
}

function showReady(job) {
  activeId = job.id;
  ready.hidden = false;
  const phases = {"na-fila": "Aguardando edição", analisando: "Analisando cenas…",
    editando: "Editando e exportando…", concluido: "Edição pronta",
    erro: "Falha na edição. Verifique se o vídeo abre normalmente e envie outra cópia."};
  editStatus.textContent = phases[job.edicao] || phases["na-fila"];
  status.textContent = "Envio concluído.";
  links.replaceChildren();
  for (const name of job.resultados) {
    const li = document.createElement("li");
    const link = document.createElement("a");
    link.href = `/resultado/${job.id}/${name}`;
    link.textContent = labels[name];
    li.append(link);
    links.append(li);
  }
  outputs.hidden = !job.resultados.length;
  if (job.resultados.includes("video-editado.mp4") && job.resultados.includes("thumbnail.jpg")) {
    showCorteReview({id: job.id, video: `/midia/${job.id}/video-editado.mp4`,
      thumbnail: `/midia/${job.id}/thumbnail.jpg`, chatUrl: job.chat, manual: true});
  }
  clearTimeout(refreshTimer);
  if (job.edicao !== "concluido" && job.edicao !== "erro") {
    refreshTimer = setTimeout(async () => {
      try {
        const current = await api(`/api/video/${job.id}`);
        if (activeId === job.id) showReady(current);
      } catch {
        if (activeId === job.id) status.textContent = "Reabra esta página para atualizar os resultados.";
      }
    }, 5000);
  }
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  const file = fileInput.files[0];
  if (!file || file.size < 1 || file.size > fileLimit) {
    status.textContent = "Escolha um vídeo de até 5 GB.";
    return;
  }
  const key = JSON.stringify([file.name, file.size, file.lastModified]);
  send.disabled = true;
  fileInput.disabled = true;
  ready.hidden = true;
  hideCorteReview();
  activeId = null;
  clearTimeout(refreshTimer);
  progress.hidden = false;
  try {
    const previous = localStorage.getItem("corte-upload:" + key);
    let job;
    if (previous) {
      job = await api(`/api/video/${previous}`);
    } else {
      job = await api("/api/video", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({nome: file.name, tamanho: file.size}),
      });
      localStorage.setItem("corte-upload:" + key, job.id);
    }
    let offset = job.recebido || 0;
    while (offset < file.size) {
      progress.value = offset / file.size;
      status.textContent = `Enviando… ${Math.floor(progress.value * 100)}%`;
      job = await api(`/api/video/${job.id}`, {
        method: "PUT",
        headers: {"Upload-Offset": String(offset)},
        body: file.slice(offset, offset + chunkSize),
      });
      offset = job.recebido;
    }
    progress.value = 1;
    localStorage.setItem("corte-active", job.id);
    showReady(job);
  } catch (error) {
    status.textContent = `${error.message} Selecione o mesmo arquivo para continuar.`;
  } finally {
    send.disabled = false;
    fileInput.disabled = false;
  }
});

const sharedId = new URLSearchParams(location.search).get("edicao");
const previousId = sharedId || localStorage.getItem("corte-active");
if (previousId && /^[0-9a-f]{32}$/.test(previousId)) {
  api(`/api/video/${previousId}`).then(job => {
    if (job.pronto && !send.disabled) showReady(job);
  }).catch(() => {
    if (!sharedId) localStorage.removeItem("corte-active");
    else status.textContent = "Esta edição não está disponível no estúdio.";
  });
}
