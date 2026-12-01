# Decisões

Formato: data — decisão — motivo. Decisões substituídas ficam marcadas como **(substituída)**.

## Fase 0–1 (2026-11-24)

- **Modelos do piloto**: `anthropic/claude-haiku-5.5`, `openai/gpt-5.6-luna`, `google/gemini-3.1-flash-lite` — os 3 mais baratos da lista do usuário (prompt+completion por 1M tokens: 0.60, 1.40, 1.75). Motivo: pedido do usuário.
- **Repositório HF**: `hyagosouzza/llm-dissertativas`, privado. Motivo: pedido do usuário; conteúdo protegido, revisar antes de tornar público.
- **Saídas em `output/`**; `data/` é somente leitura. Motivo: decisão do usuário.
- **Piloto só com PDFs de até 10 páginas.** Pares com qualquer PDF acima disso ficam de fora, com motivo `paginas_excedidas` em `pastas_invalidas.csv`. Motivo: pedido do usuário.
- **Pasta com mais de 2 PDFs é descartada** (`cebraspe__SDS-PE-16-CIVIL__01`). Motivo: decisão do usuário.
- **Sem espelho com várias provas no piloto.** O usuário confirmou que ainda não tem um. Motivo: pedido do usuário.
- **Papel do PDF pelo prefixo do nome** (2026-11-24): em pasta com 2 PDFs, um deve começar com `prova` e o outro com `espelho` (sem diferenciar maiúsculas; com ou sem `_` depois). Caso contrário, a pasta é inválida com motivo `nome_fora_do_padrao`. Motivo: decisão do usuário. Essa regra é a única exceção à regra de não usar nomes de arquivo, e serve só para definir o papel.
- **PDF único** (pasta com 1 arquivo, qualquer nome): é prova e espelho ao mesmo tempo (`formato = arquivo_unico`, `papel = prova_e_espelho`). Motivo: decisão do usuário.
- **Ordem dos PDFs no par**: prova primeiro, espelho depois. O LLM recebe os papéis já definidos (`documento_1 é a prova`, `documento_2 é o espelho`) e não os decide.
- **Nenhum metadado de banca, cargo, ano ou edição vem de nomes.** Esses campos vêm só do LLM, a partir do conteúdo. O nome da pasta aparece em `pairs.jsonl` só como localização.
- **`exam_id`** = primeiros 16 caracteres do sha256 dos PDFs ordenados. Motivo: identificador estável que não depende de nomes.
- **`task_uid` (2026-11-24, substitui a versão anterior)**: sha256 do PDF da prova (ou do arquivo único) + `#` + tipo da questão + `:` + número, ou `peca_pratica` quando não há número. Motivo: decisão do usuário. Desvio do PROJETO.md 5.4 só na chave de peça prática, que usa a literal `peca_pratica` no lugar do número.
- **(substituída) `task_uid` com hash de todos os PDFs da pasta, ordenados.** Trocada pela versão acima.
- **(substituída) Pareamento sem o nome do arquivo, com o LLM identificando o papel.** Trocado pela regra de prefixo acima.
- **`question_num` é nulo para `peca_pratica`.** O schema aceita `None` quando `question_type == "peca_pratica"` e exige inteiro quando `questao`. Motivo: pedido do usuário.
- **Cache de extração por** `(modelo, prompt_version, sha256 dos PDFs, sha256 da prova)`.
- **Few-shot do prompt (2026-11-24)**: só com espelhos do piloto. Exemplo A: `fgv__dpgerj2021__02` (gabarito em texto, sem pontos). Exemplo B: `cebraspe__PREF-PORTO-VELHO-26-PROCURADOR__01` (escala de conceitos sem pontos). Motivo: decisão do usuário. Nenhum espelho do piloto tem pontuação explícita, então `pontos` fica `null` em todos os critérios do piloto.
- **`criteria` no export**: no Parquet, lista de structs nativa (`id`, `tipo`, `descricao`, `pontos`); no CSV, string JSON. Motivo: pedido do usuário.
- **Revisão de código (2026-11-24, itens 4–11)**:
  - Resumo final no runner, com custo das tentativas que falharam. Motivo: spec seção 7.
  - Motivo da fila separado: `schema_invalido` (retries esgotados) × `erro_api` (rede, API, resposta vazia). Motivo: a falha de infra não é falha de schema.
  - Status coerente com o conteúdo, validado pelo schema (`ok` exige criteria e answer não vazios; `espelho_nao_localizado` exige criteria vazio), e `num_questions` igual ao número de questões. Erro vai para retry. Consequência: uma questão incoerente derruba a prova inteira após os retries. Aceito por ora.
  - `task_uid` duplicado no export: o dataset não é gerado, as linhas vão para `final/duplicados_{modelo}.csv` e o comando sai com erro (spec 5.4). Motivo: a spec exige falhar; o dataset não pode sair com ID repetido.
  - Export só usa caches do modelo e da versão de prompt configurada. Caches de outra versão são ignorados e contados no `*_meta.json`.
  - Pareamento: PDF ilegível vira `pdf_ilegivel`, PDF sem páginas vira `pdf_sem_paginas`, mesmos PDFs em duas pastas vira `pdfs_duplicados` na segunda (evita colisão de cache).
  - Cache gravado de forma atômica; cache ilegível é tratado como ausente.
  - Parquet com esquema explícito (`pontos` double) e metadados de modelo e versão do prompt; sidecar `*_meta.json`.
  - Correções após a validação independente: conteúdo ausente da API vira `erro_api`; erro inesperado no lote vira `erro_inesperado` sem derrubar a execução; fila recalculada para todos os modelos do config; export só usa caches que batem com `pairs.jsonl` (exam_id, sha256 dos PDFs e da prova); cache com UnicodeDecodeError ou JSON que não é objeto é tratado como ausente; export escreve em temporários e troca os finais só no fim.
  - Limite aceito pelo usuário (2026-11-24): duas peças práticas na mesma prova colidem na chave `(peca_pratica, None)` da spec 5.4, e a prova inteira falha na validação. Motivo: o usuário não conhece prova com mais de uma peça prática.
