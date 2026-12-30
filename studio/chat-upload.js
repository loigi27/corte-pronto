(() => {
  const form = document.getElementById("chat-upload-form");
  const input = document.getElementById("chat-file");
  const button = document.getElementById("chat-upload-send");
  const progress = document.getElementById("chat-upload-progress");
  const status = document.getElementById("chat-upload-status");
  const downloads = document.getElementById("chat-downloads");
  const chunkSize = 512 * 1024;
  let previous;
  let poll;
  document.addEventListener("corte-host-ready", () => { button.disabled = false; });

  async function watch(identifier) {
    const phases = {"na-fila": "Aguardando edição…", analisando: "Analisando cenas…",
      editando: "Editando e exportando…", erro: "O serviço não conseguiu editar este vídeo."};
    try {
      const job = await corteTool("status_envio", {id: identifier});
      if (previous?.id !== identifier) return;
      if (job.edicao === "concluido" && job.revisao) {
        status.textContent = "Edição concluída.";
        openChatReview(job.revisao);
      } else {
        status.textContent = phases[job.edicao] || phases["na-fila"];
        if (job.edicao !== "erro") poll = setTimeout(() => watch(identifier), 4000);
      }
    } catch (error) {
      if (previous?.id === identifier) status.textContent = error.message;
    }
  }

  async function encode(piece) {
    const bytes = new Uint8Array(await piece.arrayBuffer());
    if (bytes.toBase64) return bytes.toBase64();
    let binary = "";
    for (let index = 0; index < bytes.length; index += 8192) {
      binary += String.fromCharCode(...bytes.subarray(index, index + 8192));
    }
    return btoa(binary);
  }

  form.addEventListener("submit", async event => {
    event.preventDefault();
    const file = input.files[0];
    if (!file || !file.size || file.size > 5_000_000_000) {
      status.textContent = "Escolha um vídeo de até 5 GB.";
      return;
    }
    button.disabled = true;
    input.disabled = true;
    downloads.hidden = true;
    progress.hidden = false;
    progress.value = 0;
    clearTimeout(poll);
    try {
      const key = JSON.stringify([file.name, file.size, file.lastModified]);
      if (previous?.key !== key) {
        const started = await corteTool("iniciar_envio", {nome: file.name, tamanho: file.size});
        previous = {key, id: started.id};
      }
      const id = previous.id;
      let job = await corteTool("status_envio", {id});
      while (job.recebido < file.size) {
        const position = job.recebido;
        const data = await encode(file.slice(position, position + chunkSize));
        job = await corteTool("enviar_parte", {id, posicao: position, dados: data});
        if (job.recebido <= position) throw Error("A transferência ficou sem progresso.");
        progress.value = job.recebido / file.size;
        status.textContent = `Enviando… ${Math.floor(progress.value * 100)}%`;
      }
      progress.value = 1;
      await watch(id);
    } catch (error) {
      status.textContent = `${error.message} Tente novamente com o mesmo arquivo para retomar.`;
    } finally {
      button.disabled = false;
      input.disabled = false;
    }
  });
})();
