# Projeto: Dataset de Provas Jurídicas Dissertativas + Benchmark de LLMs

> **Como usar:** cole este documento como primeira mensagem no Claude Code (de preferência em *plan mode*). Preencha antes os campos marcados com `<<PREENCHER>>`. Se algum ficar em branco, o Claude Code deve perguntar antes de implementar a parte correspondente.

---

## 1. Contexto

Faço parte de uma equipe de crawlers (não somos da área jurídica). Precisamos construir um **dataset de provas jurídicas dissertativas** (questões discursivas e peças práticas) a partir da **prova oficial** e do **espelho de correção**, ambos em PDF. Mais tarde esse dataset será usado num **benchmark**: LLMs vão responder às provas e um **LLM-as-a-judge** vai corrigir as respostas com base nos critérios do espelho.

Os espelhos de cada banca têm formatos muito diferentes, então **não dá para extrair os critérios com um parser fixo**. Um LLM vai ler os PDFs e estruturar enunciados e critérios num formato único.

### Informações do projeto

- **Bancas:** várias (identificadas pelo LLM a partir dos PDFs).
- **Provedor de LLM:** **OpenRouter** (API compatível com OpenAI). Chave em `OPENROUTER_API_KEY`.
- **Modelos candidatos para extração:** `<<PREENCHER: ex. 2 ou 3 modelos do OpenRouter>>`
- **Repositório no Hugging Face:** `<<PREENCHER: org/nome-do-dataset>>`
- **Stack:** Python 3.11+

### Escopo da primeira entrega

**Já existe:** os scrapers de provas e de espelhos (obtenção dos PDFs) estão prontos. **Não reescreva nem altere os scrapers.** Trate os PDFs baixados como entrada.

**Entra:** leitura das pastas com os PDFs já baixados → extração via LLM → `dataset.csv` → Parquet no Hugging Face.

**Fica para depois** (não implementar agora, mas não fechar portas no design): golden set anotado manualmente, validações de conteúdo jurídico e o benchmark com LLM-as-a-judge.

---

## 2. Fluxo

```
(JÁ PRONTO)
[Scraper provas] ─┐
                  ├─► [Pastas: 1 par por pasta] ─► [Extração via LLM (OpenRouter)] ─► dataset.csv ─► [Parquet → HF] ─► (depois) Benchmark
[Scraper espelhos]┘                                          ▲
                                                             │
                              [Escolha do modelo: schema → teste em amostra → comparação lado a lado]
```

Cada etapa deve ser um **módulo independente e idempotente** (pode ser executado de novo sem refazer o que já foi feito), com CLI própria.

### Estrutura de diretórios sugerida

```
project/
├── CLAUDE.md                  # convenções do projeto + referência a DECISOES.md
├── DECISOES.md                # registro das decisões tomadas (data, decisão, motivo)
├── pyproject.toml
├── config.yaml                # modelos, bancas, caminhos
├── prompts/                   # prompts de extração versionados (extracao_v1.md, ...)
├── data/
│   ├── (pasta raiz dos PDFs: caminho no config.yaml, somente leitura)
│   ├── pairs.jsonl            # uma entrada por pasta: caminhos dos PDFs + hashes
│   ├── extracted/{modelo}/{exam_id}.json   # saída bruta do LLM (cache)
│   └── final/dataset.csv | dataset.parquet
├── src/
│   ├── pairing/               # percorre as pastas e monta os pares
│   ├── extraction/            # cliente OpenRouter, schema Pydantic, prompts
│   ├── model_selection/       # roda candidatos numa amostra e gera comparação
│   └── export/                # CSV → Parquet → Hugging Face
└── tests/
```

---

## 3. Etapa 1 — Entrada: pastas com os PDFs

Os scrapers já existem. **Não há metadados nem URLs**, só os PDFs.

- **Pasta raiz:** `<<PREENCHER: caminho>>`
- **Regra:** cada subpasta corresponde a **um par** (uma prova e o seu espelho). O pareamento é dado pela pasta.
- **Banca, cargo, ano, edição etc. não vêm de lugar nenhum além dos próprios PDFs.** O LLM extrai essas informações na chamada de extração (ver 5.1).

