"""Tests du workflow conversationnel de soutien contre le harcèlement scolaire.

Les effets externes sont mockés : les activités du plugin Mistral
(`mistralai_chat_parse`) et l'activité Gmail reçoivent des réponses fixes,
l'orchestration conversationnelle reste réelle.
"""

import asyncio
from datetime import timedelta
from typing import Any

import mistralai.workflows as workflows
import pytest
from mistralai.client.models import (
    AssistantMessage,
    ChatCompletionChoice,
    ChatCompletionResponse,
    UsageInfo,
)
from mistralai.workflows.core._events.event_activities import (
    _emit_task_completed,
    _emit_task_failed,
    _emit_task_in_progress,
    _emit_task_started,
)
from mistralai.workflows.testing import create_test_worker, wait_for_pending_inputs

from worker.workflows.soutien_harcelement import (
    SoutienHarcelementWorkflow,
    _bullets,
    _plan_markdown,
)

WORKFLOW_EXECUTION_TIMEOUT = timedelta(seconds=15)
CHAT_TIMEOUT = 10.0

PROFILE_JSON = {
    "resume": "Une élève de 4e subit des insultes répétées dans la cour depuis trois semaines.",
    "types_de_harcelement": ["verbal", "exclusion sociale"],
    "gravite": "elevee",
    "danger_immediat": False,
    "points_a_clarifier": [
        "Y a-t-il eu des menaces physiques ?",
        "Des captures d'écran existent-elles ?",
    ],
}

PLAN_JSON = {
    "synthese": "Situation de harcèlement verbal répété nécessitant une action rapide dans l'établissement.",
    "etapes_immediates": ["Écrire les faits par écrit avec les dates"],
    "demarches_etablissement": [
        "Rencontrer le professeur principal ou le référent harcèlement"
    ],
    "recours_exterieurs": ["Appeler le 3018"],
    "preuves_conserver": ["Captures d'écran horodatées"],
    "a_verifier": ["Le règlement intérieur de l'établissement"],
}

EMAIL_JSON = {
    "subject": "Récapitulatif de votre accompagnement",
    "plain_body": "Récapitulatif",
    "html_body": "<h2>Récapitulatif</h2>",
}

SENT_EMAILS: list[dict] = []


def _llm_response(payload: dict) -> ChatCompletionResponse:
    return ChatCompletionResponse(
        id="test",
        object="chat.completion",
        model="fake",
        created=0,
        usage=UsageInfo(prompt_tokens=1, total_tokens=1, completion_tokens=1),
        choices=[
            ChatCompletionChoice(
                index=0,
                finish_reason="stop",
                message=AssistantMessage(content=_json_dumps(payload)),
            )
        ],
    )


def _json_dumps(payload: dict) -> str:
    import json

    return json.dumps(payload, ensure_ascii=False)


@workflows.activity(name="mistralai_chat_parse")
async def fake_chat_parse(params: Any, response_format: Any) -> ChatCompletionResponse:
    system = (
        params["messages"][0]["content"]
        if isinstance(params, dict)
        else params.messages[0].content
    )
    if "analyste" in system:
        return _llm_response(PROFILE_JSON)
    if "conseiller" in system:
        return _llm_response(PLAN_JSON)
    return _llm_response(EMAIL_JSON)


@workflows.activity(name="envoyer-recapitulatif-gmail", retry_policy_max_attempts=1)
async def fake_send_email(
    to: list[str], subject: str, body: str, html_body: str
) -> dict:
    SENT_EMAILS.append(
        {"to": to, "subject": subject, "body": body, "html_body": html_body}
    )
    return {"id": "fake-message-id", "threadId": "fake-thread-id"}


def _chat_message(text: str) -> dict:
    return {"message": [{"type": "text", "text": text}]}


async def _submit(handle, payload: dict) -> None:
    pending = await wait_for_pending_inputs(
        handle, expected_count=1, timeout=CHAT_TIMEOUT
    )
    task_id = pending[0]["task_id"]
    await handle.execute_update(
        "__submit_input", {"task_id": task_id, "input": payload}
    )


def test_bullets_rend_une_puce_par_element() -> None:
    assert _bullets(["a", "b"]) == "- a\n- b"
    assert _bullets([]) == "- (aucune)"


def test_plan_markdown_contient_les_sections() -> None:
    from worker.workflows.soutien_harcelement import ActionPlan

    markdown = _plan_markdown(ActionPlan.model_validate(PLAN_JSON))
    for section in (
        "Cadre de votre situation",
        "Étapes immédiates",
        "Recours extérieurs",
        "3018",
    ):
        assert section in markdown


async def test_parcours_complet_avec_email(temporal_env) -> None:
    SENT_EMAILS.clear()
    async with create_test_worker(
        temporal_env,
        workflows=[SoutienHarcelementWorkflow],
        activities=[
            fake_chat_parse,
            fake_send_email,
            _emit_task_started,
            _emit_task_in_progress,
            _emit_task_completed,
            _emit_task_failed,
        ],
    ):
        handle = await temporal_env.client.start_workflow(
            "soutien-harcelement-scolaire",
            id="test-soutien-complet",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )

        await _submit(
            handle,
            _chat_message(
                "On m'insulte tous les jours dans la cour depuis trois semaines."
            ),
        )
        await _submit(
            handle,
            {
                "niveau_scolaire": "4e",
                "contexte": "Cour de récréation et couloirs",
                "adulte_informe": "non",
                "preuves": "Deux captures d'écran",
            },
        )
        await _submit(handle, _chat_message("Pas de menaces physiques."))
        await _submit(handle, {"choice": "oui"})
        await _submit(handle, {"destinataire": "famille@example.com", "copie": ""})
        await _submit(handle, {"choice": "envoyer"})

        result = await asyncio.wait_for(handle.result(), timeout=15)

    assert result["structuredContent"]["email_envoye"] is True
    assert len(SENT_EMAILS) == 1
    assert SENT_EMAILS[0]["to"] == ["famille@example.com"]
    assert "h2" in SENT_EMAILS[0]["html_body"]


async def test_parcours_sans_email(temporal_env) -> None:
    SENT_EMAILS.clear()
    async with create_test_worker(
        temporal_env,
        workflows=[SoutienHarcelementWorkflow],
        activities=[
            fake_chat_parse,
            fake_send_email,
            _emit_task_started,
            _emit_task_in_progress,
            _emit_task_completed,
            _emit_task_failed,
        ],
    ):
        handle = await temporal_env.client.start_workflow(
            "soutien-harcelement-scolaire",
            id="test-soutien-sans-email",
            task_queue="test-task-queue",
            execution_timeout=WORKFLOW_EXECUTION_TIMEOUT,
        )

        await _submit(handle, _chat_message("Situation difficile au collège."))
        await _submit(
            handle,
            {
                "niveau_scolaire": "6e",
                "contexte": "Cantine",
                "adulte_informe": "partiellement",
                "preuves": "",
            },
        )
        await _submit(handle, _chat_message("Passe."))
        await _submit(handle, {"choice": "non"})

        result = await asyncio.wait_for(handle.result(), timeout=15)

    assert result["structuredContent"]["email_envoye"] is False
    assert SENT_EMAILS == []


@pytest.mark.parametrize("marqueur", ["3018", "3019", "119"])
def test_urgence_numeros_presents_dans_les_messages(marqueur: str) -> None:
    from worker.workflows.soutien_harcelement import BIENVENUE, URGENCE_NUMEROS

    assert marqueur in URGENCE_NUMEROS
    assert marqueur in BIENVENUE
