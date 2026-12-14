import json

import httpx
import pytest

from chakmati.shared.llm import OllamaClient


def make_client(handler, think=False):
    return OllamaClient(
        "http://ollama.test",
        "qwen3.5:latest",
        think=think,
        transport=httpx.MockTransport(handler),
    )


async def test_chat_sends_think_false_and_returns_content():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"message": {"role": "assistant", "content": "Olá!"}})

    client = make_client(handler)
    out = await client.chat([{"role": "user", "content": "olá"}])
    await client.aclose()

    assert out == "Olá!"
    assert seen["url"] == "http://ollama.test/api/chat"
    assert seen["body"] == {
        "model": "qwen3.5:latest",
        "messages": [{"role": "user", "content": "olá"}],
        "stream": False,
        "think": False,
    }


async def test_think_can_be_enabled():
    seen = {}

    def handler(request):
        seen["think"] = json.loads(request.content)["think"]
        return httpx.Response(200, json={"message": {"content": "x"}})

    client = make_client(handler, think=True)
    await client.chat([{"role": "user", "content": "hi"}])
    await client.aclose()
    assert seen["think"] is True


async def test_http_error_raises():
    client = make_client(lambda request: httpx.Response(500, text="boom"))
    with pytest.raises(httpx.HTTPStatusError):
        await client.chat([{"role": "user", "content": "hi"}])
    await client.aclose()


async def test_last_usage_is_recorded():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "message": {"content": "x"},
                "prompt_eval_count": 12,
                "eval_count": 34,
            },
        )

    client = make_client(handler)
    assert client.last_usage == {}
    await client.chat([{"role": "user", "content": "hi"}])
    await client.aclose()
    assert client.last_usage == {"prompt_tokens": 12, "completion_tokens": 34}


async def test_optional_keep_alive_and_num_predict_are_sent_only_when_set():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "x"}})

    plain = OllamaClient("http://ollama.test", "m", transport=httpx.MockTransport(handler))
    await plain.chat([{"role": "user", "content": "hi"}])
    tuned = OllamaClient(
        "http://ollama.test", "m", transport=httpx.MockTransport(handler), keep_alive="30m", num_predict=120
    )
    await tuned.chat([{"role": "user", "content": "hi"}])
    assert "keep_alive" not in bodies[0] and "options" not in bodies[0]
    assert bodies[1]["keep_alive"] == "30m" and bodies[1]["options"] == {"num_predict": 120}


async def test_preload_posts_an_empty_generate_and_never_raises():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"done": True})

    ok = OllamaClient("http://ollama.test", "m", transport=httpx.MockTransport(handler), keep_alive="10m")
    assert await ok.preload() is True
    assert seen["url"] == "http://ollama.test/api/generate"
    assert seen["body"] == {"model": "m", "prompt": "", "keep_alive": "10m", "stream": False}
    bad = OllamaClient("http://ollama.test", "m", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert await bad.preload() is False


NDJSON = (
    b'{"message":{"role":"assistant","content":"Ol"},"done":false}\n'
    b'{"message":{"role":"assistant","content":"","thinking":"hmm"},"done":false}\n'
    b'{"message":{"role":"assistant","content":"\xc3\xa1"},"done":false}\n'
    b'{"message":{"role":"assistant","content":""},"done":true}\n'
)


async def test_stream_chat_yields_content_deltas_and_ignores_thinking_and_empty():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, content=NDJSON)

    client = OllamaClient(
        "http://ollama.test", "m", transport=httpx.MockTransport(handler), keep_alive="5m", num_predict=50
    )
    deltas = [d async for d in client.stream_chat([{"role": "user", "content": "oi"}])]
    assert deltas == ["Ol", "á"]
    assert seen["body"] == {
        "model": "m",
        "messages": [{"role": "user", "content": "oi"}],
        "stream": True,
        "think": False,
        "keep_alive": "5m",
        "options": {"num_predict": 50},
    }


async def test_stream_chat_http_error_raises():
    client = OllamaClient("http://ollama.test", "m", transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(httpx.HTTPStatusError):
        async for _ in client.stream_chat([{"role": "user", "content": "oi"}]):
            pass


async def test_schema_is_sent_as_format_only_when_given():
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "{}"}})

    client = make_client(handler)
    schema = {"type": "object", "properties": {"a": {"type": "string"}}}
    await client.chat([{"role": "user", "content": "hi"}])
    await client.chat([{"role": "user", "content": "hi"}], schema=schema)
    await client.aclose()
    assert "format" not in bodies[0] and "options" not in bodies[0]
    assert bodies[1]["format"] == schema and bodies[1]["options"] == {"temperature": 0, "num_predict": 1536}  # bounded: a grammar-constrained small model can otherwise write forever


async def test_chat_json_uses_schema_only_with_a_capable_client():
    from chakmati.shared.llm import chat_json

    class Plain:
        async def chat(self, messages):
            return "plain"

    class Capable:
        supports_schema = True

        async def chat(self, messages, schema=None):
            return f"schema:{sorted(schema)}"

    assert await chat_json(Plain(), [], {"type": "object"}) == "plain"
    assert await chat_json(Capable(), [], {"type": "object"}) == "schema:['type']"


async def test_an_explicit_num_predict_wins_over_the_schema_bound():
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "{}"}})

    client = OllamaClient("http://ollama.test", "m", num_predict=200, transport=httpx.MockTransport(handler))
    await client.chat([{"role": "user", "content": "hi"}], schema={"type": "object"})
    await client.aclose()
    assert seen["options"] == {"num_predict": 200, "temperature": 0}


async def test_stream_with_tools_sends_the_tools_and_yields_text_and_calls():
    seen = {}

    def handler(request):
        seen["body"] = json.loads(request.content)
        lines = [
            {"message": {"content": "Vou "}},
            {"message": {"content": "", "tool_calls": [{"function": {"name": "search_web", "arguments": {"query": "jogos hoje"}}}]}},
            {"message": {"content": ""}, "done": True},
        ]
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines))

    tools = [{"type": "function", "function": {"name": "search_web"}}]
    got = [item async for item in make_client(handler).stream_with_tools([{"role": "user", "content": "x"}], tools)]
    assert seen["body"]["tools"] == tools and seen["body"]["stream"] is True
    assert got == [("text", "Vou "), ("call", {"name": "search_web", "arguments": {"query": "jogos hoje"}})]
