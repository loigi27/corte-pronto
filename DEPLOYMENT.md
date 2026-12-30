# Corte Pronto remoto

A imagem inicia o MCP autenticado em `PORT` e mantém o serviço de edição escutando apenas em loopback. O endpoint MCP é `/mcp`, com autenticação Bearer. Em Render, a origem do serviço é obtida de `RENDER_EXTERNAL_URL`. Em outro provedor, configure `CORTE_STUDIO_ORIGIN` com a origem HTTPS. O endpoint `/healthz` só informa o estado do processo e se uma chave foi configurada. O servidor não entrega vídeos por URLs sem assinatura.

Configure `CORTE_MCP_TOKEN` pelo gerenciador de segredos do provedor e use a mesma chave na conexão privada do aplicativo. O Blueprint gratuito gera uma chave no Render. A chave não faz parte do repositório ou do pacote do plugin.

O Blueprint gratuito serve para validar a conexão com um vídeo de teste. O disco efêmero não preserva uploads entre deploys ou reinicializações. Para produção, configure armazenamento persistente montado em `/data` e mantenha `CORTE_JOBS=/data/corte-pronto`. Valide autenticação, descoberta de ferramentas, abertura do painel no chat, upload e exportação antes de mudar o manifesto publicado ou transferir mídia do ambiente antigo.
