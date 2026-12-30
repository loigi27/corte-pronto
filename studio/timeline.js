(() => {
  const el = id => document.getElementById(`timeline-${id}`);
  const player = document.getElementById("review-player");
  const panel = document.getElementById("manual-editor");
  const fps = 30;
  const time = frames => Number((frames / fps).toFixed(4));
  let job, clips, selected, history, cover, previewIndex, timer;
  let activeExport;

  function setStatus(message) { el("status").textContent = message; }
  function ready() { return clips?.length > 0; }
  function render() {
    const clip = clips[selected];
    const total = clips.reduce((sum, item) => sum + item.end - item.start, 0);
    el("duration").textContent = `${time(total).toFixed(2)} s`;
    el("start").value = time(clip.start);
    el("end").value = time(clip.end);
    el("remove").disabled = clips.length === 1;
    el("left").disabled = selected === 0;
    el("right").disabled = selected === clips.length - 1;
    el("undo").disabled = !history.length;
    const track = el("track");
    track.replaceChildren();
    clips.forEach((item, index) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "timeline-clip";
      button.style.flexGrow = String(item.end - item.start);
      button.textContent = `Clipe ${index + 1} · ${time(item.end - item.start).toFixed(1)} s`;
      button.setAttribute("aria-pressed", String(index === selected));
      button.onclick = () => {
        stopPreview();
        selected = index;
        player.currentTime = time(item.start);
        render();
      };
      track.append(button);
    });
  }
  function stopPreview() {
    previewIndex = null;
    player.pause();
    el("preview").textContent = "Prévia da montagem";
  }
  function edit(change) {
    if (!ready()) return;
    stopPreview();
    history.push({clips: clips.map(item => ({...item})), selected});
    if (history.length > 50) history.shift();
    change();
    render();
  }
  document.addEventListener("corte-review-open", event => {
    clearTimeout(timer);
    stopPreview();
    job = event.detail.manual ? event.detail : null;
    panel.hidden = !job;
    clips = null;
    activeExport = null;
    el("download").hidden = true;
    el("cover-download").hidden = true;
    el("export").disabled = false;
    setStatus("");
    if (!job) return;
    const source = job.id;
    player.addEventListener("loadedmetadata", () => {
      if (job?.id !== source) return;
      clips = [{start: 0, end: Math.round(player.duration * fps)}];
      selected = 0;
      history = [];
      cover = null;
      render();
    }, {once: true});
  });
  document.getElementById("review-thumbnail").addEventListener("click", stopPreview);
  el("preview").onclick = async () => {
    if (previewIndex !== null && previewIndex !== undefined) { stopPreview(); return; }
    if (!ready()) return;
    document.getElementById("review-video").click();
    previewIndex = 0;
    player.currentTime = time(clips[0].start);
    el("preview").textContent = "Parar prévia";
    try { await player.play(); } catch { stopPreview(); }
  };
  function advancePreview() {
    if (previewIndex == null || player.seeking) return;
    if (!player.ended && player.currentTime < time(clips[previewIndex].end)) return;
    previewIndex += 1;
    if (previewIndex >= clips.length) { stopPreview(); return; }
    player.currentTime = time(clips[previewIndex].start);
    if (player.paused) player.play().catch(stopPreview);
  }
  player.addEventListener("timeupdate", advancePreview);
  player.addEventListener("ended", advancePreview);
  el("split").onclick = () => {
    if (!ready()) return;
    const i = selected;
    const clip = clips[i];
    const cut = Math.round(player.currentTime * fps);
    if (cut <= clip.start || cut >= clip.end) {
      setStatus("Posicione o cursor dentro do clipe selecionado.");
      return;
    }
    if (clips.length >= 32) { setStatus("A montagem aceita até 32 clipes."); return; }
    edit(() => {
      clips.splice(i, 1, {start: clip.start, end: cut}, {start: cut, end: clip.end});
      selected += 1;
    });
    setStatus("Clipe dividido.");
  };
  el("remove").onclick = () => edit(() => {
    if (clips.length < 2) return;
    clips.splice(selected, 1);
    selected = Math.min(selected, clips.length - 1);
  });
  function move(direction) {
    const to = selected + direction;
    if (!ready() || to < 0 || to >= clips.length) return;
    edit(() => {
      [clips[to], clips[selected]] = [clips[selected], clips[to]];
      selected = to;
    });
  }
  el("left").onclick = () => move(-1);
  el("right").onclick = () => move(1);
  el("undo").onclick = () => {
    if (!history?.length) return;
    stopPreview();
    ({clips, selected} = history.pop());
    render();
    setStatus("Última alteração desfeita.");
  };
  el("trim").onclick = () => {
    if (!ready()) return;
    const start = Math.round(el("start").valueAsNumber * fps);
    const end = Math.round(el("end").valueAsNumber * fps);
    if (!Number.isInteger(start) || !Number.isInteger(end) || start < 0 || end <= start ||
        end > Math.round(player.duration * fps)) {
      setStatus("Informe um início e um fim válidos dentro do vídeo.");
      return;
    }
    edit(() => { clips[selected] = {start, end}; });
    setStatus("Limites do clipe atualizados.");
  };
  el("thumbnail").onclick = () => {
    if (!ready()) return;
    const position = player.currentTime;
    if (!clips.some(clip => position >= time(clip.start) && position < time(clip.end))) {
      setStatus("Escolha um quadro dentro dos clipes da montagem.");
      return;
    }
    cover = position;
    setStatus(`Quadro da capa marcado em ${cover.toFixed(2)} s do vídeo.`);
  };
  function plan() {
    const transition = el("transition").checked;
    let duration = 0;
    let thumbnailAt;
    const segments = clips.map((clip, index) => {
      const length = clip.end - clip.start;
      const previous = clips[index - 1];
      const overlap = transition && index ? Math.min(8, Math.floor((length - 1) / 2), Math.floor((previous.end - previous.start - 1) / 2)) : 0;
      const start = time(clip.start);
      const end = time(clip.end);
      if (thumbnailAt === undefined && cover !== null && cover >= start && cover < end) {
        thumbnailAt = time(duration - overlap) + cover - start;
      }
      duration += length - overlap;
      return {start, end, transition: time(overlap)};
    });
    return {title: el("title").value.trim() || "Minha edição",
      cover_text: el("cover").value.trim() || "MINHA EDIÇÃO",
      thumbnail_at: thumbnailAt ?? Math.min(2, time(duration) / 2), clips: segments};
  }
  globalThis.corteTimelineContext = () => ready() ? plan().clips : undefined;

  async function monitor(identifier, version) {
    try {
      const result = await api(`/api/video/${identifier}/montagens/${version}`);
      if (job?.id !== identifier || activeExport !== version) return;
      if (result.estado === "concluido") {
        const path = `/montagens/${identifier}/${version}`;
        el("download").href = result.mp4 || `${path}/video-editado.mp4`;
        el("cover-download").href = result.thumbnail || `${path}/thumbnail.jpg`;
        el("download").hidden = false;
        el("cover-download").hidden = false;
        el("export").disabled = false;
        setStatus("Nova versão pronta para baixar.");
      } else if (result.estado === "erro") {
        el("export").disabled = false;
        setStatus("Não foi possível exportar esta montagem. Confira os trechos e tente novamente.");
      } else {
        setStatus(result.estado === "editando" ? "Exportando nova versão…" : "Versão na fila…");
        timer = setTimeout(() => monitor(identifier, version), 2000);
      }
    } catch (error) {
      if (job?.id !== identifier || activeExport !== version) return;
      el("export").disabled = false;
      setStatus(error.message);
    }
  }

  el("export").onclick = async () => {
    if (!ready() || el("export").disabled) return;
    const identifier = job.id;
    if (cover !== null && !clips.some(clip => cover >= time(clip.start) && cover < time(clip.end))) {
      setStatus("O quadro da capa saiu da montagem. Escolha outro quadro.");
      return;
    }
    stopPreview();
    el("export").disabled = true;
    el("download").hidden = true;
    el("cover-download").hidden = true;
    setStatus("Enviando montagem…");
    try {
      const result = await api(`/api/video/${identifier}/montagens`, {
        method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(plan()),
      });
      if (job?.id !== identifier) return;
      activeExport = result.id;
      monitor(identifier, activeExport);
    } catch (error) {
      if (job?.id !== identifier) return;
      el("export").disabled = false;
      setStatus(error.message);
    }
  };
})();
