#!/usr/bin/env python3
"""
LiteLLM front door -> Airia AI Gateway, end-to-end demo.

Clients call ONE endpoint (LiteLLM on localhost:4000) in either OpenAI or Anthropic format.
LiteLLM routes each model to a different Airia AI Gateway configuration, and Airia forwards
to OpenAI, Anthropic or AWS Bedrock, applying its policies and logging every request.

What this demonstrates:
  1. One endpoint, three models, three Airia gateway configurations
  2. OpenAI-format requests routed through Airia to each provider
  3. Anthropic Messages-format requests routed through Airia to each provider
  4. Customer scenario: Anthropic Messages -> DeepSeek V3.2 on AWS Bedrock (Converse), via Airia
       a. tool call   b. streaming tool call   c. tool round trip
       d. the official Anthropic Python SDK pointed at LiteLLM, streaming with tools
  5. The same tool-call checks on a second Bedrock model, to show it is not model-specific

Run ./start_litellm.sh in another terminal first, then: python3 demo.py
"""
import json
import sys
import time

import httpx

LITELLM = "http://localhost:4000"
LITELLM_KEY = "sk-local-demo"

MODELS = {
    "OpenAI":                 "gpt-6.2-astra",
    "Anthropic":              "claude-haiku-5-5",
    "AWS Bedrock (Claude)":   "bedrock-model",
    "AWS Bedrock (DeepSeek)": "deepseek-v3.2",
}
DEEPSEEK_MODEL = MODELS["AWS Bedrock (DeepSeek)"]
OTHER_BEDROCK_MODEL = MODELS["AWS Bedrock (Claude)"]

WEATHER_TOOL = {
    "name": "get_weather",
    "description": "Get the current weather for a city",
    "input_schema": {
        "type": "object",
        "properties": {"city": {"type": "string"}},
        "required": ["city"],
    },
}

HEADERS = {"Authorization": f"Bearer {LITELLM_KEY}", "Content-Type": "application/json"}
client = httpx.Client(base_url=LITELLM, headers=HEADERS, timeout=120)
results = []

# ---------- output helpers ----------
BOLD, GREEN, RED, DIM, CYAN, RESET = "\033[1m", "\033[32m", "\033[31m", "\033[2m", "\033[36m", "\033[0m"


def section(title):
    print(f"\n{BOLD}{CYAN}{'=' * 78}\n {title}\n{'=' * 78}{RESET}")


def record(name, ok, detail=""):
    results.append((name, ok))
    mark = f"{GREEN}PASS{RESET}" if ok else f"{RED}FAIL{RESET}"
    print(f"  [{mark}] {name}" + (f"  {DIM}{detail}{RESET}" if detail else ""))


def airia_route(resp):
    """Airia stamps every response with where it routed the call; LiteLLM passes these through."""
    h = resp.headers
    get = lambda k: h.get(f"llm_provider-{k}") or h.get(k)
    dest = get("airia-destination-provider")
    if not dest:
        return None
    return {
        "Airia routed to": dest,
        "Upstream URL": get("airia-destination-url"),
        "Airia correlation id": get("airia-correlation-id"),
    }


def show_route(resp):
    route = airia_route(resp)
    if route:
        for k, v in route.items():
            print(f"      {DIM}{k:<22}{RESET} {v}")
    return route


# ---------- tests ----------
def test_models_listed():
    section("1. One endpoint, every model")
    r = client.get("/v1/models")
    ids = [m["id"] for m in r.json().get("data", [])]
    print(f"  LiteLLM at {LITELLM} serves: {', '.join(ids)}")
    record("All models available from a single endpoint", set(MODELS.values()) <= set(ids))


def test_openai_format():
    section("2. OpenAI format (/v1/chat/completions) -> Airia -> each provider")
    for provider, model in MODELS.items():
        t = time.time()
        r = client.post("/v1/chat/completions", json={
            "model": model, "max_tokens": 30,
            "messages": [{"role": "user", "content": "Reply with exactly: pong"}],
        })
        ok = r.status_code == 200
        text = r.json()["choices"][0]["message"]["content"] if ok else r.text[:200]
        print(f"\n  {BOLD}{provider}{RESET} ({model}) -> \"{text.strip()}\"  {DIM}{time.time() - t:.1f}s{RESET}")
        route = show_route(r)
        record(f"{provider}: OpenAI-format request answered via Airia", ok and route is not None)


