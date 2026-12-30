# Corte Pronto remoto

A imagem inicia o MCP autenticado em `PORT` e mantém o serviço de edição escutando apenas em loopback. O endpoint MCP é `/mcp`, com sessões de envio isoladas, sem credencial inserida pelo usuário. Em Render, a origem do serviço é obtida de `RENDER_EXTERNAL_URL`. Em outro provedor, configure `CORTE_STUDIO_ORIGIN` com a origem HTTPS. O endpoint `/healthz` só informa o estado do processo e se uma chave foi configurada. O servidor não entrega vídeos por URLs sem assinatura.

Configure `CORTE_MCP_TOKEN` pelo gerenciador de segredos do provedor. O Blueprint gera esse segredo no Render para assinar sessões e links temporários. A pessoa usuária não digita esse valor. Cada envio recebe uma autorização automática de 24 horas e fica visível apenas no painel que o iniciou.

O Blueprint gratuito serve para validar a conexão com um vídeo de teste. O disco efêmero não preserva uploads entre deploys ou reinicializações. Para produção, configure armazenamento persistente montado em `/data` e mantenha `CORTE_JOBS=/data/corte-pronto`. Valide autenticação, descoberta de ferramentas, abertura do painel no chat, upload e exportação antes de mudar o manifesto publicado ou transferir mídia do ambiente antigo.
