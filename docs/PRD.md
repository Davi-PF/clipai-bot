# PRD — CLIPAÍ Bot (`clipai-bot`)

## 1. Visão Geral

O **`clipai-bot`** é o bot oficial do Discord da equipe de desenvolvimento do projeto **CLIPAÍ** (complementando os repositórios `clipai-api` e `clipai-web`). Seu objetivo é centralizar o fluxo de criação e acompanhamento de tarefas diretamente no Discord, transformando canais de Fórum em um quadro Kanban automatizado (`#todos` → `#review` → `#done`) sem perda de contexto, anexos ou histórico de discussão.

- **Idioma da experiência no Discord:** Todas as mensagens, nomes/descrições de comandos, opções, feedbacks efêmeros e avisos publicados no Discord devem estar em **português do Brasil (PT-BR)**.
- **Idioma de engenharia:** Código-fonte, identificadores, comentários técnicos, commits e documentação de arquitetura em **inglês**; documentação de produto (este PRD) em **PT-BR**.

---

## 2. Escopo Travado

### 2.1 MVP (v1)

O MVP entrega o fluxo completo de criação de tarefas e movimentação Kanban automática entre fóruns:

1. **Slash Command `/task`:**
   - Disponível no servidor configurado (`GUILD_ID`) para criação rápida de tarefas no fórum `#todos`.
   - **Parâmetros:**
     - `titulo` *(obrigatório)*: Título do post/thread no fórum `#todos` (máx. 91 caracteres úteis para acomodar o prefixo `[000001] ` dentro do limite de 100 caracteres do Discord).
     - `descricao` *(obrigatório)*: Descrição detalhada da tarefa (corpo inicial do post).
     - `tag` *(obrigatório ou selecionável com autocomplete)*: Autocomplete dinâmico consultando as tags disponíveis configuradas no fórum `#todos`.
     - `anexo` *(opcional)*: Imagem/print ou arquivo enviado junto ao comando e anexado diretamente ao post inicial.
   - **Identificador Sequencial Automático (`[000001]`):**
     - Toda tarefa criada pelo `/task` recebe um código sequencial formatado com 6 dígitos no padrão `[000001] Título da task` (respeitando o limite total de 100 caracteres do Discord).
     - **Persistência stateless (sem banco de dados):** Na primeira criação após a inicialização do bot (compatível com hospedagens efêmeras como a Discloud), o bot varre threads **ativas** e **arquivadas** nos fóruns `#todos`, `#review` e `#done` buscando títulos que iniciam com `^\[(\d+)\]`, retomando a contagem a partir do maior número encontrado (ou `0` caso não existam tarefas numeradas).
   - **Resultado:** Cria a thread/post no fórum `#todos` com o prefixo sequencial e a tag selecionada, exibe a descrição (com atribuição de quem abriu a tarefa) e responde ao usuário em **PT-BR** de forma efêmera exibindo o código da task (ex.: `Task **[000001]** criada em #todos: <#thread>` com link direto).

2. **Migração Automática Estilo Kanban (`#todos` → `#review` → `#done`):**
   - Disparada pelo evento `on_thread_update` sempre que uma tag de transição (`review` ou `done`) for adicionada a uma thread elegível.
   - Preserva integralmente o post inicial, anexos, tags equivalentes e histórico de comentários, encerrando a thread de origem com rastreabilidade.

### 2.2 Pós-MVP (v1.1+)

Funcionalidades previstas para sprints futuras após a estabilização do MVP (não implementar na v1):

- **Botões interativos de status nas threads:** Ações rápidas (`Review`, `Recheck`, `Done`) anexadas às threads para transição sem precisar editar tags manualmente.
- **Comando `/pendentes`:** Listagem resumida de tarefas abertas em `#todos` e `#review` (com filtros opcionais por tag ou responsável).
- **Alertas de PR/CI do GitHub no `#logs`:** Recebimento/publicação de eventos de Pull Requests e pipelines de `clipai-api`, `clipai-web` e `clipai-bot`.
- **Monitoramento de saúde da `clipai-api`:** Checagem periódica do endpoint `/health` da `clipai-api` com notificação de indisponibilidade/recuperação no canal de logs.

---

## 3. Regras de Negócio — Migração entre Fóruns (Kanban)

### 3.1 Transições Permitidas

