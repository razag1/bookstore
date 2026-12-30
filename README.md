# Bookstore

API REST de uma livraria, desenvolvida no curso de Python da EBAC com Django e Django REST Framework. O catálogo organiza livros por categoria. Cada pedido registra um produto e a quantidade solicitada.

[API pública](https://razag.pythonanywhere.com/api/) · [Execuções do GitHub Actions](https://github.com/razag1/bookstore/actions/workflows/ci.yml)

## Executar localmente

```sh
git clone https://github.com/razag1/bookstore.git
cd bookstore
```

Escolha uma das opções abaixo. Ambas servem a [API local](http://127.0.0.1:8000/api/) na porta 8000. Execute os comandos na raiz do repositório, onde ficam `pyproject.toml` e `manage.py`.

### Python e SQLite

Use Python 3.13 ou 3.14 e Poetry. O CI usa Poetry 2.5.2.

```sh
poetry install --no-root
poetry run python manage.py migrate
poetry run python manage.py runserver
```

Com `DB_HOST` ausente ou vazio, o Django usa `db.sqlite3` na raiz do projeto. Defina `DATABASE_PATH` para escolher outro arquivo. Essa opção dispensa o `.env`.

### Docker e PostgreSQL

Com o Docker Compose disponível, copie [`.env.example`](.env.example) para `.env` se o arquivo ainda não existir. No PowerShell, use o comando abaixo.

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Confira `POSTGRES_DB`, `POSTGRES_USER` e `POSTGRES_PASSWORD` no `.env` local e inicie os serviços.

```sh
docker compose up -d --build
```

O serviço `web` usa Python 3.14, aguarda o PostgreSQL 17 e aplica as migrações antes de iniciar o servidor. Para encerrar e manter os dados no volume `postgres_data`, execute `docker compose down`.

## Usar a API

| Recurso | Coleção | Detalhe | Acesso |
| --- | --- | --- | --- |
| Categorias | `/api/categories/` | `/api/categories/{id}/` | Público |
| Produtos | `/api/products/` | `/api/products/{id}/` | Público |
| Pedidos | `/api/orders/` | `/api/orders/{id}/` | Token obrigatório |

- Use `GET` para listar e `POST` para criar na coleção. No detalhe, use `GET`, `PUT`, `PATCH` ou `DELETE`.
- As listas retornam cinco itens por página, em ordem de ID. Para avançar, siga `next` ou use `?page=2`.
- Ao criar um produto, envie `category_id`. A resposta inclui o objeto `category`. O preço deve ser positivo e ter até duas casas decimais.
- Em pedidos, envie o ID do produto em `product` e um inteiro positivo em `quantity`. Todas as requisições a pedidos exigem o cabeçalho `Authorization: Token <token>`.

**Use a instância local para testar alterações.** As rotas públicas de categorias e produtos também aceitam operações de escrita.

### Exemplo no PowerShell

Com o servidor local em execução, abra outro terminal na raiz do projeto. Crie uma categoria e use o ID que a API devolver para cadastrar um livro.

```powershell
$api = "http://127.0.0.1:8000/api"
$categoria = Invoke-RestMethod -Method Post -Uri "$api/categories/" -ContentType "application/json" -Body '{"name":"Romance"}'

$livro = @{
    name = "Dom Casmurro"
    price = "39.90"
    category_id = $categoria.id
} | ConvertTo-Json

$produto = Invoke-RestMethod -Method Post -Uri "$api/products/" -ContentType "application/json" -Body $livro
$produto
```

Para registrar o pedido, o bloco abaixo cria ou reutiliza um usuário local e guarda seu token em memória. Se estiver usando Docker, troque `poetry run` por `docker compose exec -T web` na linha que define `$token`.

```powershell
$codigo = @(
    "from django.contrib.auth import get_user_model"
    "from rest_framework.authtoken.models import Token"
    "usuario, _ = get_user_model().objects.get_or_create(username='leitor_local')"
    "print(Token.objects.get_or_create(user=usuario)[0].key)"
) -join "; "
$token = poetry run python manage.py shell -v 0 -c $codigo

$pedido = @{ product = $produto.id; quantity = 2 } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "$api/orders/" -ContentType "application/json" -Body $pedido -Headers @{ Authorization = "Token $token" }
Remove-Variable token
```

O pedido criado retorna `id`, `product` e `quantity`. Se receber `401`, confira se o token foi gerado no mesmo banco usado pelo servidor.

## Testes

A suíte cobre os serializers, as operações da API, a autenticação de pedidos e o webhook de deploy. Execute o comando correspondente ao ambiente escolhido.

| Ambiente | Comando |
| --- | --- |
| Poetry | `poetry run python manage.py test` |
| Docker com os serviços ativos | `docker compose exec -T web python manage.py test` |

## CI/CD no PythonAnywhere

O [workflow Bookstore CI](.github/workflows/ci.yml) testa pushes e pull requests para `main` em dois ambientes. Um job sobe a aplicação com Docker e PostgreSQL e verifica `/api/`. O outro executa a suíte com Python 3.13 e SQLite.

O deploy só ocorre em pushes para `main`, após os dois jobs passarem e com `BOOKSTORE_DEPLOY_ENABLED=true` nas variáveis do repositório. O servidor também precisa ter essa opção ativa.

1. O GitHub Actions envia um `POST` assinado com HMAC-SHA256 para `/update_server/`.
2. O [webhook](bookstore/views.py) valida a assinatura, o evento, o repositório e a branch. Um bloqueio com `flock` impede execuções simultâneas.
3. O [script de deploy](scripts/deploy.sh) atualiza a branch por fast-forward, instala as dependências de produção, aplica as migrações e coleta os arquivos estáticos.
4. Após receber HTTP 200 com `status` igual a `deployed`, o workflow solicita o reload pela API do PythonAnywhere.

O webhook usa `BOOKSTORE_WEBHOOK_SECRET` no GitHub e no servidor. O reload usa o secret `PYTHONANYWHERE_API_TOKEN` no GitHub. Em produção, configure também `DJANGO_DEBUG=false`, `DJANGO_SECRET_KEY` e `DJANGO_ALLOWED_HOSTS`. Mantenha os valores secretos fora do repositório.

Os caminhos e o domínio de produção são específicos da conta `razag`. Para investigar falhas do webhook, consulte **Web → Error log** no PythonAnywhere e procure a etapa, o código de saída e o motivo registrados.
