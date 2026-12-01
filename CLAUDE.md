# CLAUDE.md — convenções do projeto

Leia `PROJETO.md` (escopo e schema) e `DECISOES.md` (decisões tomadas e motivos) no início de cada sessão. Não escreva decisões aqui.

## Convenções
- Python 3.11+, dependências em `pyproject.toml`, ambiente via `uv`.
- Configuração em `config.yaml`; chaves em `.env` (nunca no código). `.env` não vai para o git.
- `data/` é somente leitura. Saídas vão para `output/`.
- Cada etapa é um módulo idempotente com CLI própria (`python -m <modulo>`).
- Prompts de extração são versionados em `prompts/` (`extracao_v1.md`, ...). Mudou o prompt, cria uma versão nova.
- Não usar nomes de pastas ou arquivos como fonte de metadados (banca, cargo, ano, papel do PDF).
- Testes em `tests/` com `pytest`. Fixtures reais em `tests/fixtures/`.
- Nunca commitar PDFs da `data/` nem arquivos de `output/`.
