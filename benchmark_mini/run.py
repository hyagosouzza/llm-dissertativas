"""Benchmark mini. RASCUNHO DESCARTÁVEL: fica fora de src/ e não é usado pelo pipeline.

- Candidato: anthropic/claude-haiku-5.5 responde às questões do dataset gerado por ele mesmo.
  Recebe só o enunciado.
- Juiz: google/gemini-3.1-pro-preview corrige cada critério contra a resposta padrão do espelho.
- Resultado: "segundo o juiz". Não há correção humana (decisão registrada em DECISOES.md).

Uso: uv run python benchmark_mini/run.py
Saída: benchmark_mini/out/ (respostas, correções em JSON e resultado.md). Cache por task_uid.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
from openai import OpenAI

RAIZ = Path(__file__).resolve().parents[1]
DATASET = RAIZ / "output/final/dataset_anthropic__claude-haiku-5.5.parquet"
OUT = Path(__file__).resolve().parent / "out"
CANDIDATO = "anthropic/claude-haiku-5.5"
JUIZ = "google/gemini-3.1-pro-preview"

SYSTEM_CANDIDATO = (
    "Você é um candidato em prova discursiva de concurso jurídico brasileiro. "
    "Responda à questão de forma completa e técnica."
)

SCHEMA_JUIZ = {
    "type": "object",
    "properties": {
        "avaliacoes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "atendido": {"type": "boolean"},
                    "justificativa": {"type": "string"},
                },
                "required": ["id", "atendido", "justificativa"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["avaliacoes"],
    "additionalProperties": False,
}


def carregar_env() -> None:
    caminho = RAIZ / ".env"
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if linha and not linha.startswith("#") and "=" in linha:
            chave, valor = linha.split("=", 1)
            os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


def cliente() -> OpenAI:
    carregar_env()
    return OpenAI(base_url="https://openrouter.ai/api/v1", api_key=os.environ["OPENROUTER_API_KEY"])


def custo(resp) -> float:
    return float(getattr(resp.usage, "cost", 0) or 0)


def responder(cli: OpenAI, enunciado: str) -> tuple[str, float]:
    resp = cli.chat.completions.create(
        model=CANDIDATO,
        messages=[
            {"role": "system", "content": SYSTEM_CANDIDATO},
            {"role": "user", "content": enunciado},
        ],
        temperature=0,
    )
    return resp.choices[0].message.content or "", custo(resp)


def prompt_juiz(enunciado: str, criterios: list[dict], padrao: str, resposta: str) -> str:
    lista = "\n".join(
        f"- id {c['id']} (tipo {c['tipo']}, pontos {c['pontos']}): {c['descricao']}" for c in criterios
    )
    return f"""Você é um examinador de prova discursiva jurídica. Corrija a RESPOSTA CANDIDATA com base nos CRITÉRIOS.

REGRAS
- Para critérios de tipo "pontuacao": atendido = true se a resposta cumpre o critério, mesmo com outras palavras.
- Para critérios de tipo "reprovacao": atendido = true se a condição de reprovação NÃO ocorre na resposta; false se ela ocorre.
- Use a RESPOSTA PADRÃO como referência do que está correto. Não aceite afirmações que a contradigam.
- Justifique cada critério em uma frase.
- Responda somente com o JSON do schema, com uma avaliação por critério.

ENUNCIADO
{enunciado}

CRITÉRIOS
{lista}

RESPOSTA PADRÃO (espelho)
{padrao}

