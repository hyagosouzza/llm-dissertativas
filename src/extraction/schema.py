"""Schema Pydantic da extração (PROJETO.md, seção 5).

Dois níveis: a prova (cabeçalho) e a lista de questões. A validação é técnica
(formato), não de conteúdo jurídico.
"""

from __future__ import annotations

import hashlib
import json
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, model_validator

CHAVE_PECA = "peca_pratica"


class Criterio(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    tipo: Literal["pontuacao", "reprovacao"]
    descricao: str
    pontos: Optional[float]


class QuestaoExtraida(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_num: Optional[int]  # nulo para peça prática
    question_type: Literal["questao", "peca_pratica"]
    statement: str
    criteria: list[Criterio]
    answer: str
    answer_type: Literal["espelho", "gerada"]
    subject: str
    anulada: bool
    grupo_protecao: str
    status: Literal["ok", "espelho_nao_localizado"]

    @model_validator(mode="after")
    def _numero_coerente_com_tipo(self) -> "QuestaoExtraida":
        if self.question_type == "peca_pratica" and self.question_num is not None:
            raise ValueError("peca_pratica deve ter question_num nulo")
        if self.question_type == "questao" and self.question_num is None:
            raise ValueError("questao deve ter question_num preenchido")
        # Coerência status x conteúdo (spec 4.1 e 5.2): sinal de erro vai para retry.
        if self.status == "ok":
            if not self.statement.strip():
                raise ValueError("status ok exige statement não vazio")
            if not self.criteria:
                raise ValueError("status ok exige criteria não vazio")
            if not self.answer.strip():
                raise ValueError("status ok exige answer não vazio")
        elif self.criteria:
            raise ValueError("status espelho_nao_localizado exige criteria vazio")
        return self


class ProvaExtraida(BaseModel):
    model_config = ConfigDict(extra="forbid")

    banca: str
    cargo: str
    ano: int
    exam_edition: str
    num_questions: int
    secao_espelho_utilizada: str  # auditoria; não vai para o CSV
    questoes: list[QuestaoExtraida]

    @model_validator(mode="after")
    def _consistencia_da_prova(self) -> "ProvaExtraida":
        if self.num_questions != len(self.questoes):
            raise ValueError(
                f"num_questions={self.num_questions} difere do número de questões ({len(self.questoes)})"
            )
        chaves = [
            (q.question_type, q.question_num) for q in self.questoes
        ]
        repetidas = {c for c in chaves if chaves.count(c) > 1}
        if repetidas:
            raise ValueError(f"questões repetidas (tipo, número): {sorted(repetidas, key=str)}")
        return self


def task_uid(prova_sha256: str, question_type: str, question_num: Optional[int]) -> str:
    """ID determinístico da questão (PROJETO 5.4).

    Usa o sha256 do PDF da prova (ou do arquivo único) e a chave da questão:
    o número, ou `peca_pratica` quando não há número.
    """
    chave = str(question_num) if question_num is not None else CHAVE_PECA
    base = prova_sha256 + "#" + question_type + ":" + chave
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def json_schema() -> dict:
    """Schema para `response_format` (structured outputs, strict)."""
    return ProvaExtraida.model_json_schema()


def dumps(obj: BaseModel) -> str:
    return json.dumps(obj.model_dump(), ensure_ascii=False)
