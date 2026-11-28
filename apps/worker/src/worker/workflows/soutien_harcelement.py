"""Workflow conversationnel de cadrage d'une situation de harcèlement scolaire.

La plateforme pose un cadre sur la situation décrite par l'utilisateur, évalue
l'urgence, construit un plan d'action, puis propose un email récapitulatif
structuré envoyé via le connecteur Gmail de l'utilisateur.

Conçu pour être publié dans Vibe : il étend `InteractiveWorkflow`, dialogue en
français avec l'utilisateur et retourne un `ChatAssistantWorkflowOutput`.
"""

from datetime import timedelta
import asyncio
from typing import Literal

import mistralai.workflows as workflows
import mistralai.workflows.plugins.mistralai as workflows_mistralai
from mistralai.workflows import Depends
from mistralai.workflows.conversational import FormInput, SingleChoice, TextField
from mistralai.workflows.plugins.mistralai.connectors import (
    ToolCallClient,
    connector,
    uses_connectors,
)
from pydantic import BaseModel, Field

MODEL = "mistral-medium-2508"
CONVERSATION_TIMEOUT = timedelta(days=7)

gmail = connector("gmail")

URGENCE_NUMEROS = (
    "🚨 **Si la situation est en cours et qu'il y a un danger immédiat :**\n"
    "- **17** (police/secours) ou **112**\n"
    "- **3018** : signalement numérique des violences scolaires, 7j/7 (appel gratuit)\n"
    "- **3019** : ligne à destination des familles\n"
    "- **119** : enfance en danger, 24h/24\n"
)

BIENVENUE = (
    "Bonjour. Je suis là pour vous aider à mettre des mots sur une situation de "
    "harcèlement en milieu scolaire et à construire, étape par étape, une démarche "
    "claire.\n\n"
    "Rien de ce que vous décrivez n'est trivial, et vous n'êtes pas seul·e.\n\n"
    + URGENCE_NUMEROS
    + "\n**Étape 1 — Le cadre.** Décrivez-moi la situation en quelques phrases : "
    "ce qui se passe, où, depuis quand, et qui est concerné."
)


class SituationProfile(BaseModel):
    """Analyse structurée de la situation décrite par l'utilisateur."""

    resume: str = Field(description="Résumé factuel et neutre de la situation")
    types_de_harcelement: list[str] = Field(
        description="Formes identifiées : verbal, physique, psychologique, cyberharcèlement, exclusion sociale, racket, discriminatoire"
    )
    gravite: Literal["faible", "moderee", "elevee", "critique"] = Field(
        description="Gravité estimée de la situation"
    )
    danger_immediat: bool = Field(
        description="True si la situation est en cours avec un danger immédiat"
    )
    points_a_clarifier: list[str] = Field(
        description="2 à 4 informations manquantes essentielles, formulées comme questions courtes"
    )


class DossierComplementaire(FormInput):
    """Formulaire de complément après le récit initial."""

    niveau_scolaire: str = TextField(
        description="Niveau scolaire concerné (ex. CM2, 4e, seconde)"
    )
    contexte: str = TextField(
        description="Lieux et moments (classe, cantine, réseaux sociaux...)",
    )
    adulte_informe: str = SingleChoice(
        options=[
            ("non", "Non, personne n'est informé"),
            ("partiellement", "Partiellement, sans réponse concrète"),
            ("oui", "Oui, un adulte est déjà saisi"),
        ],
        description="Un adulte de l'établissement est-il déjà informé ?",
    )
    preuves: str = TextField(
        description="Preuves déjà conservées (captures d'écran, messages, témoignages...)"
    )


class ActionPlan(BaseModel):
    """Plan d'action structuré proposé à l'utilisateur."""

    synthese: str = Field(
        description="Synthèse de cadrage en 2-3 phrases bienveillantes"
    )
    etapes_immediates: list[str] = Field(
        description="Gestes concrets pour cette semaine"
    )
    demarches_etablissement: list[str] = Field(
        description="Démarches internes : adulte de confiance, référent harcèlement, chef d'établissement, CVC/CESU..."
    )
    recours_exterieurs: list[str] = Field(
        description="Recours externes : 3018/3019, 119, défenseur des droits, inspection académique, plainte, signalement numérique"
    )
    preuves_conserver: list[str] = Field(description="Éléments à dater et conserver")
    a_verifier: list[str] = Field(
        description="Points que l'utilisateur devra préciser ou confirmer"
    )


