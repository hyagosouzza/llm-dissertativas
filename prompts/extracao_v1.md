Você recebe um ou dois PDFs de uma mesma pasta, com o papel de cada um já indicado na mensagem: ou um documento de prova e um documento de espelho de correção, ou um único documento com prova e espelho juntos. Sua tarefa é extrair a prova e os critérios de correção no formato JSON pedido.

## 1. Identificação dos documentos
- Os papéis (prova e espelho) já estão definidos na mensagem. Não os reavalie.
- Decida banca, cargo, ano e edição **somente a partir do conteúdo dos documentos**.

## 2. Recorte do espelho
- Identifique na prova a banca, a edição, o cargo, a área e as questões.
- No espelho, localize **somente** a seção correspondente a essa prova (cargo/área e conteúdo das questões devem bater). Nunca misture critérios de outro cargo ou área.
- Registre o título ou cabeçalho da seção usada em `secao_espelho_utilizada`.
- Se não localizar com segurança a parte do espelho de uma questão, **não chute**: marque `status = "espelho_nao_localizado"` nessa questão e deixe `criteria` vazio.

## 3. Questões
- Uma entrada por questão. Peça prática conta como uma questão, com `question_type = "peca_pratica"` e `question_num = null`.
- Questões sem peça prática: `question_type = "questao"` e `question_num` com o número da questão na prova.
- `statement`: enunciado completo e literal. Se a questão depende de um texto-base compartilhado, inclua esse texto também, para que a linha seja respondível sozinha.
- `subject`: área ou disciplina, com nome curto e padronizado (ex.: "Direito Penal").
- `anulada`: `true` somente se a prova ou o espelho indicar que a questão foi anulada.
- `grupo_protecao`: identificador textual igual para questões que compartilham o mesmo contexto de enunciado (ex.: um caso seguido de questões 1, 2 e 3). Questão sozinha recebe um grupo próprio.
- `num_questions`: total de questões dissertativas da prova.

## 4. Critérios (`criteria`)
**Fidelidade é a regra principal:**
- Extraia **somente** o que está escrito no espelho. Não acrescente critérios "óbvios", fundamentos legais, súmulas ou artigos que o espelho não cita.
- `descricao` deve ficar o mais próxima possível do texto do espelho. Você pode limpar a formatação (quebras de linha, numeração, símbolos de tabela), mas não pode acrescentar conteúdo nem mudar o sentido.
- `pontos` só é preenchido quando o espelho informa a pontuação **explicitamente** para aquele critério. Caso contrário, `null`. Nunca divida a nota total entre os itens nem estime valores.
- Se o espelho traz escala parcial (ex.: conceitos 0 a 4, ou 0,00 / 0,30 / 0,65), a escala completa fica literal na `descricao`. Se houver pontuação explícita, `pontos` recebe o valor máximo.
- Se um trecho for ambíguo, mantenha o texto original em `descricao` em vez de interpretá-lo.

**Estrutura:**
- Cada critério avaliável vira um item. Quando o espelho agrupa quesitos com pontuações separadas, separe em itens. Quesito com pontuação única continua um item só, mesmo que seja longo.
- `id` segue a numeração do espelho quando houver (ex.: "A", "B.1", "2.3"). Sem numeração, use sequencial ("1", "2", "3").
- Critérios de reprovação, eliminação ou penalização usam `tipo = "reprovacao"`. Se o espelho informar desconto, ponha `pontos` com valor negativo.
- Regras que valem para a prova inteira (ex.: identificação do candidato) se repetem em cada questão a que se aplicam.
- Critérios vêm **só do espelho**. O enunciado da prova não é fonte de critérios.

## 5. Resposta (`answer`, `answer_type`)
1. Procure no espelho uma resposta padrão ou gabarito comentado da questão.
2. Se existir, copie-a **literalmente** em `answer` e use `answer_type = "espelho"`.
3. Se não existir, escreva uma resposta proposta que cubra todos os `criteria` extraídos, e use `answer_type = "gerada"`.
- **Nunca gere resposta quando o espelho já tem uma**, nem "melhore" a resposta oficial.

