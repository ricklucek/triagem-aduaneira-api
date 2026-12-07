# Migração da VM para Supabase — Triagem/CASCO

## Inventário confirmado e escopo

Origem informada: `appdb`, PostgreSQL 15.20, 63.552.871 bytes (~61 MiB), schema `public` com 43 tabelas no DataGrip e apenas a extensão `plpgsql` 1.0. A contagem efetiva será conferida pelos manifestos. Destino: projeto novo em organização Pro.

Este PR prepara a aplicação e fornece verificações locais. Não cria projeto, não copia dados e não altera tráfego. Sem `DATABASE_URL`, a API continua usando `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER` e `DB_PASSWORD` já presentes na revisão Cloud Run. O workflow deixou de reaplicar um endereço fixo a cada publicação.

Antes de integrar a preparação, conferir que o serviço atual não contém uma `DATABASE_URL` de testes e que a Repository variable `DATABASE_URL_SECRET` ainda está vazia. Uma URL já configurada ganha precedência assim que a nova imagem inicia. Para o serviço existente, variáveis DB não informadas no workflow são preservadas; para um serviço novo, configurar explicitamente os campos de conexão.

O projeto Pro adicional tem computação própria: Micro custa aproximadamente US$ 10/mês antes de créditos disponíveis e consumo adicional. O tamanho do banco não elimina esse custo. Confirmar o valor apresentado no painel ao criar o projeto. Cloud Run e os anexos GCS continuam na GCP.

## 1. Criar o destino e preparar as conexões

- Projeto sugerido: `triagem-casco`, região South America / São Paulo (`sa-east-1`), compute Micro para o ensaio inicial. Conferir desempenho com a carga da aplicação antes de encerrar a VM.
- Selecionar uma versão PostgreSQL igual ou superior à origem. Confirmar a versão efetiva no destino.
- Desabilitar a **Data API** deste projeto dedicado. A autenticação e as regras de acesso continuam no Flask; não é necessário migrar usuários para Supabase Auth. Não expor as tabelas importadas por REST/GraphQL.
- Para dump/restore/verificações via IPv4, copiar a conexão **Session pooler**, porta 5432, do botão Connect. Para a API com escala automática, copiar **Transaction pooler**, porta 6543. O host exato deve vir do painel; o usuário do pooler inclui o project ref.
- Usar TLS (`sslmode=require`, ou `verify-full` com o certificado CA configurado). Não adicionar IPv4 dedicado apenas para esta migração: o pooler compartilhado já oferece IPv4.
- Executar os exemplos operacionais abaixo em Linux/Cloud Shell com Python, dependências da API e clientes PostgreSQL compatíveis com o dump (origem 15). Conferir `pg_dump --version` e `pg_restore --version`. Não usar restore mais antigo que o formato do arquivo.

Configurar um arquivo local de serviços libpq (`PGSERVICEFILE`) e um arquivo de senhas (`PGPASSFILE`), ambos fora do repositório, com permissão 600. Nenhum comando deste guia pede senha no chat. Exemplos de serviços (preencher host/usuário reais; senha fica no arquivo de senhas ou no prompt do cliente):

```ini
[triagem_source]
host=127.0.0.1
port=15432
dbname=appdb
user=appuser

[triagem_target]
host=HOST_SESSION_POOLER_COPIADO_DO_PAINEL
port=5432
dbname=postgres
user=postgres.PROJECT_REF
sslmode=require
```

O serviço de origem pressupõe um túnel IAP/SSH local para a VM; não tornar a porta 5432 pública. O host/porta 127.0.0.1:15432 é um exemplo do túnel, não uma configuração de produção.

## 2. Produzir e preservar o backup

Na VM do PostgreSQL, usando a sessão SSH/IAP já utilizada na administração, gerar a cópia local com autenticação de sistema:

```bash
umask 077
sudo -u postgres pg_dump --format=custom --schema=public --no-owner --no-privileges --dbname=appdb > triagem-appdb.dump
sha256sum triagem-appdb.dump > triagem-appdb.dump.sha256
```

Conferir sucesso do `pg_dump` antes de utilizar o arquivo. Copiar dump e checksum para uma localização privada fora da VM (por exemplo, via `gcloud compute scp --tunnel-through-iap`, preenchendo nome/zona reais). Conferir o checksum após a cópia. Não enviar o dump ao GitHub ou a um bucket público.