def test_anthropic_format():
    section("3. Anthropic Messages format (/v1/messages) -> Airia -> each provider")
    for provider, model in MODELS.items():
        t = time.time()
        r = client.post("/v1/messages", json={
            "model": model, "max_tokens": 30,
            "messages": [{"role": "user", "content": "Reply with exactly: pong"}],
        })
        ok = r.status_code == 200 and r.json().get("type") == "message"
        text = next((c["text"] for c in r.json().get("content", []) if c["type"] == "text"), "") if ok else r.text[:200]
        print(f"\n  {BOLD}{provider}{RESET} ({model}) -> \"{text.strip()}\"  {DIM}{time.time() - t:.1f}s{RESET}")
        record(f"{provider}: Anthropic-format request answered", ok)


def _check_tool_call(model, label):
    print(f"\n  {BOLD}a. Tool call{RESET}")
    r = client.post("/v1/messages", json={
        "model": model, "max_tokens": 200, "tools": [WEATHER_TOOL],
        "messages": [{"role": "user", "content": "What's the weather in Sydney? Use the tool."}],
    })
    d = r.json()
    tool = next((c for c in d.get("content", []) if c["type"] == "tool_use"), None)
    print(f"     stop_reason: {d.get('stop_reason')}")
    if tool:
        print(f"     tool_use:    {tool['name']}({json.dumps(tool['input'])})")
    return r.status_code == 200 and d.get("stop_reason") == "tool_use" and tool is not None


def _check_streaming_tool_call(model, label):
    print(f"\n  {BOLD}b. Streaming tool call{RESET} (Bedrock converse-stream -> Anthropic SSE events)")
    events, partial_json, stop_reason = {}, "", None
    with client.stream("POST", "/v1/messages", json={
        "model": model, "max_tokens": 200, "stream": True, "tools": [WEATHER_TOOL],
        "messages": [{"role": "user", "content": "What's the weather in Sydney? Use the tool."}],
    }) as r:
        for line in r.iter_lines():
            if line.startswith("event:"):
                ev = line.split(":", 1)[1].strip()
                events[ev] = events.get(ev, 0) + 1
            elif line.startswith("data:"):
                try:
                    data = json.loads(line[5:])
                except json.JSONDecodeError:
                    continue
                delta = data.get("delta", {})
                if delta.get("type") == "input_json_delta":
                    partial_json += delta["partial_json"]
                stop_reason = delta.get("stop_reason") or stop_reason
    print("     SSE events:  " + ", ".join(f"{k} x{v}" for k, v in events.items()))
    print(f"     tool input reassembled from stream: {partial_json}")
    print(f"     stop_reason: {stop_reason}")
    try:
        parsed = json.loads(partial_json)
    except json.JSONDecodeError:
        parsed = None
    return "message_stop" in events and stop_reason == "tool_use" and isinstance(parsed, dict)


def check_tool_round_trip(model, label):
    print(f"\n  {BOLD}c. Tool round trip{RESET} (tool_result sent back)")
    r = client.post("/v1/messages", json={
        "model": model, "max_tokens": 120, "tools": [WEATHER_TOOL],
        "messages": [
            {"role": "user", "content": "What's the weather in Sydney? Use the tool."},
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "toolu_demo_01", "name": "get_weather", "input": {"city": "Sydney"}}]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_demo_01", "content": "22C and sunny"}]},
        ],
    })
    d = r.json()
    text = next((c["text"] for c in d.get("content", []) if c["type"] == "text"), "")
    print(f"     final answer: {text.strip()}")
    record(f"{label}: model uses the tool result and finishes normally",
           r.status_code == 200 and d.get("stop_reason") == "end_turn" and "22" in text)