**Variações que existem nos dados:**
1. **Dois PDFs na pasta:** um é a prova e o outro é o espelho (caso mais comum).
2. **Um PDF só na pasta, contendo prova e espelho juntos.** O LLM recebe esse único arquivo e separa o que é enunciado do que é espelho.
3. **Espelho com várias provas/cargos.** O espelho cobre vários cargos, áreas ou provas da mesma edição (ex.: um PDF com os espelhos de todas as áreas, ou de vários cargos de um concurso). Só a parte que corresponde **à prova do par** pode ser extraída (ver 4.1).

Antes de implementar, **explore a pasta raiz** e me mostre o que encontrou: quantas subpastas, quantos PDFs por pasta, padrões de nome de arquivo e exemplos de cada uma das três variações.

## 4. Etapa 2 — Montagem dos pares

- Percorrer as subpastas e gerar `pairs.jsonl` com uma entrada por pasta: `pasta` (caminho relativo à raiz), caminhos dos PDFs, `sha256` de cada um e `formato` (`dois_arquivos` | `arquivo_unico`).
- **Qual PDF é a prova e qual é o espelho (pastas com dois arquivos):** se o nome do arquivo deixar claro, usar o nome. Se não deixar, enviar os dois PDFs ao LLM e pedir que ele identifique qual é qual (campo no próprio schema de extração, ver 5.1).
- Pastas vazias ou com mais de dois PDFs **não são processadas**. Elas vão para um relatório (`pastas_invalidas.csv`) para revisão manual.

### 4.1 Espelhos que cobrem várias provas/cargos

Quem define o recorte é a **prova**, não o espelho. Na mesma chamada de extração, o prompt instrui o LLM a:

1. identificar na **prova** a banca, a edição, o cargo, a área/disciplina e as questões (números e assuntos);
2. localizar no **espelho** somente a seção correspondente a essa prova, conferindo cargo/área **e** o conteúdo das questões (o espelho da questão 2 precisa tratar do mesmo assunto que a questão 2 da prova);
3. ignorar todo o restante do espelho. **Nunca misturar critérios de outro cargo ou área**, mesmo que pareçam semelhantes.

Se o LLM não conseguir localizar com segurança a parte do espelho de uma questão, ele **não deve chutar**. Nesse caso, a questão sai com um campo de status (ex.: `espelho_nao_localizado`) e vai para `review_queue.csv`, fora do dataset.

Para auditoria, o schema da prova inclui um campo `secao_espelho_utilizada`, com o título ou cabeçalho da seção do espelho usada (ex.: "Área: Direito Penal – Cargo: Analista"). Esse campo não vai para o CSV, só para a saída bruta e para o relatório de comparação de modelos.

## 5. Etapa 3 — Schema (definir ANTES de escolher o modelo)

### 5.1 Colunas do CSV (fixas, nessa ordem)

`exam_edition, banca, ano, cargo, num_questions, question_num, question_type, statement, criteria, answer, answer_type, subject, anulada, task_uid, grupo_protecao, url_prova, url_espelho`

Uma **linha por questão** (a peça prática conta como uma questão).