- **Correções B2–B4 (2026-11-25)**:
  - B2: falha ao gravar o cache é registrada como `erro_gravacao` e o lote continua. O custo da resposta já paga entra em `custo_falhas`.
  - B3: `_ler_cache` valida a estrutura do `meta` e o `resultado` com `ProvaExtraida`. Cache malformado é tratado como ausente.
  - B4: com `task_uid` duplicado, o export remove o `dataset_{modelo}` anterior antes de sair com erro, para não sobrar versão desatualizada em `final/`.
- **Mesma prova em outra pasta (2026-11-25)**: o espelho não define a questão, então a mesma prova em duas pastas é erro de dados. O pareamento marca a segunda como `prova_repetida` em `pastas_invalidas.csv`. O `task_uid` continua só com o hash da prova. Motivo: decisão do usuário. A checagem de duplicata no export continua como segunda barreira.
- **Carregamento do `.env` (2026-11-25)**: o código lê `RAIZ/.env` no `build_client` e não sobrescreve variáveis já definidas. Motivo: o `.env` não é carregado pelo ambiente sozinho.
- **Relatório de comparação (2026-11-25)**: `output/relatorio_comparacao.html`, gerado por `model_selection.relatorio`, sem chamadas de API. Usa só caches válidos. Sobreposição de palavras: a palavra do critério precisa aparecer no texto do espelho (sem considerar a ordem). Limite de alerta: 50%. Motivo: spec 5.2 e 6.
- **Latência por prova (2026-11-25)**: o runner grava `latencia_s` no `meta` dos caches novos. Caches antigos não têm o campo, e o relatório mostra `n/d`.
- **A discutir (2026-11-25): pontuação da questão na prova.** Os critérios muitas vezes não trazem `pontos`, mas a prova informa a pontuação de cada questão. Ideia: uma coluna com a pontuação total da questão, extraída da prova. Exige mudança do schema e do CSV (spec 5.1 fixa as colunas). Decidir antes de mudar.
- **A discutir (2026-11-26): registro de execuções.** Hoje o custo e a latência de pares que falharam por completo (retries esgotados ou erro de API) só aparecem no console, e se perdem. O custo de tentativas extras de um par que deu certo já está no cache. Ideia: um `output/execucoes.jsonl` com uma linha por chamada (par, modelo, status, tentativas, custo, latência). Isso cobre falhas, custos e latência. Não implementar por enquanto.
- **Benchmark mini (2026-11-25), sem correção humana**: o resultado confia no juiz. Não haverá conferência manual das decisões do juiz. O relatório deve deixar isso explícito, como "segundo o juiz". Motivo: o usuário não tem como avaliar se o juiz errou.
- **Benchmark mini (2026-11-25)**: amostra com `anthropic/claude-haiku-5.5` como candidato e juiz de outro modelo. O juiz recebe enunciado, critérios e resposta padrão do espelho. Benchmark está fora da primeira entrega (spec seção 9); esta amostra é exceção combinada com o usuário.
- **Endpoint OpenRouter**: `file` content part com `file_data` em base64 (sem plugin); `response_format` `json_schema` com `strict: true`; custo lido de `usage.cost`. Fonte: documentação do OpenRouter consultada em 2026-11-24.
