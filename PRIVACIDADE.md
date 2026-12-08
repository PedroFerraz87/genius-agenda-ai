# Política de Privacidade — Genius Agenda AI

Última atualização: 7 de dezembro de 2026.

O Genius Agenda AI é um projeto pessoal e de código aberto: um assistente que gerencia o Google Agenda do próprio dono por mensagens no WhatsApp. Ele roda no computador de quem o instala e não é oferecido como serviço a terceiros.

## Dados acessados

- **Google Agenda:** eventos da agenda configurada (título, data, horário, descrição), para criar, consultar, alterar e excluir compromissos a pedido do usuário.
- **WhatsApp:** apenas as mensagens da conversa do próprio usuário com ele mesmo ("Você"), usadas como comandos.

## Como os dados são usados

- Os dados servem só para responder aos comandos do usuário e enviar lembretes.
- O texto das mensagens é enviado à API de IA configurada (Groq) para interpretar o pedido.
- Nada é vendido, compartilhado com terceiros para publicidade ou usado para outro fim.

## Armazenamento

- O token de acesso do Google, o histórico recente da conversa e os lembretes ficam num banco SQLite e em arquivos locais, no computador do usuário.
- Nenhum dado é guardado em servidores do projeto.

## Revogar o acesso

O acesso ao Google pode ser removido a qualquer momento em https://myaccount.google.com/permissions. Apagar o arquivo `token.json` e o banco local remove os dados guardados.

## Contato

Dúvidas: abra uma issue em https://github.com/PedroFerraz87/genius-agenda-ai/issues.

## Uso dos dados do Google

O uso e a transferência das informações recebidas das APIs do Google seguem a [Política de Dados do Usuário dos Serviços de API do Google](https://developers.google.com/terms/api-services-user-data-policy), incluindo os requisitos de Uso Limitado.