class RecapEmail(BaseModel):
    """Email récapitulatif structuré généré en fin de parcours."""

    subject: str = Field(description="Objet de l'email, sobre et factuel")
    plain_body: str = Field(
        description="Corps de l'email en texte brut, structuré en sections"
    )
    html_body: str = Field(
        description="Corps de l'email en HTML simple (h2, p, ul/li, sans CSS externe)"
    )


class EmailForm(FormInput):
    """Destinataires de l'email récapitulatif."""

    destinataire: str = TextField(
        description="Adresse email de destination",
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )
    copie: str = TextField(
        description="Adresses en copie, séparées par des virgules (optionnel)"
    )


PROMPT_ANALYSE = (
    "Tu es l'analyste d'une plateforme d'accompagnement contre le harcèlement scolaire. "
    "À partir du récit de l'utilisateur, produis une analyse factuelle, neutre et non "
    "victimisante. Ne juge personne, n'interprète pas au-delà des faits rapportés, "
    "formule les points à clarifier en questions courtes et concrètes. "
    "Réponds en français."
)

PROMPT_PLAN = (
    "Tu es le conseiller d'une plateforme d'accompagnement contre le harcèlement scolaire "
    "en France. À partir de l'analyse et des compléments fournis, construis un plan d'action "
    "réaliste, adapté à un élève ou à sa famille. Respecte le cadre légal français : loi du "
    "2 mars 2022, protocole p-REES, référent harcèlement dans chaque établissement, programme "
    "pHARe, 3018 (signalement numérique) et 3019 (famille), 119 (enfance en danger), "
    "défenseur des droits, possibilité de dépôt de plainte et de signalement à l'Éducation "
    "nationale. Reste concret : chaque item doit être une action réalisable. "
    "Tonne bienveillant, jamais culpabilisant. Réponds en français."
)

PROMPT_EMAIL = (
    "Tu rédiges l'email récapitulatif envoyé à la fin d'un accompagnement contre le "
    "harcèlement scolaire. À partir du récit, de l'analyse et du plan d'action, rédige un "
    "email structuré et sobre, en français : objet court et factuel ; corps avec sections "
    "bienveillantes — « Résumé de la situation », « Évaluation », « Plan d'action » "
    "(étapes immédiates, démarches dans l'établissement, recours extérieurs), "
    "« Preuves à conserver », « Contacts utiles » (3018, 3019, 119) et une phrase de rappel "
    "sur la confidentialité. HTML simple uniquement (h2, p, ul, li, strong), sans style "
    "inline ni CSS. Le texte brut doit refléter exactement le HTML."
)


async def _analyze(story: str) -> SituationProfile:
    request = workflows_mistralai.ChatCompletionRequest(
        model=MODEL,
        messages=[
            workflows_mistralai.SystemMessage(content=PROMPT_ANALYSE),
            workflows_mistralai.UserMessage(content=story),
        ],
    )
    return await workflows_mistralai.chat_parse_to_model(SituationProfile, request)


async def _build_plan(
    story: str,
    profile: SituationProfile,
    dossier: DossierComplementaire,
    precisions: str,
) -> ActionPlan:
    request = workflows_mistralai.ChatCompletionRequest(
        model=MODEL,
        messages=[
            workflows_mistralai.SystemMessage(content=PROMPT_PLAN),
            workflows_mistralai.UserMessage(
                content=(
                    f"RÉCIT :\n{story}\n\n"
                    f"ANALYSE :\n{profile.model_dump_json(indent=2)}\n\n"
                    f"COMPLÉMENTS :\n{dossier.model_dump_json(indent=2)}\n\n"
                    f"PRÉCISIONS SUPPLÉMENTAIRES :\n{precisions or '(aucune)'}"
                )
            ),
        ],
    )
    return await workflows_mistralai.chat_parse_to_model(ActionPlan, request)


async def _build_email(
    story: str,
    profile: SituationProfile,
    dossier: DossierComplementaire,
    plan: ActionPlan,
) -> RecapEmail:
    request = workflows_mistralai.ChatCompletionRequest(
        model=MODEL,
        messages=[
            workflows_mistralai.SystemMessage(content=PROMPT_EMAIL),
            workflows_mistralai.UserMessage(
                content=(
                    f"RÉCIT :\n{story}\n\n"
                    f"ANALYSE :\n{profile.model_dump_json(indent=2)}\n\n"
                    f"COMPLÉMENTS :\n{dossier.model_dump_json(indent=2)}\n\n"
                    f"PLAN D'ACTION :\n{plan.model_dump_json(indent=2)}"
                )
            ),
        ],
    )
    return await workflows_mistralai.chat_parse_to_model(RecapEmail, request)