def _check_anthropic_sdk(model, label):
    """What an Anthropic-native app does: the stock Anthropic SDK, only base_url changed."""
    print(f"\n  {BOLD}d. Official Anthropic Python SDK{RESET} (base_url = LiteLLM, streaming + tools)")
    try:
        import anthropic
    except ImportError:
        print(f"     {DIM}anthropic package not installed; pip install anthropic to run this check{RESET}")
        return None
    sdk = anthropic.Anthropic(base_url=LITELLM, api_key=LITELLM_KEY)
    with sdk.messages.stream(
        model=model, max_tokens=200, tools=[WEATHER_TOOL],
        messages=[{"role": "user", "content": "What's the weather in Melbourne? Use the tool."}],
    ) as stream:
        final = stream.get_final_message()
    tool = next((b for b in final.content if b.type == "tool_use"), None)
    print(f"     stop_reason: {final.stop_reason}")
    if tool:
        print(f"     tool_use:    {tool.name}({json.dumps(tool.input)})")
    return final.stop_reason == "tool_use" and tool is not None and "city" in tool.input


MAX_ATTEMPTS = 3  # models occasionally answer in text instead of calling the tool; that is model
                  # behavior, not a translation failure, so tool-call checks get a few attempts.


def with_retries(fn, model, label, description):
    for attempt in range(1, MAX_ATTEMPTS + 1):
        ok = fn(model, label)
        if ok is None:  # check skipped
            return
        if ok:
            break
        if attempt < MAX_ATTEMPTS:
            print(f"     {DIM}model answered without calling the tool; retrying ({attempt}/{MAX_ATTEMPTS}){RESET}")
    note = f"attempt {attempt}/{MAX_ATTEMPTS}" if attempt > 1 else ""
    record(f"{label}: {description}", ok, note)


def check_tool_call(model, label):
    with_retries(_check_tool_call, model, label, "Anthropic-format tool_use block returned")


def check_streaming_tool_call(model, label):
    with_retries(_check_streaming_tool_call, model, label,
                 "streamed tool call arrives as valid Anthropic events with complete JSON")


def check_anthropic_sdk(model, label):
    with_retries(_check_anthropic_sdk, model, label, "stock Anthropic SDK streams a tool call end to end")


def test_customer_scenario():
    section("4. Customer scenario: Anthropic Messages -> DeepSeek V3.2 on Bedrock, via Airia")
    print(f"  {DIM}Client speaks Anthropic Messages. LiteLLM translates to Bedrock Converse.{RESET}")
    print(f"  {DIM}Airia applies policy, logs the request and signs the call to AWS.{RESET}")
    label = "DeepSeek"
    check_tool_call(DEEPSEEK_MODEL, label)
    check_streaming_tool_call(DEEPSEEK_MODEL, label)
    check_tool_round_trip(DEEPSEEK_MODEL, label)
    check_anthropic_sdk(DEEPSEEK_MODEL, label)


def test_other_bedrock_model():
    section("5. Same checks on another Bedrock model (Claude on Bedrock)")
    label = "Claude on Bedrock"
    check_tool_call(OTHER_BEDROCK_MODEL, label)
    check_streaming_tool_call(OTHER_BEDROCK_MODEL, label)
    check_tool_round_trip(OTHER_BEDROCK_MODEL, label)


def main():
    try:
        client.get("/health/liveliness").raise_for_status()
    except Exception:
        sys.exit(f"LiteLLM is not reachable at {LITELLM}. Start it first with ./start_litellm.sh")

    for test in (test_models_listed, test_openai_format, test_anthropic_format,
                 test_customer_scenario, test_other_bedrock_model):
        try:
            test()
        except Exception as e:  # keep going so the summary is complete
            record(test.__name__, False, f"{type(e).__name__}: {e}")

    section("Summary")
    passed = sum(ok for _, ok in results)
    for name, ok in results:
        print(f"  {GREEN + 'PASS' if ok else RED + 'FAIL'}{RESET}  {name}")
    print(f"\n  {BOLD}{passed}/{len(results)} checks passed{RESET}")
    print(f"  {DIM}Every request above is logged in Airia under Audit > Gateway monitoring,"
          f" attributed to the gateway configuration whose key LiteLLM used.{RESET}\n")
    sys.exit(0 if passed == len(results) else 1)


if __name__ == "__main__":
    main()
