"""LLM factory: Groq (hosted) or Ollama (local), both through LangChain."""
from . import config


def get_llm():
    if config.LLM_PROVIDER == "ollama":
        from langchain_ollama import ChatOllama

        return ChatOllama(
            model=config.OLLAMA_MODEL,
            base_url=config.OLLAMA_BASE_URL,
            temperature=0.3,
            format="json",
        )
    from langchain_groq import ChatGroq

    if not config.GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not set (see .env).")
    extra = {}
    if config.GROQ_MODEL.startswith("openai/gpt-oss"):
        extra["reasoning_effort"] = config.GROQ_REASONING_EFFORT
    return ChatGroq(
        model=config.GROQ_MODEL,
        api_key=config.GROQ_API_KEY,
        temperature=0.3,
        model_kwargs={"response_format": {"type": "json_object"}},
        **extra,
    )
