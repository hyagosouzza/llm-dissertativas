import pytest
from pydantic import ValidationError

from extraction.schema import CHAVE_PECA, ProvaExtraida, QuestaoExtraida, task_uid


def _questao(**kw):
    base = dict(
        question_num=1,
        question_type="questao",
        statement="Enunciado.",
        criteria=[{"id": "1", "tipo": "pontuacao", "descricao": "Item.", "pontos": 0.65}],
        answer="Resposta.",
        answer_type="espelho",
        subject="Direito Penal",
        anulada=False,
        grupo_protecao="g1",
        status="ok",
    )
    base.update(kw)
    return base


def _prova(questoes):
    return dict(
        banca="FGV",
        cargo="Juiz",
        ano=2021,
        exam_edition="Ed. X",
        num_questions=len(questoes),
        secao_espelho_utilizada="Seção única",
        questoes=questoes,
    )


def test_peca_pratica_com_numero_nulo_e_valida():
    q = QuestaoExtraida(**_questao(question_num=None, question_type="peca_pratica"))
    assert q.question_num is None


def test_peca_pratica_com_numero_e_invalida():
    with pytest.raises(ValidationError):
        QuestaoExtraida(**_questao(question_num=3, question_type="peca_pratica"))


def test_questao_sem_numero_e_invalida():
    with pytest.raises(ValidationError):
        QuestaoExtraida(**_questao(question_num=None, question_type="questao"))


def test_tipo_de_criterio_invalido():
    with pytest.raises(ValidationError):
        QuestaoExtraida(**_questao(criteria=[{"id": "1", "tipo": "outro", "descricao": "x", "pontos": None}]))


def test_campo_extra_e_rejeitado():
    with pytest.raises(ValidationError):
        QuestaoExtraida(**_questao(campo_inventado="x"))


def test_prova_completa_valida():
    p = ProvaExtraida(**_prova([_questao(), _questao(question_num=2)]))
    assert len(p.questoes) == 2


def test_task_uid_deterministico():
    a = task_uid("s1", "questao", 1)
    assert a == task_uid("s1", "questao", 1)


def test_task_uid_depende_do_hash_da_prova():
    assert task_uid("s1", "questao", 1) != task_uid("s2", "questao", 1)


def test_task_uid_distingue_questoes_e_peca():
    ids = {
        task_uid("s1", "questao", 1),
        task_uid("s1", "questao", 2),
        task_uid("s1", "peca_pratica", None),
    }
    assert len(ids) == 3
    assert CHAVE_PECA == "peca_pratica"


def test_status_ok_sem_criteria_e_invalido():
    with pytest.raises(ValidationError):
        QuestaoExtraida(**_questao(criteria=[]))


def test_espelho_nao_localizado_com_criteria_e_invalido():
    with pytest.raises(ValidationError):
        QuestaoExtraida(**_questao(status="espelho_nao_localizado"))


def test_espelho_nao_localizado_sem_criteria_e_valido():
    q = QuestaoExtraida(**_questao(status="espelho_nao_localizado", criteria=[]))
    assert q.status == "espelho_nao_localizado"


def test_num_questions_diferente_do_total_e_invalido():
    with pytest.raises(ValidationError):
        ProvaExtraida(**_prova([_questao()]) | {"num_questions": 2})


def test_questao_repetida_e_invalida():
    with pytest.raises(ValidationError):
        ProvaExtraida(**_prova([_questao(), _questao()]))
