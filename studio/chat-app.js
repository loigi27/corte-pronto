const pending = new Map();
let nextRequest = 0;
const panel = document.querySelector("main");
const info = document.querySelector("#chat-status");
const host = window.parent;
let result;

function send(request) {
  host.postMessage({jsonrpc: "2.0", ...request}, "*");
}
function call(method, params) {
  const id = ++nextRequest;
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(Error("O host do chat não respondeu."));
    }, 10000);
    pending.set(id, {
      resolve: value => { clearTimeout(timeout); resolve(value); },
      reject: error => { clearTimeout(timeout); reject(error); },
    });
    send({id, method, params});
  });
}
async function corteTool(name, args) {
  const result = await call("tools/call", {name, arguments: args});
  if (result?.isError || !result?.structuredContent) {
    throw Error(result?.content?.[0]?.text || "O Corte Pronto não conseguiu concluir esta etapa.");
  }
  return result.structuredContent;
}

function openChatReview(review) {
  info.hidden = true;
  const downloads = document.getElementById("chat-downloads");
  if (review.downloads) {
    for (const key of ["video", "thumbnail", "title"]) {
      document.getElementById(`chat-download-${key}`).href = review.downloads[key];
    }
    downloads.hidden = false;
  } else downloads.hidden = true;
  showCorteReview(review, async text => {
    const response = await call("ui/message", {role: "user", content: [{type: "text", text}]});
    if (response?.isError) throw Error("O chat recusou a mensagem.");
  });
}

async function api(path, options = {}) {
  const route = /^\/api\/video\/([0-9a-f]{32})\/montagens(?:\/([0-9a-f]{32}))?$/.exec(path);
  if (!route) throw Error("Solicitação do editor inválida.");
  const [, id, version] = route;
  return version
    ? corteTool("status_montagem", {id, versao: version})
    : corteTool("exportar_montagem", {id, plano: JSON.parse(options.body)});
}

window.addEventListener("message", event => {
  if (event.source !== host || event.data?.jsonrpc !== "2.0") return;
  const message = event.data;
  if (pending.has(message.id)) {
    const request = pending.get(message.id);
    pending.delete(message.id);
    if (message.error) request.reject(Error(message.error.message));
    else request.resolve(message.result);
  }
  if (message.method === "ui/notifications/tool-result") {
    result = message.params?.structuredContent;
    if (result?.video && result?.thumbnail) {
      openChatReview(result);
    } else info.textContent = message.params?.content?.[0]?.text || "Abra uma edição concluída para revisar.";
  }
});
call("ui/initialize", {
  protocolVersion: "2026-01-26",
  appInfo: {name: "Corte Pronto", version: "0.5.0"},
  appCapabilities: {},
}).then(() => {
  send({method: "ui/notifications/initialized"});
  document.dispatchEvent(new Event("corte-host-ready"));
  new ResizeObserver(() => send({method: "ui/notifications/size-changed",
    params: {height: Math.ceil(panel.getBoundingClientRect().height + 24)}})).observe(panel);
}).catch(() => { info.textContent = "O editor precisa de um chat com suporte a MCP Apps."; });
