"""Relatório de comparação lado a lado dos modelos (PROJETO.md, seção 6, passo 3).

Gera output/relatorio_comparacao.html, usando só os caches válidos (mesmo critério do export):
- métricas por modelo: validade (com e sem retry), questões, critérios, custo e latência;
- por prova: links para os PDFs originais e, por questão, a extração de cada modelo;
- sinais de revisão humana:
  * critérios com pouca sobreposição de palavras com o texto do espelho (5.2);
  * proporção espelho x gerada e discordância entre modelos sobre a mesma questão (5.3).

Nenhuma chamada de API. Os PDFs são lidos só para extrair o texto do espelho.
"""

from __future__ import annotations

import argparse
import html
import os
from urllib.parse import quote
import re
from pathlib import Path

import yaml
from pypdf import PdfReader

from extraction.run import _cache_valido, _caminho_cache, _ler_cache
from extraction.schema import task_uid
import json

LIMITE_SOBREPOSICAO = 0.5  # abaixo disso, o critério é marcado para revisão
PALAVRA = re.compile(r"\w+")


def palavras(texto: str) -> set[str]:
    return {p for p in PALAVRA.findall(texto.lower()) if len(p) >= 3}


def sobreposicao(descricao: str, palavras_espelho: set[str]) -> float:
    pal = palavras(descricao)
    if not pal:
        return 1.0
    return len(pal & palavras_espelho) / len(pal)


def texto_pdf(caminho: Path) -> str:
    return "\n".join((p.extract_text() or "") for p in PdfReader(str(caminho)).pages)


def carregar(cfg: dict) -> dict:
    saida = Path(cfg["paths"]["saida"])
    raiz = Path(cfg["paths"]["entrada_pdfs"]).resolve()
    versao = cfg["extraction"]["prompt_version"]
    modelos = cfg["extraction"]["models"]
    pares = [json.loads(l) for l in Path(cfg["paths"]["pairs_jsonl"]).read_text(encoding="utf-8").splitlines() if l.strip()]

    espelhos: dict[str, set[str]] = {}
    registros: dict[tuple[str, str], dict | None] = {}
    for par in pares:
        shas = [p["sha256"] for p in par["pdfs"]]
        pdf_espelho = next(p for p in par["pdfs"] if p["papel"] in ("espelho", "prova_e_espelho"))
        espelhos[par["exam_id"]] = palavras(texto_pdf(raiz / pdf_espelho["path"]))
        for m in modelos:
            c = _caminho_cache(Path(cfg["paths"].get("cache_raiz", saida)), m, par["exam_id"])
            registros[(m, par["exam_id"])] = (
                _ler_cache(c) if _cache_valido(c, m, versao, shas, par["prova_sha256"]) else None
            )
    return {"pares": pares, "modelos": modelos, "espelhos": espelhos, "registros": registros, "raiz": raiz, "saida": saida}


def _questoes(dados: dict, par: dict) -> dict[tuple[str, int | None], dict]:
    """Questões do cache indexadas por (tipo, número), com o task_uid calculado."""
    saida = {}
    for q in dados["resultado"]["questoes"]:
        if q["status"] != "ok":
            continue
        chave = (q["question_type"], q["question_num"])
        q = dict(q, task_uid=task_uid(par["prova_sha256"], q["question_type"], q["question_num"]))
        saida[chave] = q
    return saida


def metricas(ctx: dict) -> dict[str, dict]:
    out = {}
    for m in ctx["modelos"]:
        validos = [(p, ctx["registros"][(m, p["exam_id"])]) for p in ctx["pares"] if ctx["registros"][(m, p["exam_id"])]]
        tent = [d["meta"].get("tentativas", 1) for _, d in validos]
        custo = sum(d["meta"]["usage"]["cost"] for _, d in validos)
        lat = [d["meta"]["latencia_s"] for _, d in validos if "latencia_s" in d["meta"]]
        questoes = pecas = criterios = gerada = baixos = 0
        for par, d in validos:
            for q in _questoes(d, par).values():
                questoes += 1
                pecas += q["question_type"] == "peca_pratica"
                gerada += q["answer_type"] == "gerada"
                criterios += len(q["criteria"])
                for c in q["criteria"]:
                    if sobreposicao(c["descricao"], ctx["espelhos"][par["exam_id"]]) < LIMITE_SOBREPOSICAO:
                        baixos += 1
        out[m] = {
            "pares_total": len(ctx["pares"]),
            "pares_validos": len(validos),
            "sem_retry": sum(1 for t in tent if t == 1),
            "com_retry": sum(1 for t in tent if t > 1),
            "questoes": questoes,
            "pecas": pecas,
            "criterios": criterios,
            "criterios_por_questao": round(criterios / questoes, 2) if questoes else 0,
            "espelho": questoes - gerada,
            "gerada": gerada,
            "criterios_baixa_sobreposicao": baixos,
            "custo_total": custo,
            "custo_por_prova": custo / len(validos) if validos else 0,
            "latencia_media_s": round(sum(lat) / len(lat), 2) if lat else None,
        }
    return out


