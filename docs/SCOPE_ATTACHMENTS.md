# Anexos dos escopos

## Comportamento e permissões

- Envio e remoção: `admin` e `comercial`, os mesmos perfis das ações de manutenção no front. A política fica em `app/scope_permissions.py::can_maintain_scope` e é aplicada no servidor dos anexos. As rotas antigas de edição/publicação não tiveram sua autorização alterada por esta entrega.
- Leitura/download: usuários que já podem consultar o escopo, respeitando organização e privacidade dos rascunhos. Escopos inativos continuam restritos a admins e somente para consulta/download.
- Anexos pertencem ao escopo atual, fora do JSON do formulário e das versões de publicação. Enviar/remover um arquivo não publica uma versão nem modifica o rascunho. Histórico registra inclusão/remoção e não permite reverter arquivos.
- Até 10 arquivos por seleção, 25 MiB por arquivo e 100 anexos por escopo (incluindo reservas de upload válidas). Limites ajustáveis por `SCOPE_ATTACHMENTS_MAX_BATCH`, `SCOPE_ATTACHMENTS_MAX_BYTES` e `SCOPE_ATTACHMENTS_MAX_FILES`.
- PDF, XML, XLS/XLSX, CSV, TXT, DOC/DOCX, PPT/PPTX, JPEG, PNG e WebP. Validação de extensão, tamanho, Content-Type e assinatura inicial do conteúdo. Para XML, o conteúdo inteiro da geração recebida é validado em blocos, sem montar uma árvore em memória, sem resolver entidades ou acessar recursos externos; DTD não é permitido. São aceitos XMLs com ou sem declaração, namespaces e encodings suportados pelo parser, incluindo UTF-8, UTF-16 e ISO-8859-1. Não há validação de leiaute fiscal/XSD, análise antivírus ou validação integral dos documentos Office.

## Fluxo

1. `GET /scopes/{id}/attachments` retorna arquivos confirmados, capacidades e limites. Não expõe chaves de armazenamento ou URLs assinadas.
2. `POST /scopes/{id}/attachments/uploads` recebe `{"files":[{"name":"arquivo.pdf","size":123}]}`. Cria reservas com UUID e uma política POST V4 por arquivo. A política limita nome do objeto, tamanho exato, Content-Type e validade de 10 minutos.
3. O navegador faz multipart POST diretamente ao endereço de `upload.url`, incluindo os campos de `upload.fields` e, por último, `file`. O JWT da plataforma não é enviado ao bucket.
4. `POST /scopes/{id}/attachments/{attachmentId}/complete` confere metadados/conteúdo e copia a geração validada de `pending/` para um objeto exclusivo em `scopes/`. Só depois confirma o registro no PostgreSQL. A confirmação é idempotente. A cópia impede que uma autorização temporária reutilizada sobrescreva um anexo confirmado.
5. `GET /scopes/{id}/attachments/{attachmentId}/download` autoriza novamente o usuário e gera URL GET com 5 minutos, fixada à geração registrada. `?preview=true` só aceita imagens. A resposta não deve ser armazenada em cache. A URL continua utilizável até expirar por quem já a recebeu; remoção física pode interromper o acesso antes disso.
6. `DELETE /scopes/{id}/attachments/{attachmentId}` remove a visibilidade imediatamente, registra o histórico e tenta apagar os objetos. Falhas de armazenamento ficam para a limpeza, sem reapresentar arquivos removidos.

As operações de escrita bloqueiam o escopo e o anexo na transação. Confirmações posteriores à inativação são rejeitadas. Uploads incompletos não aparecem na consulta e expiram em 15 minutos.

## Preparar Google Cloud (Cloud Shell / Bash)

Estes comandos são para execução pelo responsável pelo projeto; não foram executados na produção por este PR. O nome de bucket abaixo é uma sugestão e precisa estar disponível globalmente.

```bash
ATTACHMENT_PROJECT=triagem-app-493118
ATTACHMENT_REGION=southamerica-east1
ATTACHMENT_BUCKET=triagem-app-493118-scope-attachments
ATTACHMENT_SA=$(gcloud run services describe ta-api --project="$ATTACHMENT_PROJECT" --region="$ATTACHMENT_REGION" --format='value(spec.template.spec.serviceAccountName)')
test -n "$ATTACHMENT_SA" || exit 1

gcloud services enable storage.googleapis.com iamcredentials.googleapis.com --project="$ATTACHMENT_PROJECT"
gcloud storage buckets create "gs://$ATTACHMENT_BUCKET" --project="$ATTACHMENT_PROJECT" --location="$ATTACHMENT_REGION" --default-storage-class=STANDARD --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets add-iam-policy-binding "gs://$ATTACHMENT_BUCKET" --member="serviceAccount:$ATTACHMENT_SA" --role=roles/storage.objectUser
gcloud iam service-accounts add-iam-policy-binding "$ATTACHMENT_SA" --project="$ATTACHMENT_PROJECT" --member="serviceAccount:$ATTACHMENT_SA" --role=roles/iam.serviceAccountTokenCreator
gcloud storage buckets update "gs://$ATTACHMENT_BUCKET" --cors-file=docs/storage/scope-attachments-cors.json --lifecycle-file=docs/storage/scope-attachments-lifecycle.json
```