RESPOSTA CANDIDATA
{resposta}
"""


def corrigir(cli: OpenAI, enunciado: str, criterios: list[dict], padrao: str, resposta: str) -> tuple[dict, float]:
    resp = cli.chat.completions.create(
        model=JUIZ,
        messages=[{"role": "user", "content": prompt_juiz(enunciado, criterios, padrao, resposta)}],
        response_format={"type": "json_schema", "json_schema": {"name": "correcao", "strict": True, "schema": SCHEMA_JUIZ}},
        temperature=0,
        max_tokens=3000,  # teto de saída: sem ele o pedido reserva até 65k tokens e a chave com limite falha (402)
    )
    bruto = resp.choices[0].message.content or ""
    dados = json.loads(bruto)
    return dados, custo(resp)


def criterios_de(linha) -> list[dict]:
    return [
        {"id": str(c["id"]), "tipo": c["tipo"], "descricao": c["descricao"], "pontos": c["pontos"]}
        for c in list(linha["criteria"])
    ]


def gerar_respostas(cli: OpenAI, df: pd.DataFrame) -> float:
    pasta = OUT / "respostas"
    pasta.mkdir(parents=True, exist_ok=True)
    total = 0.0
    for _, linha in df.iterrows():
        caminho = pasta / f"{linha['task_uid']}.json"
        if caminho.exists():
            continue
        resposta, c = responder(cli, linha["statement"])
        total += c
        caminho.write_text(json.dumps({"resposta": resposta, "custo": c}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[resposta] {linha['task_uid']} custo={c:.6f}")
    return total


def gerar_correcoes(cli: OpenAI, df: pd.DataFrame, limite: int | None = None) -> float:
    pasta_resp = OUT / "respostas"
    pasta = OUT / "correcoes"
    pasta.mkdir(parents=True, exist_ok=True)
    total = 0.0
    feitas = 0
    for _, linha in df.iterrows():
        caminho = pasta / f"{linha['task_uid']}.json"
        if caminho.exists():
            continue
        if limite is not None and feitas >= limite:
            print(f"limite de {limite} correções atingido nesta execução; o restante fica para a próxima")
            break
        feitas += 1
        resposta = json.loads((pasta_resp / f"{linha['task_uid']}.json").read_text(encoding="utf-8"))["resposta"]
        criterios = criterios_de(linha)
        dados, c = corrigir(cli, linha["statement"], criterios, linha["answer"], resposta)
        total += c
        caminho.write_text(json.dumps({"avaliacoes": dados["avaliacoes"], "custo": c}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[correção] {linha['task_uid']} critérios={len(criterios)} custo={c:.6f}")
    return total


def resumo(df: pd.DataFrame) -> str:
    linhas = ["# Benchmark mini: segundo o juiz", "",
              f"Candidato: `{CANDIDATO}` · Juiz: `{JUIZ}` · Sem correção humana.", "",
              "| Prova | Questão | Critérios de pontuação atendidos | Reprovações acionadas |",
              "|---|---|---|---|"]
    tot = {}
    for _, linha in df.iterrows():
        arq = OUT / "correcoes" / f"{linha['task_uid']}.json"
        if not arq.exists():
            continue
        avs = json.loads(arq.read_text(encoding="utf-8"))["avaliacoes"]
        crit = {c["id"]: c for c in criterios_de(linha)}
        pont = [a for a in avs if a["id"] in crit and crit[a["id"]]["tipo"] == "pontuacao"]
        rep = [a for a in avs if a["id"] in crit and crit[a["id"]]["tipo"] == "reprovacao" and not a["atendido"]]
        ok = sum(a["atendido"] for a in pont)
        faltando = len(crit) - len({a["id"] for a in avs})
        rotulo = "peça prática" if linha["question_type"] == "peca_pratica" else f"questão {linha['question_num']}"
        nota = f"{ok}/{len(pont)}" + (f" (faltam {faltando} avaliações)" if faltando else "")
        linhas.append(f"| {linha['exam_edition']} | {rotulo} | {nota} | {len(rep)} |")
        t = tot.setdefault(linha["question_type"], [0, 0, 0])
        t[0] += ok
        t[1] += len(pont)
        t[2] += len(rep)
    linhas += ["", "## Totais por tipo", "", "| Tipo | Critérios atendidos | Reprovações acionadas |", "|---|---|---|"]
    for tipo, (ok, n, rep) in tot.items():
        linhas.append(f"| {tipo} | {ok}/{n} ({(ok / n if n else 0):.0%}) | {rep} |")
    pontos = sum(1 for _, l in df.iterrows() for c in criterios_de(l) if c["pontos"] is not None)
    linhas += ["", f"Critérios com `pontos` preenchido no dataset: {pontos}. "
               "A nota ponderada não é calculada, porque os pontos não estão disponíveis."]
    return "\n".join(linhas) + "\n"


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Benchmark mini (descartável).")
    ap.add_argument("--limite", type=int, default=None, help="máximo de correções nesta execução (controle de custo)")
    args = ap.parse_args()
    df = pd.read_parquet(DATASET)
    print(f"questões: {len(df)}")
    cli = cliente()
    c1 = gerar_respostas(cli, df)
    c2 = gerar_correcoes(cli, df, args.limite)
    OUT.mkdir(parents=True, exist_ok=True)
    texto = resumo(df)
    (OUT / "resultado.md").write_text(texto, encoding="utf-8")
    print(texto)
    print(f"custo desta execução: {c1 + c2:.6f} USD")


if __name__ == "__main__":
    main()
