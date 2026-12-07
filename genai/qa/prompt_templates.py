"""Prompt template accessors backed by versioned files in genai/prompts/ (Feature 3.9)."""

from genai.prompts.prompt_manager import prompt_manager

SYSTEM_PROMPT = prompt_manager.get_prompt("ollama_grounded_qa")


def build_user_prompt(question: str, context: str) -> str:
    """Construct a question with its retrieved evidence from the versioned template."""
    return prompt_manager.render_prompt(
        "ollama_grounded_qa_user",
        question=question,
        context=context,
    )


GROUNDED_QA_SYSTEM_PROMPT = prompt_manager.get_prompt("grounded_qa")
GROUNDED_QA_USER_TEMPLATE = prompt_manager.get_prompt("grounded_qa_user")

NO_MATCH_REFUSAL_MESSAGE = (
    "No governing policy clause or guideline was found in the SiteSense knowledge "
    "repository for this specific inquiry. Please check the policy title or query terms."
)