@workflows.activity(name="envoyer-recapitulatif-gmail", retry_policy_max_attempts=1)
async def send_recap_email(
    to: list[str],
    subject: str,
    body: str,
    html_body: str,
    client: ToolCallClient = Depends(gmail),
) -> dict:
    result = await client.call_tool(
        tool_name="send_email",
        arguments={"to": to, "subject": subject, "body": body, "htmlBody": html_body},
    )
    import json

    content = result.get("content", []) if isinstance(result, dict) else []
    for chunk in content:
        if chunk.get("type") == "text":
            return json.loads(chunk["text"])
    return {"raw": content}


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {item}" for item in items) if items else "- (aucune)"


def _plan_markdown(plan: ActionPlan) -> str:
    return (
        "## 🧭 Cadre de votre situation\n"
        f"{plan.synthese}\n\n"
        "### ✅ Étapes immédiates\n"
        f"{_bullets(plan.etapes_immediates)}\n\n"
        "### 🏫 Démarches dans l'établissement\n"
        f"{_bullets(plan.demarches_etablissement)}\n\n"
        "### ⚖️ Recours extérieurs\n"
        f"{_bullets(plan.recours_exterieurs)}\n\n"
        "### 📁 Preuves à conserver\n"
        f"{_bullets(plan.preuves_conserver)}\n\n"
        "### ❓ À vérifier de votre côté\n"
        f"{_bullets(plan.a_verifier)}\n\n" + URGENCE_NUMEROS
    )