O dump contém toda a aplicação em `public`: usuários e hashes de senha, escopos/versões, histórico, configurações e referências dos anexos. As roles de servidor não são importadas. Os arquivos binários do GCS permanecem no bucket atual; preservar a conta de execução e as configurações de anexos.

## 3. Restaurar e ensaiar antes da janela

Na máquina de migração, a partir deste repositório:

```bash
python scripts/supabase_migration.py check-empty --service triagem_target
python scripts/supabase_migration.py prepare-toc triagem-appdb.dump --out restore.list
pg_restore --dbname=service=triagem_target --use-list=restore.list --no-owner --no-privileges --single-transaction --exit-on-error triagem-appdb.dump
```

`check-empty` recusa objetos preexistentes em `public`; ele não apaga nada. O arquivo `restore.list` mantém dados, índices, constraints, funções e sequências da aplicação, comentando apenas recriação/comentário do schema `public` e da extensão interna `plpgsql`. Dumps que declaram outro schema são recusados. Revisar a lista antes de executar o restore. Não importar schemas gerenciados como `auth`, `storage` ou roles do Supabase.

Gerar os manifestos com a origem sem alterações concorrentes para uma comparação conclusiva:

```bash
python scripts/supabase_migration.py manifest --service triagem_source --out source.json
python scripts/supabase_migration.py manifest --service triagem_target --out target.json
python scripts/supabase_migration.py compare source.json target.json
```

Os manifestos contêm nomes, contagens, hashes de registros e estados das sequências; não exportam o conteúdo dos registros. As consultas são somente leitura em snapshot repetível. Bancos/versões diferentes são esperados; tabelas, contagens, hashes e sequências precisam coincidir. Hashes MD5 aqui são uma conferência de igualdade de dados, não uma assinatura de segurança ou validação completa de schema. Comparar uma origem que recebeu gravações depois do dump pode apresentar diferenças legítimas; a conferência final exige suspensão das escritas.

Para repetir uma restauração sobre a **cópia de ensaio no Supabase**, a lista restrita ao dump pode ser usada com `pg_restore --clean --if-exists` além das opções acima. Essa operação substitui os objetos da aplicação presentes no dump: executar exclusivamente no serviço `triagem_target` conferido, nunca em `triagem_source`. Não usar `DROP SCHEMA public CASCADE`, pois o schema pertence ao ambiente gerenciado. Uma comparação final deve detectar também objetos extras deixados no destino.

## 4. Credencial da aplicação e revisão sem tráfego

Criar no destino uma role exclusiva, por exemplo `triagem_app`, para o Flask. Em uma sessão `psql` administrativa conectada ao destino (porta 5432):

```sql
CREATE ROLE triagem_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
\password triagem_app
GRANT CONNECT ON DATABASE postgres TO triagem_app;
GRANT USAGE ON SCHEMA public TO triagem_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO triagem_app;
GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO triagem_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO triagem_app;
ALTER DEFAULT PRIVILEGES FOR ROLE postgres IN SCHEMA public
    GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO triagem_app;
```

Criar a role uma única vez; `\password` pede a senha sem colocá-la na linha de comando. Se o restore for repetido com `--clean`, conferir/reaplicar os grants. Migrations de schema continuam usando a credencial administrativa, não a role da aplicação.

Criar no Secret Manager um secret dedicado à conexão **Transaction pooler** com o usuário `triagem_app.PROJECT_REF`, a senha codificada corretamente na URL e `sslmode=require`. Não substituir `DB_PASSWORD` da VM nem `SECRET_KEY` da aplicação. Conceder à conta de execução do Cloud Run acesso a esse secret. Preferir versão numérica fixada, por exemplo `TRIAGEM_DATABASE_URL:1`.

Para ensaiar, publicar a mesma imagem preparada em uma revisão sem tráfego:

```bash
gcloud run services update ta-api --project=triagem-app-493118 --region=southamerica-east1 --no-traffic --tag=supabase-test --update-secrets=DATABASE_URL=TRIAGEM_DATABASE_URL:1 --update-env-vars=DB_POOL_MODE=transaction,DB_SSLMODE=require,DB_CONNECT_TIMEOUT=10
```