| Fórum de Origem | Tag Adicionada | Fórum de Destino | Comportamento |
| :--- | :--- | :--- | :--- |
| `#todos` (`FORUM_TODOS_ID`) | `review` | `#review` (`FORUM_REVIEW_ID`) | Migra a thread para `#review`. |
| `#todos` (`FORUM_TODOS_ID`) | `done` | `#done` (`FORUM_DONE_ID`) | Migra a thread diretamente para `#done`. |
| `#review` (`FORUM_REVIEW_ID`) | `done` | `#done` (`FORUM_DONE_ID`) | Migra a thread para `#done`. |

**Regras de guarda (quando NÃO migrar):**
- Threads cujo canal pai não seja `#todos` ou `#review` são ignoradas.
- Threads já localizadas no fórum de destino correspondente à tag adicionada são ignoradas (ex.: tag `review` adicionada em uma thread que já está em `#review`).
- Threads já arquivadas (`archived=True`) ou bloqueadas (`locked=True`) são ignoradas para evitar reprocessamento.
- Atualizações de thread que não alteraram `applied_tags` (ex.: mudança de título, arquivamento manual) são ignoradas.
- Se as tags `review` e `done` estiverem presentes simultaneamente na atualização, `done` tem precedência sobre `review` (destino final `#done`).
- A comparação dos nomes de tags de gatilho (`review`, `done`) deve ser **case-insensitive** (ex.: `Review`, `REVIEW`, `review`).

### 3.2 Preservação do Post Inicial

- O título da thread original (`thread.name`) é preservado literalmente na nova thread, incluindo seu prefixo sequencial `[000001]` quando presente, sem duplicar o identificador nem alocar um novo ID (respeitando o limite do Discord de 100 caracteres).
- A mensagem inicial (starter message, `id == thread.id`) é obtida antes da criação do novo post.
- Caso o post inicial não possua texto (ex.: apenas imagem/anexo), o bot utiliza um texto fallback claro em **PT-BR** (ou atribuição de autor) para garantir a criação válida do post no fórum de destino.
- O cabeçalho/conteúdo do novo post preserva o conteúdo original e registra a autoria original da tarefa quando recriado pelo bot.

### 3.3 Reupload de Anexos e Prints em Memória

- Links diretos de CDN do Discord expiram após um período e quebram caso sejam apenas copiados como URL.
- **Regra obrigatória:** Todos os anexos do post inicial e dos comentários devem ser baixados **em memória** (`io.BytesIO`) e reenviados como novos `discord.File` na thread de destino, preservando `filename` e flag `spoiler`.
- **Tratamento de limite de tamanho:** Caso um arquivo exceda o limite de upload do servidor no Discord (ou falhe no download), o bot não deve abortar a migração inteira; deve registrar o ocorrido e incluir uma nota em PT-BR indicando o nome do anexo que não pôde ser reenviado.

### 3.4 Mapeamento de Tags por Nome

- IDs de tags (`ForumTag.id`) são únicos por canal de Fórum; portanto, o mapeamento entre fóruns deve ser feito **pelo nome da tag (case-insensitive)**, comparando `tag.name.strip().casefold()`.
- Tags da thread original que possuem correspondente exato (por nome) no fórum de destino são aplicadas ao novo post.
- Tags usadas apenas como gatilho de transição (`review`, `done`) **não** precisam ser reaplicadas no destino caso sejam redundantes com o próprio fórum de destino (exceto se o fórum de destino possuir explicitamente essa tag configurada e ela fizer sentido no domínio; por padrão, tags de gatilho `review`/`done` são filtradas na transferência para evitar redundância e economizar slots).
- **Limite do Discord:** Um post de fórum aceita no máximo **5 tags** (`applied_tags[:5]`). O bot deve truncar com segurança para até 5 tags caso necessário.

### 3.5 Repostagem de Comentários via Webhook

- Todas as mensagens subsequentes da thread original (excluindo a starter message) são lidas em ordem cronológica (`history(oldest_first=True)`).
- Mensagens de sistema irrelevantes (ex.: notificações internas de fixação, alteração de título ou criação de thread) devem ser ignoradas para manter o histórico limpo.
- Cada comentário válido é repostado na nova thread utilizando um **Webhook** do canal de destino (`webhook.send(..., thread=new_thread)`), preservando:
  - `username`: Nome de exibição do autor original (`author.display_name`).
  - `avatar_url`: Avatar do autor original (`author.display_avatar.url`).
  - `content` e `files`: Conteúdo textual e anexos reenviados em memória.
  - `allowed_mentions=discord.AllowedMentions.none()`: Evita re-notificar usuários/cargos durante a migração histórica.