@workflows.workflow.define(name="soutien-harcelement-scolaire", on_behalf_of=True)
@uses_connectors(gmail)
class SoutienHarcelementWorkflow(workflows.InteractiveWorkflow):
    @workflows.workflow.entrypoint
    async def run(self) -> workflows_mistralai.ChatAssistantWorkflowOutput:
        cadrage_item = workflows_mistralai.TodoListItem(
            title="Cadrage de la situation",
            description="Comprendre ce qui se passe, où et depuis quand",
        )
        urgence_item = workflows_mistralai.TodoListItem(
            title="Évaluation et compléments",
            description="Mesurer l'urgence et compléter le dossier",
        )
        plan_item = workflows_mistralai.TodoListItem(
            title="Plan d'action",
            description="Démarches dans l'établissement et recours extérieurs",
        )
        email_item = workflows_mistralai.TodoListItem(
            title="Email récapitulatif",
            description="Synthèse structurée envoyée par email",
        )

        async with workflows_mistralai.TodoList(
            items=[cadrage_item, urgence_item, plan_item, email_item]
        ):
            async with cadrage_item:
                await workflows_mistralai.send_assistant_message(BIENVENUE)
                try:
                    first = await self.wait_for_input(
                        workflows_mistralai.ChatInput(),
                        timeout=CONVERSATION_TIMEOUT,
                    )
                except asyncio.TimeoutError:
                    return self._timeout_output()
                story = first.message[0].text if first.message else ""
                profile = await _analyze(story)

            async with urgence_item:
                if profile.danger_immediat or profile.gravite == "critique":
                    await workflows_mistralai.send_assistant_message(
                        "⚠️ **Votre situation présente un danger immédiat.** Avant de "
                        "continuer, contactez dès maintenant les numéros ci-dessus ou "
                        "parlez à un adulte en qui vous avez confiance. Vous pouvez aussi "
                        "continuer ce parcours pour préparer votre démarche."
                    )
                try:
                    dossier = await self.wait_for_input(
                        DossierComplementaire,
                        label="Complétons votre dossier",
                        timeout=CONVERSATION_TIMEOUT,
                    )
                except asyncio.TimeoutError:
                    return self._timeout_output()
                precisions = ""
                if profile.points_a_clarifier:
                    questions = "\n".join(f"- {q}" for q in profile.points_a_clarifier)
                    await workflows_mistralai.send_assistant_message(
                        "Merci. Pour affiner le cadre, quelques précisions utiles :\n"
                        f"{questions}\n\n"
                        "Répondez à celles que vous voulez, ou écrivez « passe » pour continuer."
                    )
                    try:
                        extra = await self.wait_for_input(
                            workflows_mistralai.ChatInput(),
                            timeout=CONVERSATION_TIMEOUT,
                        )
                    except asyncio.TimeoutError:
                        return self._timeout_output()
                    precisions = extra.message[0].text if extra.message else ""

            async with plan_item:
                plan = await _build_plan(story, profile, dossier, precisions)
                await workflows_mistralai.send_assistant_message(_plan_markdown(plan))

            async with email_item:
                want_email = await self.wait_for_input(
                    workflows_mistralai.ConfirmationInput(
                        options=[
                            ("oui", "Oui, recevoir l'email"),
                            ("non", "Non merci"),
                        ],
                        description="Souhaitez-vous recevoir ce récapitulatif complet par email ?",
                    ),
                    timeout=CONVERSATION_TIMEOUT,
                )

        if want_email.choice != "oui":
            return workflows_mistralai.ChatAssistantWorkflowOutput(
                content=[
                    workflows_mistralai.TextOutput(
                        text="Parcours terminé. Vous pouvez revenir quand vous voulez, "
                        "votre démarche restera valable. Courage, et n'oubliez pas : "
                        "parler à un adulte est le premier pas le plus puissant."
                    )
                ],
                structuredContent={
                    "profil": profile.model_dump(),
                    "plan": plan.model_dump(),
                    "email_envoye": False,
                },
            )

        recipients_form = await self.wait_for_input(
            EmailForm,
            label="Destinataires de l'email récapitulatif",
            timeout=CONVERSATION_TIMEOUT,
        )
        recap = await _build_email(story, profile, dossier, plan)

        recipients = [recipients_form.destinataire.strip()]
        if recipients_form.copie.strip():
            recipients += [
                a.strip() for a in recipients_form.copie.split(",") if a.strip()
            ]

        confirmation = await self.wait_for_input(
            workflows_mistralai.ConfirmationInput(
                options=[
                    ("envoyer", f"Envoyer à {recipients[0]}"),
                    ("annuler", "Annuler l'envoi"),
                ],
                description=f"Objet : « {recap.subject} ». Confirmez-vous l'envoi ?",
            ),
            timeout=CONVERSATION_TIMEOUT,
        )

        if confirmation.choice != "envoyer":
            return workflows_mistralai.ChatAssistantWorkflowOutput(
                content=[
                    workflows_mistralai.TextOutput(
                        text="Envoi annulé. Le plan d'action ci-dessus reste valable : "
                        "vous pouvez reprendre le parcours plus tard pour générer un "
                        "nouvel email."
                    )
                ],
                structuredContent={
                    "profil": profile.model_dump(),
                    "plan": plan.model_dump(),
                    "email_envoye": False,
                },
            )

        sent = await send_recap_email(
            to=recipients,
            subject=recap.subject,
            body=recap.plain_body,
            html_body=recap.html_body,
        )

        return workflows_mistralai.ChatAssistantWorkflowOutput(
            content=[
                workflows_mistralai.TextOutput(
                    text="✅ **Email récapitulatif envoyé.**\n\n"
                    f"Objet : « {recap.subject} »\n\n"
                    "Il contient le résumé de la situation, l'évaluation, le plan d'action "
                    "complet et les contacts utiles (3018, 3019, 119). Conservez-le : il vous "
                    "servira de fil conducteur pour vos démarches."
                )
            ],
            structuredContent={
                "profil": profile.model_dump(),
                "plan": plan.model_dump(),
                "email_envoye": True,
                "email": sent,
            },
        )

    @staticmethod
    def _timeout_output() -> workflows_mistralai.ChatAssistantWorkflowOutput:
        return workflows_mistralai.ChatAssistantWorkflowOutput(
            content=[
                workflows_mistralai.TextOutput(
                    text="Ce parcours est resté sans réponse pendant plusieurs jours, il "
                    "se termine donc ici. Vous pouvez le relancer à tout moment : rien "
                    "n'est perdu. Si la situation devient urgente, contactez le **3018** "
                    "(7j/7) ou le **119** (24h/24)."
                )
            ],
            structuredContent={
                "email_envoye": False,
                "motif_fin": "absence_de_reponse",
            },
        )