| Coluna | Regra |
|---|---|
| `exam_edition` | Identificação da edição (ex.: "XXXIX Exame de Ordem") |
| `banca` | Normalizada (ver abaixo) |
| `ano` | Ano de aplicação |
| `cargo` | Normalizado (ver abaixo) |
| `num_questions` | Total de questões dissertativas da prova |
| `question_num` | Número da questão na prova. Registrar no arquivo de decisões (ver seção 10) a convenção usada para a peça |
| `question_type` | Enum: `questao` \| `peca_pratica` |
| `statement` | Enunciado **completo e literal**. Se a questão depende de um texto-base compartilhado com outras questões, incluir esse texto aqui também, para que cada linha seja respondível sozinha |
| `criteria` | Lista JSON serializada (ver 5.2) |
| `answer` | Resposta padrão. Copiada do espelho quando ele tiver uma; caso contrário, gerada pelo LLM a partir dos critérios na mesma chamada de extração (ver 5.3) |
| `answer_type` | Enum: `espelho` (resposta veio do espelho oficial) \| `gerada` (resposta proposta pelo LLM) |
| `subject` | Área/disciplina (ex.: Direito Penal), com vocabulário normalizado |
| `anulada` | `true`/`false` |
| `task_uid` | ID único e **determinístico** da questão (ver 5.4) |
| `grupo_protecao` | Identifica questões que **compartilham o mesmo contexto de enunciado** (ex.: um caso seguido das questões 1, 2 e 3). Questões do mesmo grupo recebem o mesmo valor. Questões sozinhas recebem um grupo próprio. O LLM identifica o agrupamento durante a extração |
| `url_prova`, `url_espelho` | **Nulos por enquanto** (não temos as URLs). Manter as colunas no CSV |

**Origem dos dados:** todas as colunas, exceto `task_uid` (calculado em código) e as URLs (nulas), são extraídas pelo LLM a partir dos PDFs. Isso inclui `banca`, `cargo`, `ano` e `exam_edition`.

O schema Pydantic da chamada de extração deve ter dois níveis:
- **nível da prova**: `banca`, `cargo`, `ano`, `exam_edition`, `num_questions`, `secao_espelho_utilizada` (ver 4.1), além de qual arquivo é a prova e qual é o espelho (quando o nome do arquivo não deixar claro);
- **nível da questão** (lista): os demais campos, mais um `status` (`ok` | `espelho_nao_localizado`) que não vai para o CSV.

Depois, o código "achata" a saída em uma linha por questão, repetindo os campos da prova. Normalizar `banca` e `cargo` com um dicionário de equivalências mantido em `config.yaml` (ex.: "Fundação Getulio Vargas" → `FGV`), atualizado à medida que novas variações aparecerem.

### 5.2 Estrutura de `criteria`

#### O problema

Os espelhos **não trazem os critérios organizados**. Cada banca usa o seu formato: tabelas com faixas de pontuação, texto corrido com "o candidato deverá...", listas de quesitos e subquesitos, gabaritos comentados com a pontuação espalhada no meio do texto, notas de rodapé etc. Além dos critérios que **dão pontos**, muitos espelhos trazem **critérios de reprovação/penalização** (ex.: "peça inadequada recebe nota zero", "identificação do candidato elimina", "mera transcrição de artigo não pontua", desconto por erro de português ou por exceder o número de linhas).

A tarefa do LLM é **interpretar** o espelho, identificar cada critério e **reescrevê-lo no schema abaixo, sem inventar nada**.

#### Schema

Lista de objetos:

```json
[
  {"id": "1", "tipo": "pontuacao", "descricao": "Indicar que o recurso cabível é a apelação, com base no art. 593 do CPP.", "pontos": 0.65},
  {"id": "2", "tipo": "pontuacao", "descricao": "Fundamentar a ausência de dolo.", "pontos": null},
  {"id": "3", "tipo": "reprovacao", "descricao": "A indicação de peça diversa da apelação acarreta nota zero na peça.", "pontos": null}
]
```

| Campo | Tipo | Obrigatório |
|---|---|---|
| `id` | string | sim |
| `tipo` | enum `pontuacao` \| `reprovacao` | sim |
| `descricao` | string | sim |
| `pontos` | number \| null | não |

#### Regras de extração (incluir no prompt de extração)

**Fidelidade (o mais importante):**
- **Só extrair o que está escrito no espelho.** Nada de critérios "óbvios", fundamentos legais, súmulas ou artigos que o espelho não cita.
- `descricao` deve ficar o mais próxima possível do texto do espelho. O LLM pode reorganizar e limpar a formatação (quebras de linha, numeração, símbolos de tabela), mas não pode acrescentar conteúdo nem mudar o sentido.
- `pontos` só é preenchido quando o espelho informa a pontuação **explicitamente** para aquele critério. Caso contrário, `null`. Nunca dividir a nota total entre os itens nem estimar valores.
- Se o espelho dá uma escala de pontuação parcial (ex.: 0,00 / 0,30 / 0,65), `pontos` recebe o valor máximo e a escala completa é mantida literalmente na `descricao`.
- Se um trecho do espelho for ambíguo, manter o texto original na `descricao` em vez de interpretá-lo.

