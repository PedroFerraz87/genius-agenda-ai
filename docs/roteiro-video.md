# Roteiro do vídeo de demonstração (3 a 4 minutos)

Grave a tela do PC com o WhatsApp Web (ou o celular) e o Google Agenda lado a lado.
Antes de gravar, rode `iniciar.bat`, confirme as duas janelas abertas e deixe a agenda
**Genius Teste** com 2 ou 3 eventos na semana.

| Tempo | O que mostrar | O que falar |
|------:|---------------|-------------|
| 0:00 | README aberto no diagrama de arquitetura | "Genius Agenda AI: assistente no WhatsApp integrado ao Google Agenda. Python + FastAPI, agente com function calling, lembretes persistentes e ponte WhatsApp Web." |
| 0:20 | Janelas **Genius - servidor** e **Genius - WhatsApp** | "Dois processos: o servidor (IA, agenda, lembretes) e a ponte com o WhatsApp. Tudo gratuito." |
| 0:35 | WhatsApp, conversa **Você**: `O que eu tenho de importante nesta semana?` | "Ele consulta a agenda real e resume por dia." Mostrar a mesma lista no Google Agenda. |
| 1:00 | `Marca uma reunião com o Yuri amanhã à tarde` → ele pergunta a hora → `às 14h` | "Sem hora exata ele pergunta, não inventa." Mostrar o evento aparecendo no Google Agenda. |
| 1:30 | `Muda essa reunião para 16h` (deixe um evento às 16h para gerar conflito) | "Detecta conflito e sugere horários livres." Escolher uma sugestão e mostrar a mudança no Google. |
| 2:00 | `Me prepara para a reunião com o Yuri` | "Classifica o compromisso, gera um briefing e envia um card visual. Se a imagem falhar, vai só o texto." |
| 2:30 | `Cancela a reunião com o Yuri` → pergunta → `sim` | "Exclusão só depois do sim. Os lembretes pendentes são cancelados junto." Mostrar o evento sumindo do Google. |
| 2:55 | Janela do servidor com `Lembrete enviado` e a mensagem ⏰ no WhatsApp | "Lembretes rodam sozinhos, mesmo sem conversa. Antes de enviar, ele relê o evento: se mudou de horário, não avisa no horário antigo." Dica: crie um evento para daqui a 20 min antes de gravar. |
| 3:20 | Terminal: `pytest -q` → `77 passed` | "Testes cobrem os cenários críticos: duplicidade de webhook, falha do Google, evento movido, imagem falhando." |
| 3:40 | README, seção *Limitações conhecidas* | "Roda no PC do usuário; a ponte é WhatsApp Web, não a API oficial, que ficou bloqueada por verificação de empresa. Está tudo documentado." |

## Dicas

- Fale os comandos em voz alta enquanto digita; quem assiste acompanha melhor.
- Se a IA pedir algo inesperado, responda naturalmente: isso mostra a conversa real.
- Grave em 1080p e exporte em MP4. Até 4 minutos.
