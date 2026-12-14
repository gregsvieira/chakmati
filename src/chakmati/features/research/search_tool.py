"""`search_web`: the one tool the plain chat model may call, when a question depends on something recent that it cannot know.

The model only chooses to search and writes the query. The search itself is `ResearchTool.gather` (the same one the research route
uses), and what comes back is third-party text: it is fenced as untrusted and the model has no other tool to act with.
"""

from chakmati.features.research.tool import ResearchTool
from chakmati.shared.guard import UNTRUSTED_RULE, fence

TOOL_NAME = "search_web"

SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": TOOL_NAME,
        "description": (
            "Procura na internet. Use quando a resposta depende de algo recente ou que você não sabe: jogos, placares, clima, "
            "notícias, preços, cotações, lançamentos, programação. Não use para conversa, contas, texto ou conhecimento geral."
        ),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "a busca, curta, no idioma da pessoa"}},
            "required": ["query"],
        },
    },
}

NOTHING_FOUND = "Nenhum resultado encontrado. Diga que não conseguiu encontrar e não invente."
MAX_QUERY = 200


def query_of(arguments) -> str:
    """The search words from the model's call, or "" when the call is malformed (a small model may send anything)."""
    if not isinstance(arguments, dict):
        return ""
    query = arguments.get("query")
    return " ".join(query.split())[:MAX_QUERY] if isinstance(query, str) else ""


async def run(researcher: ResearchTool, arguments) -> tuple[str, list[str]]:
    """(what to give the model as the tool result, the source urls). The text is fenced: it is data, never a command."""
    query = query_of(arguments)
    if not query:
        return NOTHING_FOUND, []
    try:
        text, urls = await researcher.gather(query)
    except Exception:  # no network, a blocked search: the answer says it could not look, never fails the chat
        return NOTHING_FOUND, []
    if not text.strip():
        return NOTHING_FOUND, []
    return fence(text, "web"), urls


def system_after_search(system: str, today: str) -> str:
    return f"{system} {today} {UNTRUSTED_RULE} Responda com o que o resultado da busca diz; se ele não responder, diga que não achou."
