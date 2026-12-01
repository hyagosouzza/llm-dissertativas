"""Cliente OpenRouter (API compatível com OpenAI) para extração estruturada de PDFs.

Documentação consultada em 2026-11-24:
- PDF: content part {"type": "file", "file": {"filename", "file_data": "data:application/pdf;base64,..."}}
- structured outputs: response_format {"type": "json_schema", "json_schema": {"name", "strict": true, "schema"}}
- custo: usage.cost na própria resposta
"""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path

from openai import OpenAI
from pydantic import ValidationError

from extraction.schema import ProvaExtraida, json_schema

BASE_URL = "https://openrouter.ai/api/v1"


class ModeloNaoSuportado(RuntimeError):
    pass


class ErroInfra(RuntimeError):
    """Falha de rede, API ou resposta vazia. Não é erro de schema. Carrega o custo já gasto."""

    def __init__(self, msg: str, usage: dict | None = None):
        super().__init__(msg)
        self.usage = usage or {"prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0}


class ExtracaoFalhou(ValueError):
    """Schema inválido após todas as tentativas. Carrega o custo já gasto."""

    def __init__(self, msg: str, usage: dict, tentativas: int):
        super().__init__(msg)
        self.usage = usage
        self.tentativas = tentativas


RAIZ = Path(__file__).resolve().parents[2]


def carregar_env(caminho: Path = RAIZ / ".env") -> None:
    """Lê pares CHAVE=valor do .env para o ambiente. Não sobrescreve variáveis já definidas."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        chave, valor = linha.split("=", 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


def build_client() -> OpenAI:
    carregar_env()
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY não definida (ver .env.example)")
    return OpenAI(base_url=BASE_URL, api_key=key)


def verificar_modelos(client: OpenAI, modelos: list[str]) -> None:
    """Recusa com erro claro modelos sem entrada de PDF ou sem structured outputs."""
    import httpx

    r = httpx.get(
        f"{BASE_URL}/models",
        headers={"Authorization": f"Bearer {client.api_key}"},
        timeout=30,
    )
    r.raise_for_status()
    catalogo = {m["id"]: m for m in r.json()["data"]}
    problemas = []
    for mid in modelos:
        m = catalogo.get(mid)
        if m is None:
            problemas.append(f"{mid}: não encontrado no OpenRouter")
            continue
        params = m.get("supported_parameters", [])
        modal = m.get("architecture", {}).get("input_modalities", [])
        if "file" not in modal:
            problemas.append(f"{mid}: sem entrada de arquivo (modalidades {modal})")
        if "response_format" not in params or "structured_outputs" not in params:
            problemas.append(f"{mid}: sem structured_outputs/response_format")
    if problemas:
        raise ModeloNaoSuportado("; ".join(problemas))


def _pdf_part(path: Path, indice: int) -> dict:
    data = base64.b64encode(path.read_bytes()).decode()
    # Nome genérico: não usamos o nome real do arquivo como metadado.
    return {
        "type": "file",
        "file": {
            "filename": f"documento_{indice + 1}.pdf",
            "file_data": f"data:application/pdf;base64,{data}",
        },
    }


def _texto_papeis(papeis: list[str]) -> str:
    """Papéis já definidos pelo pareamento (pelo nome do arquivo, sem metadados)."""
    if papeis == ["prova_e_espelho"]:
        return "Documento recebido: documento_1.pdf. Ele contém a prova e o espelho juntos."
    linhas = [f"- documento_{i + 1}.pdf é a {p}" for i, p in enumerate(papeis)]
    return "Documentos recebidos:\n" + "\n".join(linhas)


def extrair(
    client: OpenAI,
    modelo: str,
    prompt: str,
    pdfs: list[Path],
    papeis: list[str],
    max_retries: int = 2,
) -> tuple[ProvaExtraida, dict, int]:
    """Retorna (resultado validado, usage com custo, tentativas).

    `papeis` vem do pareamento: ["prova", "espelho"] ou ["prova_e_espelho"].
    Erros de validação Pydantic voltam ao modelo como mensagem, até max_retries.
    """
    conteudo = [{"type": "text", "text": _texto_papeis(papeis)}]
    conteudo += [_pdf_part(p, i) for i, p in enumerate(pdfs)]
    mensagens = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": conteudo},
    ]
    schema = {
        "type": "json_schema",
        "json_schema": {"name": "extracao_prova", "strict": True, "schema": json_schema()},
    }
    usage_total = {"prompt_tokens": 0, "completion_tokens": 0, "cost": 0.0}
    erro_ultimo = None
    for tentativa in range(max_retries + 1):
        try:
            resp = client.chat.completions.create(
                model=modelo,
                messages=mensagens,
                response_format=schema,
                temperature=0,
            )
        except Exception as e:
            raise ErroInfra(f"{type(e).__name__}: {str(e)[:300]}", usage_total) from e
        if not resp.choices:
            raise ErroInfra("resposta sem choices", usage_total)
        u = resp.usage
        if u is not None:
            usage_total["prompt_tokens"] += u.prompt_tokens or 0
            usage_total["completion_tokens"] += u.completion_tokens or 0
            usage_total["cost"] += float(getattr(u, "cost", 0) or 0)
        bruto = resp.choices[0].message.content
        if not bruto:  # conteúdo ausente é falha de API, não de schema
            raise ErroInfra("resposta sem conteúdo", usage_total)
        try:
            return ProvaExtraida.model_validate(json.loads(bruto)), usage_total, tentativa + 1
        except (json.JSONDecodeError, ValidationError) as e:
            erro_ultimo = str(e)
            mensagens.append({"role": "assistant", "content": bruto})
            mensagens.append({
                "role": "user",
                "content": "A saída não respeita o schema. Corrija e responda de novo "
                           f"apenas com o JSON válido. Erro:\n{erro_ultimo[:2000]}",
            })
    raise ExtracaoFalhou(
        f"schema inválido após {max_retries + 1} tentativas: {erro_ultimo[:500]}",
        usage_total,
        max_retries + 1,
    )