- Caso um comentário ultrapasse o limite de 2000 caracteres do Discord (raro, porém possível em mensagens com Nitro), o conteúdo deve ser dividido em partes seguras sem falhar a migração.
- **Reuso de Webhook:** O bot deve reutilizar um Webhook gerenciado por ele mesmo no fórum de destino (ou criar um se não existir) para não atingir o limite máximo de 15 webhooks por canal imposto pelo Discord.

### 3.6 Encerramento da Thread Original

Após a criação da nova thread e a conclusão da migração de comentários:
1. Enviar uma mensagem final de encerramento na thread original em **PT-BR**, informando para qual fórum a tarefa foi movida e incluindo o **link clicável** (`new_thread.jump_url`) para a nova thread.
2. Editar a thread original aplicando **arquivamento e bloqueio**: `archived=True, locked=True`.
3. A ordem é obrigatória: enviar o aviso **antes** de arquivar/bloquear, garantindo que usuários ainda possam acompanhar o redirecionamento sem continuar comentando na thread antiga.

### 3.7 Proteção Anti-Loop

- O bot deve manter uma trava em memória com os IDs das threads atualmente em migração para impedir que múltiplos eventos `on_thread_update` disparados em sequência ou concorrência (por exemplo, enquanto o bot edita/arquiva a thread original) iniciem migrações duplicadas.

---

## 4. Configuração no Discord Developer Portal e Permissões

### 4.1 Gateway Intents

| Intent | Obrigatória no MVP? | Justificativa |
| :--- | :---: | :--- |
| **Default Intents** (`guilds`, `guild_messages`, etc.) | Sim | Receber eventos `on_thread_update`, acessar canais de fórum, threads e histórico. |
| **Message Content Intent** *(Privileged)* | **Sim** | Ler o texto do post inicial e dos comentários das threads durante a migração entre fóruns. |
| **Server Members Intent** *(Privileged)* | Não (MVP) | Não necessária para o MVP; `author.display_name` e `display_avatar` vêm nos objetos de mensagem. |
| **Presence Intent** *(Privileged)* | Não | Não utilizada pelo bot. |

### 4.2 Escopos OAuth2 (URL de Convite)

- `bot`
- `applications.commands` (necessário para registrar e sincronizar o slash command `/task` e futuros comandos).

### 4.3 Permissões do Bot no Servidor / Canais de Fórum

| Permissão | Obrigatória | Motivo no `clipai-bot` |
| :--- | :---: | :--- |
| **View Channels** (`view_channel`) | Sim | Visualizar os fóruns `#todos`, `#review`, `#done` (e futuramente `#logs`). |
| **Send Messages** (`send_messages`) | Sim | Responder comandos e interagir nos canais configurados. |
| **Send Messages in Threads** (`send_messages_in_threads`) | Sim | Enviar a mensagem final de redirecionamento na thread original antes de bloqueá-la. |
| **Create Public Threads** (`create_public_threads`) | Sim | Criar novos posts nos fóruns `#todos`, `#review` e `#done`. |
| **Manage Threads** (`manage_threads`) | Sim | Arquivar e bloquear (`archived=True, locked=True`) a thread original após a migração, além de gerenciar tags se necessário. |
| **Manage Webhooks** (`manage_webhooks`) | Sim | Criar e reutilizar o Webhook nos fóruns de destino para repostar comentários com nome e avatar originais. |
| **Attach Files** (`attach_files`) | Sim | Reenviar imagens, prints e anexos em memória para os novos posts e comentários. |
| **Embed Links** (`embed_links`) | Sim | Exibir links e embeds informativos nas respostas de comandos e futuros alertas. |
| **Read Message History** (`read_message_history`) | Sim | Ler o post inicial e toda a linha do tempo de comentários da thread original na migração. |

---

## 5. Requisitos Não Funcionais

- **Qualidade de Código e CI:** Lint e formatação com `Ruff`, cobertura de testes automatizados com `pytest` + `pytest-asyncio` + `pytest-cov`, e análise contínua no **SonarCloud** (`coverage.xml`).
- **Complexidade Cognitiva:** Funções curtas, desacopladas da API do Discord sempre que possível (serviços/helpers testáveis unitariamente) e com baixa complexidade cognitiva para aprovação no Quality Gate do SonarCloud.
- **Confiabilidade e Segurança:** Segredos e tokens validados via `pydantic-settings` (`SecretStr`), nunca versionados no Git (`.env` ignorado).
- **Portabilidade de Deploy:** Preparado para execução contínua como worker em plataformas como Discloud e Railway sem dependência de banco de dados externo ou estado local persistente em disco (usando os próprios fóruns do Discord como fonte de verdade).