**Estruturação:**
- Cada critério avaliável vira um item. Quando o espelho agrupa vários quesitos com pontuações separadas, separar em itens. Quando um quesito tem uma única pontuação, ele continua sendo um item só, mesmo que seja longo.
- `id` segue a numeração do espelho quando houver (ex.: "A", "B.1", "2.3"). Sem numeração, usar sequencial ("1", "2", "3").
- Critérios de reprovação, eliminação ou penalização entram com `tipo = "reprovacao"`. Se o espelho informar um desconto, ele vai em `pontos` como valor negativo. Regras que valem para a prova inteira (ex.: identificação do candidato) se repetem em todas as questões a que se aplicam.
- Critérios vêm **só do espelho**. O enunciado da prova não é fonte de critérios.

**Prompt de extração:**
- Depois de explorar a pasta, escolher de 2 a 3 espelhos reais de bancas com formatos bem diferentes e usá-los como **exemplos (few-shot)** no prompt, mostrando o trecho bagunçado e a saída esperada. Pelo menos um exemplo deve ser de um espelho com várias provas/cargos, mostrando que só a seção certa é extraída. Me mostrar esses exemplos para eu revisar antes de rodar em lote.

**Validação:**
- Implementar o schema em **Pydantic** e usar a validação do Pydantic para checar se a saída do LLM respeita o formato (é uma checagem técnica, não de conteúdo). Se a saída for inválida, fazer retry passando a mensagem de erro de volta ao modelo.
- No relatório de comparação de modelos (Etapa 4), destacar critérios cuja `descricao` tenha pouca sobreposição de palavras com o texto do espelho. Isso é um sinal de que o modelo pode ter inventado ou reescrito demais.

### 5.3 Resposta gerada (`answer_type = gerada`)

Tudo acontece **na mesma chamada de extração**. Para cada questão, o prompt instrui o modelo a:

1. procurar no espelho uma resposta padrão/gabarito comentado da questão;
2. se encontrar, copiá-la **literalmente** em `answer` e preencher `answer_type = "espelho"`;
3. se não encontrar, escrever uma **resposta proposta** que cubra todos os `criteria` extraídos e preencher `answer_type = "gerada"`.

Regras:
- `answer_type` faz parte do schema Pydantic (enum) e é preenchido pelo próprio modelo.
- O prompt deve deixar explícito que **não se pode gerar resposta quando o espelho já tem uma**, nem "melhorar" a resposta oficial.
- Registrar nos metadados de saída qual modelo e qual versão do prompt foram usados, para saber quem gerou cada resposta `gerada`.
- No relatório de comparação de modelos (Etapa 4), mostrar a proporção de `espelho` × `gerada` por modelo. Se um modelo marca `gerada` onde outro achou resposta no espelho, isso é sinal de erro.

### 5.4 `task_uid`

Funciona como a "chave primária" da questão: um ID que identifica aquela questão para sempre, independente da ordem das linhas ou de quantas vezes o CSV for regenerado.

- Gerar como hash curto de `sha256 do PDF da prova + question_num`. Nas pastas com arquivo único, usar o `sha256` desse arquivo.
- **Não usar campos extraídos pelo LLM** (banca, cargo, subject...) no hash. Se o LLM escrever "FGV" numa execução e "Fundação Getulio Vargas" em outra, o ID mudaria. O conteúdo do PDF não muda, e `question_num` é estável.
- Ele **não pode mudar** se a extração for refeita. Por isso não use números de linha nem UUIDs aleatórios.
- No benchmark futuro, as respostas dos modelos e as notas do juiz vão referenciar a questão por esse ID.
- Testar a unicidade: falhar se houver duplicatas no dataset.