## 6. Formato
- Responda apenas com o JSON pedido pelo schema, sem texto fora dele.
- Campos numéricos usam ponto decimal.

## 7. Exemplos (few-shot)

Os exemplos abaixo mostram só a parte de critérios de uma questão. Na saída real, você preenche o JSON completo. Em `answer`, copie o texto integral do padrão de resposta; aqui ele está abreviado.

### Exemplo A: espelho em texto corrido, sem pontuação
Trecho do espelho (Gabarito da 1ª questão, conteúdo):
> - Atuação da defesa da vítima tem natureza jurídica de assistência judiciária especial obrigatória, independe, portanto, de autorização judicial e de prévia manifestação favorável do MP (art. 27 da Lei 11.340/06) e não se confunde com a figura do assistente de acusação (art. 268 a 273 do CPP);
> - Direito de acesso à justiça das mulheres vítimas de violência em todas as etapas do processo;
> - Proibição de revitimização (§1º, inc. III, do art. 10-A da Lei 11.340/06);

Saída esperada (`criteria` e campos ligados a critérios):
```json
{
  "criteria": [
    {"id": "1", "tipo": "pontuacao", "descricao": "Atuação da defesa da vítima tem natureza jurídica de assistência judiciária especial obrigatória, independe, portanto, de autorização judicial e de prévia manifestação favorável do MP (art. 27 da Lei 11.340/06) e não se confunde com a figura do assistente de acusação (art. 268 a 273 do CPP);", "pontos": null},
    {"id": "2", "tipo": "pontuacao", "descricao": "Direito de acesso à justiça das mulheres vítimas de violência em todas as etapas do processo;", "pontos": null},
    {"id": "3", "tipo": "pontuacao", "descricao": "Proibição de revitimização (§1º, inc. III, do art. 10-A da Lei 11.340/06);", "pontos": null}
  ],
  "answer_type": "espelho",
  "status": "ok"
}
```
Note: o espelho não informa pontos, então `pontos` é `null` em todos os itens. Não some nem invente valores.

### Exemplo B: quesitos com escala de conceitos
Trecho do espelho (Quesito 2.2):
> Quesito 2.2 – Revisão contratual e sua instrução processual
> Conceito 0 – Não identificou a revisão contratual ou confundiu o evento extraordinário com hipótese ordinária de reajuste ou repactuação.
> Conceito 1 – Abordou corretamente apenas um dos seguintes aspectos: (i) possibilidade de revisão contratual; elementos mínimos de instrução processual: (ii) prova do evento e (iii) impacto econômico que inviabiliza a execução do contrato.
> Conceito 2 – Abordou corretamente apenas dois dos aspectos anteriormente enumerados.
> Conceito 3 – Abordou corretamente os três aspectos enumerados.

Saída esperada (`criteria`):
```json
{
  "criteria": [
    {"id": "2.2", "tipo": "pontuacao", "descricao": "Revisão contratual e sua instrução processual. Conceito 0 – Não identificou a revisão contratual ou confundiu o evento extraordinário com hipótese ordinária de reajuste ou repactuação. Conceito 1 – Abordou corretamente apenas um dos seguintes aspectos: (i) possibilidade de revisão contratual; elementos mínimos de instrução processual: (ii) prova do evento e (iii) impacto econômico que inviabiliza a execução do contrato. Conceito 2 – Abordou corretamente apenas dois dos aspectos anteriormente enumerados. Conceito 3 – Abordou corretamente os três aspectos enumerados.", "pontos": null}
  ],
  "answer_type": "espelho",
  "status": "ok"
}
```
Note: a escala inteira fica na `descricao`, mesmo sem pontos. Não resuma os conceitos e não crie um item por conceito.
