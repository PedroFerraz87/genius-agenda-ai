# Genius Agenda AI

Assistente pessoal no WhatsApp que gerencia o Google Agenda por linguagem natural, resume a
agenda, detecta conflitos e envia lembretes automáticos com briefing e card visual. Desenvolvido
como projeto pessoal, para praticar agentes de IA com integrações reais.

Tudo é real: as operações acontecem no Google Agenda, as mensagens chegam no WhatsApp e o
assistente só confirma uma ação depois do retorno da API. Nada é simulado.

```text
Você:    Marca uma reunião com o Yuri amanhã à tarde
Genius:  Que horas seria a reunião com o Yuri amanhã?
Você:    às 14h
Genius:  Reunião com o Yuri marcada para ter, 11/11, 14:00–15:00. Lembretes: 1 dia, 1 hora e 15 minutos antes.
Você:    Muda essa reunião para 16h
Genius:  Às 16h você já tem "Dentista — 11/11 16:00–17:00". Posso sugerir: 1) ter 11/11 17:00–18:00
         2) ter 11/11 18:00–19:00. Quer uma dessas, outro horário ou marcar mesmo assim?
```

## Sumário

- [O que ele faz](#o-que-ele-faz)
- [Arquitetura](#arquitetura)
- [Instalação](#instalação)
- [Configuração](#configuração)
- [Execução](#execução)
- [Como usar](#como-usar)
- [Lembretes](#lembretes)
- [Testes](#testes)
- [Cenários de teste](#cenários-de-teste)
- [Segurança e privacidade](#segurança-e-privacidade)
- [Decisões técnicas](#decisões-técnicas)
- [Limitações conhecidas](#limitações-conhecidas)
- [Melhorias futuras](#melhorias-futuras)

## O que ele faz

| Módulo | O que tem |
|---|---|
| 1. Google Agenda | Criar (título, data, hora, duração, descrição, local, participantes por e-mail), consultar por dia/semana/mês, alterar, excluir com confirmação, conflitos com sugestão de horários livres, fuso da própria agenda |
| 2. Agente de IA | Function calling direto (Groq, API compatível com OpenAI), datas relativas resolvidas com o calendário no prompt e reforçadas antes de cada pergunta (o histórico recente, de até 6 h, não enviesa o "hoje"), pergunta quando falta informação, responde só com o retorno real das ferramentas |
| 3. WhatsApp | Recebe e responde por texto; ponte WhatsApp Web (gratuita, padrão) ou Meta Cloud API (opcional); falhas viram mensagens honestas |
| 4. Lembretes | 24 h, 1 h e 15 min antes (configuráveis pelo chat), persistidos em banco, worker independente da conversa, cancelamento/reagendamento ao mudar ou excluir, reconciliação com mudanças feitas direto no Google, sem duplicidade |
| 5. Inteligência visual | Classifica o compromisso, gera briefing curto por IA, monta card 1080×1080 (ilustração por IA + texto por template Pillow), envia pelo WhatsApp com fallback para texto |
| 6. Arquitetura | Agente, serviços e integrações separados; logs sem conteúdo de mensagens; retentativas com backoff; idempotência; segredos fora do Git; 77 testes automatizados |

Além do básico (criar, consultar, alterar e excluir pelo WhatsApp, com lembretes confiáveis), tem
resumos da semana e do mês, detecção de conflitos com sugestão de horários e briefings com cards
visuais gerados por IA.

## Arquitetura

```mermaid
flowchart LR
    U["Usuário<br/>WhatsApp, conversa 'Você'"] <--> B["bridge/index.js<br/>Baileys (WhatsApp Web)"]
    B -- "POST /bridge/message" --> API["FastAPI<br/>app/main.py"]
    API --> MH["message_handler<br/>sim/não de exclusões"]
    MH --> AG["Agente<br/>Groq · function calling"]
    AG --> T["Ferramentas<br/>app/agent/tools.py"]
    T --> GC["Google Calendar API"]
    T --> DB[("SQLite<br/>lembretes · histórico<br/>pendências · idempotência")]
    T --> V["Visual<br/>briefing + card Pillow"]
    W["Worker de lembretes<br/>a cada 30 s · reconcilia a cada 5 min"] --> DB
    W --> GC
    W --> V
    V --> IMG["Pollinations.ai<br/>ilustração de fundo"]
    W -- "POST /send" --> B
    V -- "POST /send" --> B
```

Fluxo de uma mensagem:

1. A ponte recebe a mensagem da conversa "Você" e chama `POST /bridge/message` com um segredo compartilhado.
2. O servidor registra o id da mensagem (idempotência). Se já foi processada, ignora.
3. Se há uma exclusão aguardando confirmação, "sim" ou "não" é resolvido em código, sem IA.
4. Senão, o agente recebe o histórico curto e a mensagem, chama ferramentas (listar, criar, alterar, pedir exclusão, horários livres, briefing, lembretes) e produz a resposta.
5. Cada ferramenta fala com o Google e grava no banco o que precisa persistir (lembretes, pendências).
6. A resposta volta pela ponte para a mesma conversa.

Fluxo de um lembrete:

1. Ao criar ou mover um evento, o serviço grava um lembrete por intervalo, com chave única `(evento, horário, intervalo)`.
2. O worker, a cada 30 s, pega os lembretes vencidos e marca cada um como `sending` de forma atômica.
3. Antes de enviar, relê o evento no Google: se foi excluído, cancela; se mudou de horário, cancela e reagenda; se já começou, descarta.
4. O primeiro alerta de cada evento vai com briefing e card; os demais vão em texto. Se a imagem falhar, vai o texto.
5. Falha no envio: nova tentativa em 1, 2 e 3 minutos; depois marca `failed`. Na partida, o que ficou em `sending` por queda volta para a fila.
6. A cada 5 min, a reconciliação lista a agenda (30 dias) e agenda, cancela ou reagenda lembretes de eventos criados, excluídos ou movidos direto no Google.

### Estrutura

```text
app/
  main.py                   # FastAPI, /health e início do worker
  config.py                 # variáveis de ambiente (pydantic-settings)
  bridge_webhook.py         # entrada da ponte WhatsApp Web
  webhook.py                # entrada da Meta Cloud API (GET verificação, POST assinado)
  agent/
    agent.py                # prompt com datas e ciclo IA ↔ ferramentas
    tools.py                # ferramentas e regras de segurança em código
  services/
    message_handler.py      # orquestra confirmação, agente e erros
    conversation_service.py # histórico curto e ações pendentes
    reminder_service.py     # agendamento, cancelamento e textos dos lembretes
    idempotency.py          # cada mensagem processada uma vez
  integrations/
    google_calendar.py      # OAuth e operações de eventos
    llm.py                  # chat com ferramentas (Groq / OpenAI-compatível)
    bridge_whatsapp.py      # envio pela ponte
    whatsapp.py             # envio pela Meta Cloud API
    whatsapp_provider.py    # escolhe o provedor pelo .env
    image_gen.py            # ilustração de fundo (Pollinations)
  visual/
    briefing.py             # classificação e briefing (IA com fallback)
    card.py                 # card 1080×1080 em Pillow
    themes.py               # cores e prompt de cada tipo
    service.py              # briefing + card + envio com degradação
  workers/reminder_worker.py
  db/models.py, db/session.py
bridge/index.js             # ponte WhatsApp Web (Node + Baileys)
scripts/                    # autorizar_google, testar_google, atualizar_webhook
tests/                      # 77 testes com fakes do Google, da IA e do WhatsApp
docs/roteiro-video.md       # roteiro da demonstração
iniciar.bat                 # sobe servidor e ponte em janelas (primeira vez / QR)
iniciar-oculto.vbs          # sobe os dois sem janelas (via scripts/supervisor.ps1)
instalar-inicio-automatico.bat  # faz subir sozinho ao entrar no Windows
parar.bat                   # encerra tudo
deploy/                     # preparar-ubuntu.sh, instalar.sh e serviços systemd (servidor Linux)
```

## Instalação

Pré-requisitos: Python 3.11+, Node.js 22+ (testado com Python 3.11 e 3.12 e Node 22, no Windows 11
e no Ubuntu 24.04), uma conta Google e um
WhatsApp no celular. Nenhum serviço pago é necessário.

```bash
git clone https://github.com/PedroFerraz87/genius-agenda-ai.git
cd genius-agenda-ai

python -m venv .venv
.venv\Scripts\activate          # Windows   (Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt

cd bridge && npm install && cd ..

copy .env.example .env          # Linux/macOS: cp .env.example .env
```

## Configuração

Todas as variáveis estão em [`.env.example`](.env.example), com comentários. As obrigatórias:

| Variável | O que é |
|---|---|
| `GOOGLE_CALENDAR_ID` | ID da agenda de teste (ou `primary`) |
| `GROQ_API_KEY` | Chave da IA (plano gratuito) |
| `BRIDGE_SECRET` | Segredo entre a ponte e o servidor |
| `WHATSAPP_PROVIDER` | `bridge` (padrão) ou `meta` |

### 1. Google Agenda

1. No [Google Cloud Console](https://console.cloud.google.com/), crie um projeto e ative a **Google Calendar API**.
2. Em **Tela de consentimento OAuth**, escolha tipo *Externo* e adicione o seu e-mail como usuário de teste.
3. Em **Credenciais**, crie um *ID do cliente OAuth* do tipo **App para computador** e baixe o JSON como `credentials.json` na raiz do projeto (já está no `.gitignore`).
4. No Google Agenda, crie uma agenda de teste (ex.: "Genius Teste"). Em *Configurações da agenda → Integrar agenda*, copie o **ID da agenda** para `GOOGLE_CALENDAR_ID`. Assim o assistente nunca toca a sua agenda principal.
5. Autorize uma vez (abre o navegador e gera `token.json`, também fora do Git):

   ```bash
   python -m scripts.autorizar_google            # navegador padrão
   python -m scripts.autorizar_google --anonimo  # janela anônima, para escolher a conta
   ```

6. Opcional, para conferir a integração de ponta a ponta (cria, lista, move e exclui um evento real):

   ```bash
   python -m scripts.testar_google
   ```

O escopo pedido é só `calendar.events`: o app vê e edita eventos, nada além disso.

### 2. IA (Groq)

Crie uma chave gratuita em [console.groq.com/keys](https://console.groq.com/keys) e coloque em
`GROQ_API_KEY`. O modelo padrão é `openai/gpt-oss-120b`. Qualquer API compatível com OpenAI
funciona trocando `LLM_BASE_URL` e `LLM_MODEL`.

### 3. WhatsApp pela ponte (padrão, gratuito)

A ponte conecta ao seu WhatsApp como um "aparelho conectado" (igual ao WhatsApp Web) e escuta
somente a conversa **"Você"** (mensagens para si mesmo). As respostas do assistente aparecem na
mesma conversa, com o prefixo 🤖.

1. Gere um segredo e coloque em `BRIDGE_SECRET`:

   ```bash
   python -c "import secrets; print(secrets.token_urlsafe(24))"
   ```

2. Na primeira execução, a janela da ponte mostra um QR code. No celular: **WhatsApp → Configurações → Aparelhos conectados → Conectar aparelho** e escaneie. A sessão fica salva em `bridge/auth/` (fora do Git).

### 4. WhatsApp pela Meta Cloud API (opcional)

O caminho oficial está implementado (webhook verificado e assinado, envio de texto, imagem e
template) e é escolhido com `WHATSAPP_PROVIDER=meta`. Preencha as variáveis `WHATSAPP_*` com os
dados do app na Meta, exponha o servidor (ex.: `cloudflared tunnel --url http://localhost:8000`) e
aponte o webhook com `python -m scripts.atualizar_webhook`. Veja as limitações abaixo: a conta
precisa de verificação de empresa para funcionar além do número de teste, por isso o padrão é a
ponte.

## Execução

No Windows, dê dois cliques em `iniciar.bat` na primeira vez (é onde o QR aparece). Ele abre duas janelas que precisam ficar abertas:

- **Genius - servidor**: API, agente, lembretes (log em `logs/server.log`).
- **Genius - WhatsApp**: a ponte. Na primeira vez pede o QR; depois reconecta sozinha.

Manualmente, em dois terminais:

```bash
# terminal 1
.venv\Scripts\python -m uvicorn app.main:app --port 8000

# terminal 2
cd bridge && node index.js
```

`GET http://localhost:8000/health` responde `{"status": "ok"}` quando o servidor está de pé.

### Rodar sem janelas e 24/7 (Windows)

Para o assistente subir sozinho ao entrar no Windows, sem nenhuma janela aberta, e se reerguer
se cair, dê dois cliques em `instalar-inicio-automatico.bat` uma única vez. Ele:

- cria um atalho na pasta *Inicializar* do seu usuário (não precisa de administrador);
- inicia agora o `scripts/supervisor.ps1`, que mantém servidor e ponte rodando escondidos e
  reinicia o que cair (log em `logs/supervisor.log`).

Comandos do dia a dia:

| Ação | Como |
|---|---|
| Subir sem janelas agora | dois cliques em `iniciar-oculto.vbs` |
| Parar tudo | dois cliques em `parar.bat` |
| Ver o que está acontecendo | `logs/server.log`, `logs/bridge.log`, `logs/supervisor.log` |
| Escanear o QR de novo (sessão encerrada no celular) | `parar.bat`, depois `iniciar.bat` uma vez, depois `iniciar-oculto.vbs` |

O PC precisa ficar ligado e conectado. Na tomada, desative a suspensão em *Configurações →
Sistema → Energia* (ou `powercfg /change standby-timeout-ac 0`) e, em notebook, configure
"fechar a tampa" para não suspender.

### Rodar em servidor Linux (systemd)

Para não depender do PC ligado, o projeto roda em qualquer servidor Linux pequeno (1 GB de RAM
basta), por exemplo uma instância *Always Free* da Oracle Cloud com Ubuntu 24.04. Nenhuma porta
de entrada precisa ser aberta além do SSH: a ponte só faz conexões de saída e o servidor escuta
em `127.0.0.1`.

```bash
sudo apt update && sudo apt install -y git
git clone https://github.com/PedroFerraz87/genius-agenda-ai.git && cd genius-agenda-ai
bash deploy/preparar-ubuntu.sh   # python3-venv, fonte dos cards, Node.js 22 e swap se precisar
bash deploy/instalar.sh          # venv, dependências e dois serviços systemd (não inicia nada)
```

Depois, nesta ordem:

1. Copie `.env`, `credentials.json` e `token.json` para a raiz do projeto (ex.: `scp`), com
   `chmod 600`. No `.env`, use `APP_URL=http://127.0.0.1:8000`.
2. Pareie o WhatsApp uma vez: `cd bridge && node index.js`, escaneie o QR que aparece no
   terminal, espere `[conectado]` e encerre com Ctrl+C.
3. Inicie: `sudo systemctl start genius-server genius-bridge`.

| Ação | Como |
|---|---|
| Ver o que está acontecendo | `journalctl -u genius-server -u genius-bridge -f` |
| Parar / iniciar | `sudo systemctl stop\|start genius-server genius-bridge` |
| Atualizar o código | `git pull && bash deploy/instalar.sh && sudo systemctl restart genius-server genius-bridge` |
| Parear de novo | pare a ponte, apague `bridge/auth/`, repita o passo 2 |

Os serviços reiniciam sozinhos se caírem e sobem no boot. A instalação, os 77 testes, o servidor e
a geração de cards foram validados em Ubuntu 24.04. Dois cuidados:

- **Um assistente ativo por vez.** Pare a instância do PC antes de iniciar a do servidor (e não
  copie `bridge/auth/` entre máquinas): duas ativas respondem em dobro, duplicam lembretes e
  corrompem a sessão do WhatsApp.
- **Token do Google.** Num servidor sem navegador, publique o app OAuth (*Tela de consentimento →
  Publicar app*) e autorize de novo no PC antes de copiar o `token.json`; em modo de teste ele
  expira a cada 7 dias.

## Como usar

Na conversa "Você" do WhatsApp:

| Você diz | O que acontece |
|---|---|
| "Marca uma reunião com o Yuri amanhã às 14h" | Cria o evento (60 min por padrão) e agenda os lembretes |
| "Marca uma reunião amanhã à tarde" | Pergunta o horário exato; não inventa |
| "Muda essa reunião para sexta às 10h" | Localiza o evento, verifica conflito, move mantendo a duração |
| "Cancela meu compromisso com o fornecedor" | Localiza; se houver mais de um, pergunta qual; pede "sim" antes de excluir |
| "O que eu tenho de importante nesta semana?" | Lista por dia e destaca reuniões, entrevistas, viagens e prazos |
| "O que tenho no mês?" | Resumo do mês agrupado por dia |
| "Quando tenho horário livre quinta?" | Sugere até 3 janelas livres (8h às 20h) |
| "Me prepara para a reunião que começa em 30 minutos" | Classifica, gera o briefing e envia um card visual |
| "Me avise 2 horas e 30 minutos antes" | Troca os intervalos de lembrete e reagenda os pendentes |
| "Com quanto tempo você me avisa?" | Mostra os intervalos atuais |

Participantes entram no evento só quando você informa e-mails; nomes vão no título ou na
descrição. Pedidos fora do tema recebem uma resposta curta dizendo que o assistente cuida só da
agenda.

## Lembretes

- Intervalos padrão: 24 h, 1 h e 15 min antes (`DEFAULT_REMINDER_OFFSETS`), alteráveis pelo chat.
- Rodam sem o usuário mandar mensagem: o worker vive dentro do servidor e consulta o banco a cada 30 s.
- Mudou o horário: os alertas antigos são cancelados e novos criados. Excluiu: cancelados.
- Mudanças feitas direto no Google Agenda (sem passar pelo chat) entram pela reconciliação a cada 5 min.
- Nunca avisa no horário antigo: antes de cada envio o evento é relido no Google.
- Sem duplicidade: chave única no banco e marcação atômica de `pending → sending → sent`.
- O horário respeita o fuso configurado na própria agenda do Google.
- PC desligado na hora do alerta: ao religar, o alerta sai se o evento ainda não começou; senão é descartado.

## Testes

```bash
.venv\Scripts\python -m pytest -q      # 77 testes, ~40 s
.venv\Scripts\python -m ruff check .   # análise estática
```

Os testes usam fakes do Google, da IA e do WhatsApp, um banco SQLite separado
(`test_genius_agenda.db`) e nunca chamam a API de imagens. Cobrem a integração com o Google
(incluindo paginação, eventos de dia inteiro e erros HTTP), as regras das ferramentas, o fluxo de
confirmação, o webhook da Meta (assinatura e verificação), a ponte, os lembretes (envio, retentativa,
reconciliação, PC desligado) e o módulo visual (fallbacks de IA, imagem e envio).

## Cenários de teste

| Cenário | Como o sistema se comporta | Onde está garantido |
|---|---|---|
| "Marca uma reunião amanhã à tarde." | `create_event` só aceita início com hora; a IA pergunta o horário | Contrato da ferramenta (`tools.py`) e regra 1 do prompt; validado ao vivo |
| Duas reuniões com o mesmo cliente | Alterar e excluir exigem o id vindo de `list_events`; com mais de um candidato a IA lista e pergunta | Regra 2 do prompt; `test_mover_mantem_duracao_e_lista_antes` |
| Um evento é excluído | Exclusão só após "sim"; os lembretes pendentes são cancelados na mesma transação | `test_excluir_so_acontece_depois_do_sim`, `test_excluir_pelo_chat_cancela_lembretes`, `test_evento_excluido_no_google_nao_gera_alerta` |
| A API do Google falha | Erros HTTP e de rede viram `CalendarError` com mensagem amigável; o usuário recebe "não consegui" em vez de uma confirmação falsa | `test_erro_do_google_vira_calendar_error_com_mensagem_amigavel`, `message_handler.answer` |
| O mesmo webhook chega duas vezes | Id da mensagem registrado antes de processar; o evento recebe um id derivado do id da mensagem, então o Google devolve 409 em vez de duplicar | `test_webhook_repetido_responde_uma_vez_so`, `test_ponte_nao_processa_a_mesma_mensagem_duas_vezes`, `test_cria_evento_e_usa_wamid_para_nao_duplicar`, `test_criar_repetido_devolve_evento_existente_sem_duplicar` |
| O usuário pede a agenda do mês | O prompt traz os limites do mês; `list_events` pagina e expande recorrentes; a resposta é agrupada por dia | Regra 8 do prompt; `test_listar_pagina_ignora_cancelados_e_entende_dia_inteiro` |
| Um evento muda de horário | Lembretes antigos cancelados e novos criados; antes de enviar, o evento é relido | `test_mover_evento_cancela_antigos_e_cria_novos`, `test_relê_o_google_antes_de_enviar_e_nao_avisa_horario_antigo`, `test_reconciliacao_cancela_excluido_e_remarca_movido` |
| A geração da imagem falha | Card com gradiente; se nem o card sair, vai só o texto; o lembrete é marcado como enviado | `test_imagem_falhando_nao_impede_o_lembrete`, `test_envio_cai_para_texto_quando_imagem_falha` |

## Segurança e privacidade

- Segredos ficam no `.env`, `credentials.json`, `token.json` e `bridge/auth/`, todos no `.gitignore`. O repositório foi varrido antes de cada push.
- Permissão mínima no Google: escopo `calendar.events`, numa agenda de teste separada.
- A ponte escuta apenas em `127.0.0.1` e exige o `BRIDGE_SECRET` em cada chamada (comparação em tempo constante). O webhook da Meta valida a assinatura HMAC e o token de verificação, e só atende o número em `WHATSAPP_ALLOWED_NUMBER`.
- Logs não registram o conteúdo das mensagens, só ids, tipos e tamanhos.
- Para a geração de imagem é enviado apenas o prompt do tema (ex.: "mesa de reunião, tons azuis"), nunca título, participantes ou descrição do evento. Os dados do evento vão só para a IA de texto, para montar o briefing.
- Exclusões exigem confirmação explícita e a pendência expira em 10 minutos.

## Decisões técnicas

- **Python + FastAPI + SQLAlchemy + SQLite.** Stack enxuta, fácil de reproduzir e sem serviços externos. `DATABASE_URL` permite trocar para Postgres sem mudar código.
- **Function calling direto, sem LangChain.** O ciclo IA ↔ ferramentas tem 40 linhas (`agent.py`). As regras críticas (não inventar hora, confirmar exclusão, avisar conflito) vivem em código, não no prompt, e a camada de serviços não depende da IA.
- **Groq em vez de Gemini.** A ideia era não depender de nenhum serviço pago; o Gemini recusou a cota gratuita nesta conta e o Groq oferece plano gratuito sem cartão com API compatível com OpenAI. Qualquer provedor compatível serve.
- **Ponte WhatsApp Web em vez da Meta Cloud API.** A API oficial exige verificação de empresa para enviar a números reais e o sandbox do Twilio exigia conta paga. A ponte usa o número do próprio usuário, não custa nada e não tem janela de 24 h. O caminho da Meta ficou implementado e testado por unidade.
- **Worker em thread dentro do servidor.** Simples de rodar com um clique; o estado está todo no banco, então mover para um processo separado é trocar o ponto de entrada.
- **Card por template.** A ilustração é gerada por IA, mas título, data, hora e local são desenhados pelo Pillow: os dados críticos nunca dependem do modelo de imagem acertar o texto.

## Limitações conhecidas

- **Precisa de uma máquina sempre ligada.** No PC, ele precisa ficar ligado e conectado (no modo oculto não há janelas, mas o supervisor precisa estar rodando); a alternativa é um servidor Linux (seção acima). Alertas perdidos com a máquina desligada saem ao religar, se o evento ainda não começou.
- **Ponte não oficial.** Usa a biblioteca Baileys (protocolo do WhatsApp Web), no próprio número do usuário e só na conversa "Você". Não é a API oficial e o WhatsApp pode encerrar a sessão; basta apagar `bridge/auth/` e escanear de novo.
- **Caminho da Meta não validado de ponta a ponta.** A conta não passou pela verificação de empresa, então o envio a números reais pela Cloud API não pôde ser testado em produção.
- **Usuário único.** Um WhatsApp, uma agenda.
- **Evento criado direto no Google com pouca antecedência.** A reconciliação roda a cada 5 min; um evento criado no Google para dali a 10 min não recebe o alerta de 15 min (o horário já passou).
- **OAuth em modo de teste.** Enquanto o app não for publicado no Google, o `token.json` expira a cada 7 dias; rode `python -m scripts.autorizar_google` de novo.
- **Dependência de serviços gratuitos.** O Groq tem limites de taxa e o Pollinations pode estar lento; em ambos os casos o sistema degrada (resposta de "tente de novo" ou card com gradiente), mas não some.
- **Só texto.** Áudio, imagem e documentos recebem um aviso de que ainda não são entendidos.
- **Confirmação por palavras.** "sim"/"não" são reconhecidos por uma lista de variações; respostas muito criativas podem não ser entendidas como confirmação (nesse caso nada é excluído).
- **Eventos recorrentes.** São listados como ocorrências; alterar ou excluir age só na ocorrência escolhida.

## Melhorias futuras

- Postgres no lugar do SQLite e worker de lembretes em processo próprio.
- Meta Cloud API em produção após a verificação de empresa, com templates para a janela de 24 h.
- Notificações push do Google Calendar (watch) no lugar da reconciliação por polling.
- Vários usuários, cada um com sua agenda e seus intervalos.
- Transcrição de áudios recebidos.
- Publicar o app OAuth para o token não expirar.
- Mais tipos de compromisso e temas de card; escolha de estilo pelo usuário.