## 6. Etapa 4 — Escolha do modelo extrator (versão simples)

Sem golden set por enquanto. O objetivo é só uma comparação prática:

1. Selecionar uma **amostra pequena** (ex.: 5–10 provas de bancas e formatos diferentes, incluindo pelo menos um PDF escaneado, se houver).
2. Rodar todos os modelos candidatos via OpenRouter na amostra.
3. Gerar um **relatório lado a lado** (Markdown/HTML) com o PDF original como referência e a extração de cada modelo, para revisão humana. Incluir métricas que não exigem conhecimento jurídico:
   - % de saídas válidas no schema (sem retry e após retry);
   - número de questões e de critérios encontrados por modelo (divergências chamam atenção);
   - custo e latência por prova (o OpenRouter retorna o uso/custo).
4. Eu escolho o modelo a partir desse relatório. Deixar o modelo configurável em `config.yaml`.

### Notas sobre o OpenRouter

- Usar o SDK `openai` com `base_url="https://openrouter.ai/api/v1"`.
- **Só serão aceitos modelos que suportem entrada de PDF e structured outputs** (`response_format` com `json_schema`). Não implementar fallbacks (extração local de texto, OCR próprio, JSON via prompt).
- **Consultar a documentação atual do OpenRouter** sobre envio de PDF e structured outputs, sem assumir nada de memória.
- Na inicialização, verificar pela API de modelos do OpenRouter se cada modelo configurado suporta os dois recursos, e recusar com erro claro os que não suportarem.
- Prova e espelho vão na **mesma requisição** (dois PDFs).

## 7. Etapa 5 — Extração em lote → `dataset.csv`

- Rodar o modelo escolhido em todas as provas pareadas.
- Cache por `(modelo, sha256 do PDF, versão do prompt)`. Rodar de novo não deve gerar custo.
- Itens que falharem no schema depois dos retries vão para `review_queue.csv` e ficam fora do dataset.
- CSV em UTF-8 com quoting correto (os enunciados têm quebras de linha, aspas e vírgulas).
- Resumo ao final: provas processadas, questões extraídas, falhas, custo total.

## 8. Etapa 6 — Parquet → Hugging Face

- Converter para Parquet. Em `criteria`, decidir comigo entre lista de structs nativa ou string JSON.
- Gerar um **dataset card** (README.md) com fontes, schema, explicação de `answer_type` (respostas geradas por LLM precisam estar claramente sinalizadas), modelo e versão do prompt usados e limitações conhecidas.
- Subir com `huggingface_hub`. Token via `HF_TOKEN`, nunca no código.

## 9. Fora do escopo agora (não implementar)

- Golden set anotado e métricas de precisão/recall dos critérios.
- Validações de conteúdo (ex.: soma dos pontos == nota total).
- Benchmark: modelos respondendo às provas + LLM-as-a-judge corrigindo pelos `criteria`. O schema atual (`task_uid`, `grupo_protecao`, `criteria`) já foi pensado para isso.

---

## 10. Como quero que você trabalhe

1. **Antes de codar**, leia este documento inteiro e me pergunte sobre os itens `<<PREENCHER>>` e sobre qualquer ambiguidade.
2. Proponha um plano em fases e espere minha aprovação. Comece pelo esqueleto + `CLAUDE.md` + `DECISOES.md` + leitura das pastas + schema Pydantic + **um par prova/espelho de ponta a ponta** (gerando as linhas no CSV) antes de escalar.
3. Escreva testes (pytest) para o schema, o `task_uid` e o pareamento, usando alguns dos PDFs reais copiados para `tests/fixtures/`.
4. Configuração via `.env` + `config.yaml`. Nada de chaves no código.
5. **Registro de decisões:** crie um arquivo `DECISOES.md` na raiz e registre nele cada decisão tomada (data, decisão, motivo), atualizando ao fim de cada fase. **Não escreva decisões no `CLAUDE.md`.** O `CLAUDE.md` contém só as convenções do projeto e uma referência explícita a `DECISOES.md`, para que ele seja lido no início de cada sessão.