Antes deste comando, a imagem com este PR deve estar publicada na VM atual. `--no-traffic` mantém o tráfego da revisão existente. Verificar a URL da tag retornada: `/health/ready`, login, lista/edição/publicação de escopos de teste, histórico, permissões, leitura/download/envio de anexos e recursos usados pelo time. A prontidão testa conectividade, não substitui a comparação dos dados nem os testes funcionais. A revisão/tag de teste acessa a cópia do banco; limitar seu acesso e removê-la após o ensaio. Caso existam rotinas/Cloud Run Jobs de escrita, incluir suas configurações no inventário.

Ao adicionar a revisão de teste, a configuração de referência do serviço passa a apontar para o destino. Suspender outros deploys até terminar a troca/descartar o ensaio: um deploy posterior sem `--no-traffic` pode publicar essa configuração.

## 5. Troca final na janela de manutenção

1. Registrar a revisão de produção atual e confirmar o backup anterior. Interromper acesso de escrita à API, integrações e jobs; confirmar ausência de gravações em andamento. A pausa precisa ser efetiva no servidor, não apenas um aviso no front.
2. Gerar dump final e manifesto da origem após essa pausa. Preservar o arquivo e checksum fora da VM.
3. Substituir a cópia de ensaio no destino usando a lista de objetos conferida e o restore transacional com `--clean --if-exists`, exclusivamente no serviço Supabase. Reaplicar/conferir os grants da aplicação.
4. Gerar o manifesto do destino e comparar com o manifesto final da origem. Conferir zero divergências, login e testes essenciais na tag de teste. Não liberar tráfego em caso de erro de restore ou divergência.
5. No GitHub, definir Repository variables `DATABASE_URL_SECRET=TRIAGEM_DATABASE_URL:1`, `DB_POOL_MODE=transaction` e `DB_SSLMODE=require`. Não configurar a URL com senha como Repository variable; ela fica no Secret Manager. Campos legados `DB_HOST/PORT/NAME/USER` podem continuar no serviço como fallback, pois `DATABASE_URL` tem precedência.
6. Promover a revisão Supabase explicitamente pelo nome aprovado (`gcloud run services update-traffic ta-api --project=triagem-app-493118 --region=southamerica-east1 --to-revisions=REVISAO_VALIDADA=100`), retirar a manutenção e direcionar jobs ao mesmo destino.
7. Conferir persistência dos novos registros, latência, conexões/erros e downloads dos anexos. Manter a VM preservada, com a aplicação antiga sem aceitar novas gravações, até fechar a validação.

Não usar `--to-latest` sem conferir qual revisão será promovida. O pooler transacional usa `NullPool` na API e SSL obrigatório por padrão quando `DATABASE_URL` está definida. Os seis workers Gunicorn não foram alterados; monitorar conexões e limite de instâncias no ambiente real.

## 6. Retorno e encerramento

Antes de novas gravações no Supabase, é possível voltar o tráfego para a revisão da VM registrada. Após novas gravações no destino, preservar esse estado e reconciliar/copiar as mudanças antes de um retorno; trocar apenas a conexão perderia acesso aos novos dados.

O workflow preserva bindings/variáveis omitidos; limpar a Repository variable `DATABASE_URL_SECRET` não remove o secret da revisão. Para restaurar o modo VM em uma revisão nova, remover explicitamente o binding `DATABASE_URL` (`--remove-secrets=DATABASE_URL`), usar `DB_POOL_MODE=queue` e os campos `DB_*` da VM, ajustando `DB_SSLMODE` ao servidor antigo. Atualizar também as Repository variables, ou o próximo deploy reaplicará o destino Supabase. Não alterar/destruir os dados do destino para testar um rollback.

Encerrar a VM e os discos/snapshots cobrados somente após encerrar essa validação e preservar um backup externo. O Pro oferece backups gerenciados, mas o dump desta migração deve permanecer disponível para conferência. Nenhum recurso da GCP foi excluído por este PR.

Referências: [preços](https://supabase.com/pricing), [migração PostgreSQL](https://supabase.com/kb/guides/migrate-from-postgres), [SQLAlchemy/pooler](https://supabase.com/kb/troubleshooting/using-sqlalchemy-with-supabase-FUqebT), [Data API](https://supabase.com/docs/guides/api/securing-your-api), [pg_restore](https://www.postgresql.org/docs/15/app-pgrestore.html).