def _discordancias(ctx: dict) -> list[dict]:
    """Questões em que os modelos divergem sobre `espelho` x `gerada`."""
    achados = []
    for p in ctx["pares"]:
        por_modelo = {}
        for m in ctx["modelos"]:
            d = ctx["registros"][(m, p["exam_id"])]
            if d:
                por_modelo[m] = _questoes(d, p)
        chaves = set().union(*(set(v) for v in por_modelo.values())) if por_modelo else set()
        for chave in sorted(chaves, key=lambda c: (c[0], c[1] or 0)):
            tipos = {m: por_modelo[m][chave]["answer_type"] for m in por_modelo if chave in por_modelo[m]}
            if len(set(tipos.values())) > 1:
                achados.append({"exam_id": p["exam_id"], "questao": chave, "tipos": tipos})
    return achados


def _fmt(v) -> str:
    return "n/d" if v is None else f"{v:.6f}" if isinstance(v, float) else str(v)


def _html(ctx: dict, met: dict[str, dict], disc: list[dict]) -> str:
    e = html.escape
    L = []
    L.append("<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'>")
    L.append("<title>Comparação de modelos</title><style>")
    L.append("body{font-family:system-ui,sans-serif;margin:24px;color:#222;max-width:1200px}"
             "table{border-collapse:collapse;margin:8px 0}td,th{border:1px solid #ccc;padding:4px 8px;vertical-align:top;font-size:14px}"
             "th{background:#f3f3f3}.alerta{background:#fff3cd}.baixo{background:#f8d7da}"
             "details{margin:4px 0}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;font-size:13px}")
    L.append("</style></head><body>")
    L.append("<h1>Comparação de modelos: piloto</h1>")
    L.append("<p>O relatório usa as extrações em cache desta amostra. "
             "A latência é <b>n/d</b> quando o cache foi gravado antes da medição.</p>")

    L.append("<h2>Métricas por modelo</h2><table><tr><th>Métrica</th>")
    for m in ctx["modelos"]:
        L.append(f"<th>{e(m)}</th>")
    L.append("</tr>")
    linhas = [
        ("Pares válidos", lambda x: f"{x['pares_validos']} de {x['pares_total']}"),
        ("Válidos sem retry", lambda x: x["sem_retry"]),
        ("Válidos após retry", lambda x: x["com_retry"]),
        ("Questões", lambda x: x["questoes"]),
        ("Peças práticas", lambda x: x["pecas"]),
        ("Critérios", lambda x: x["criterios"]),
        ("Critérios por questão", lambda x: x["criterios_por_questao"]),
        ("Resposta `espelho`", lambda x: x["espelho"]),
        ("Resposta `gerada`", lambda x: x["gerada"]),
        ("Critérios com baixa sobreposição com o espelho", lambda x: x["criterios_baixa_sobreposicao"]),
        ("Custo total (USD)", lambda x: _fmt(x["custo_total"])),
        ("Custo médio por prova (USD)", lambda x: _fmt(x["custo_por_prova"])),
        ("Latência média por prova (s)", lambda x: _fmt(x["latencia_media_s"])),
    ]
    for nome, f in linhas:
        L.append(f"<tr><th>{e(nome)}</th>")
        for m in ctx["modelos"]:
            L.append(f"<td>{e(str(f(met[m])))}</td>")
        L.append("</tr>")
    L.append("</table>")

    L.append(f"<h2>Discordância espelho × gerada: {len(disc)} questão(ões)</h2>")
    if disc:
        L.append("<p class='alerta'>Quando um modelo marca <code>gerada</code> e outro acha resposta no espelho, "
                 "é sinal de erro (spec 5.3). Revisar estas questões.</p><table><tr><th>Prova</th><th>Questão</th><th>Tipos por modelo</th></tr>")
        for d in disc:
            tipo, num = d["questao"]
            rotulo = "peça prática" if tipo == "peca_pratica" else f"questão {num}"
            tipos = "; ".join(f"{m}: {t}" for m, t in d["tipos"].items())
            L.append(f"<tr><td>{e(d['exam_id'])}</td><td>{e(rotulo)}</td><td>{e(tipos)}</td></tr>")
        L.append("</table>")
    else:
        L.append("<p>Nenhuma divergência entre os modelos.</p>")

    for p in ctx["pares"]:
        L.append(f"<h2>Prova {e(p['exam_id'])}</h2><p>PDFs originais: ")
        for pdf in p["pdfs"]:
            href = e(quote(Path(os.path.relpath(ctx["raiz"] / pdf["path"], ctx["saida"])).as_posix()))
            L.append(f"<a href='{href}'>{e(pdf['papel'])} ({pdf['paginas']} págs)</a> &nbsp; ")
        L.append("</p>")

        validos = {m: ctx["registros"][(m, p["exam_id"])] for m in ctx["modelos"] if ctx["registros"][(m, p["exam_id"])]}
        if not validos:
            L.append("<p class='alerta'>Nenhum modelo gerou extração válida para esta prova.</p>")
            continue

        L.append("<table><tr><th>Campo</th>" + "".join(f"<th>{e(m)}</th>" for m in validos) + "</tr>")
        for campo in ("banca", "cargo", "ano", "exam_edition", "num_questions"):
            valores = {m: d["resultado"][campo] for m, d in validos.items()}
            diverge = len({str(v) for v in valores.values()}) > 1
            cls = " class='alerta'" if diverge else ""
            L.append(f"<tr><th>{e(campo)}</th>" + "".join(f"<td{cls}>{e(str(valores[m]))}</td>" for m in validos) + "</tr>")
        L.append("</table>")

        por_modelo = {m: _questoes(d, p) for m, d in validos.items()}
        chaves = sorted(set().union(*(set(v) for v in por_modelo.values())), key=lambda c: (c[0], c[1] or 0))
        L.append("<table><tr><th>Questão</th>" + "".join(f"<th>{e(m)}</th>" for m in validos) + "</tr>")
        for chave in chaves:
            tipo, num = chave
            rotulo = "peça prática" if tipo == "peca_pratica" else f"questão {num}"
            L.append(f"<tr><th>{e(rotulo)}</th>")
            tipos = {m: por_modelo[m][chave]["answer_type"] for m in validos if chave in por_modelo[m]}
            diverge = len(set(tipos.values())) > 1
            for m in validos:
                q = por_modelo[m].get(chave)
                if not q:
                    L.append("<td class='alerta'>ausente</td>")
                    continue
                cls = " class='alerta'" if diverge else ""
                L.append(f"<td{cls}>{e(q['subject'])}<br>{e(q['answer_type'])} · {len(q['criteria'])} critérios</td>")
            L.append("</tr>")
        L.append("</table>")

        for chave in chaves:
            tipo, num = chave
            rotulo = "Peça prática" if tipo == "peca_pratica" else f"Questão {num}"
            L.append(f"<details><summary>{e(rotulo)}: enunciado, critérios e resposta por modelo</summary>")
            for m in validos:
                q = por_modelo[m].get(chave)
                if not q:
                    L.append(f"<p><b>{e(m)}</b>: ausente</p>")
                    continue
                L.append(f"<p><b>{e(m)}</b></p><pre>{e(q['statement'])}</pre><ul>")
                for c in q["criteria"]:
                    s = sobreposicao(c["descricao"], p_espelho(ctx, p))
                    cls = " class='baixo'" if s < LIMITE_SOBREPOSICAO else ""
                    pontos = "null" if c["pontos"] is None else c["pontos"]
                    L.append(f"<li{cls}>[{e(c['id'])}] <i>{e(c['tipo'])}</i>, pontos {pontos}, "
                             f"sobreposição {s:.0%}: {e(c['descricao'])}</li>")
                L.append("</ul>")
                L.append(f"<details><summary>resposta ({e(q['answer_type'])})</summary><pre>{e(q['answer'])}</pre></details>")
            L.append("</details>")
    L.append("</body></html>")
    return "\n".join(L)


def p_espelho(ctx: dict, par: dict) -> set[str]:
    return ctx["espelhos"][par["exam_id"]]


def main() -> None:
    ap = argparse.ArgumentParser(description="Relatório de comparação lado a lado dos modelos.")
    ap.add_argument("--config", default="config.yaml")
    args = ap.parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    gerar_relatorio(cfg)


def gerar_relatorio(cfg: dict) -> None:
    ctx = carregar(cfg)
    met = metricas(ctx)
    disc = _discordancias(ctx)
    destino = Path(cfg["paths"]["saida"]) / "relatorio_comparacao.html"
    destino.write_text(_html(ctx, met, disc), encoding="utf-8")
    for m, x in met.items():
        print(f"{m}: pares {x['pares_validos']}/{x['pares_total']} | questões {x['questoes']} | "
              f"gerada {x['gerada']} | baixa sobreposição {x['criterios_baixa_sobreposicao']} | custo {x['custo_total']:.6f}")
    print(f"discordâncias espelho x gerada: {len(disc)}")
    print(f"relatório: {destino}")


if __name__ == "__main__":
    main()