A conta usada é a de **execução do Cloud Run**, não apenas a conta usada pelo GitHub Actions para deploy. A assinatura remota usa IAM Credentials, sem chave JSON no container. O papel no bucket permite leitura, criação, cópia e exclusão de objetos. Não conceder acesso público a `allUsers`.

O exemplo de CORS permite o domínio de produção já usado na API e desenvolvimento em localhost. Acrescente somente os domínios de homologação/preview efetivamente usados. CORS do bucket não substitui o CORS da API: no ambiente de testes, configure a variável `CORS_ORIGINS=http://localhost:3000,http://127.0.0.1:3000` na API. O padrão de produção continua `https://www.portalcl.online`. Não usar wildcard de Vercel em produção.

O lifecycle apaga apenas `pending/` após um dia. Nunca aplicar essa regra ao prefixo `scopes/`. O bucket mantém a política padrão de soft delete do Google Cloud; arquivos apagados podem continuar ocupando espaço durante essa retenção. O bucket é exclusivo deste recurso.

## Implantação em ordem

1. Preparar bucket, IAM e CORS acima.
2. Aplicar `docs/migrations/20261206_scope_attachments.sql` no PostgreSQL correto (`DB_HOST=10.10.1.2`). Migration transacional e reaplicável, criando uma tabela sem modificar registros existentes.
3. Nas **Repository variables** do GitHub da API, cadastrar `SCOPE_ATTACHMENTS_BUCKET` com o nome do bucket e `SCOPE_ATTACHMENTS_SIGNER_EMAIL` com o email da conta de execução. O workflow inclui essas variáveis quando preenchidas e preserva as configurações de anexos já existentes quando vazias. Para desabilitar, remover explicitamente `SCOPE_ATTACHMENTS_BUCKET` do serviço Cloud Run.
4. Integrar/publicar a API e conferir as duas variáveis na revisão nova. Sem bucket configurado o envio fica desabilitado, enquanto o restante da plataforma continua operando; a migration ainda é pré-requisito da API.
5. Testar envios, confirmação, consulta/download e remoção com o bucket privado e PostgreSQL de homologação. Depois integrar/publicar o front correspondente.

O workflow preserva `DB_HOST=10.10.1.2` e as configurações de rede existentes.

## Limpeza periódica

```bash
flask --app run.py scope-attachments cleanup
flask --app run.py scope-attachments cleanup --apply --limit 100
```

O primeiro comando simula. O segundo apaga uploads expirados, arquivos removidos com falha anterior e objetos cujo escopo foi excluído. A exclusão do escopo preserva registros de limpeza, sem apagar dados de armazenamento silenciosamente do rastreamento. Arquivos confirmados de escopos existentes não entram nessa rotina.

Configurar execução periódica (por exemplo, horária em Cloud Run Job com a mesma imagem, conta e acesso ao PostgreSQL da API) do comando com `--apply`. O lifecycle do bucket cobre objetos temporários, mas **não substitui** essa rotina para objetos definitivos removidos ou reservas no banco. Este PR fornece o comando, não cria o agendamento na GCP.

## Validação antes da produção

- Comercial/admin: múltiplos arquivos, drag/drop e seleção, upload sem republicação, download e remoção.
- Operação/credenciamento: consulta/download; criação, confirmação e remoção retornam 403.
- Outra organização e rascunho de outra pessoa: 404, inclusive nos endpoints de download.
- Inativo: admin consulta/baixa; novas escritas retornam 409.
- Falha parcial: arquivos concluídos permanecem; repetir somente o arquivo com erro. Repetir confirmação não duplica histórico.
- Arquivo vazio, maior que o limite, extensão/conteúdo incompatível e reserva expirada são rejeitados. Reutilizar uma política POST não altera o objeto confirmado.
- Arquivo removido desaparece mesmo se o GCS estiver indisponível; limpeza posterior conclui exclusão.
- Conferir o fluxo assinado em Cloud Run com a conta real: testes com storage simulado não comprovam IAM, CORS ou conectividade.

Referências: [políticas POST V4](https://docs.cloud.google.com/storage/docs/authentication/signatures), [assinatura por conta de serviço](https://docs.cloud.google.com/storage/docs/access-control/signing-urls-with-helpers), [CORS](https://docs.cloud.google.com/storage/docs/cross-origin), [bloqueio de acesso público](https://docs.cloud.google.com/storage/docs/public-access-prevention).
