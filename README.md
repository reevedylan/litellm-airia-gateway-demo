# LiteLLM in front of the Airia AI Gateway

**Start here:** `cp .env.example .env`, then follow the 4 steps below. Total time: about 10 minutes.

This repo proves one thing: **Anthropic Messages clients can use DeepSeek V3.2 on AWS Bedrock,
with tool calls and streaming, through LiteLLM and the [Airia](https://airia.com) AI Gateway.**
It also routes OpenAI and Anthropic models through the same single endpoint.

![Summary: 16 of 16 checks passed](docs/images/summary.svg)

## Run it

1. **Fill in `.env`** (5 minutes). Open it and set these 5 values:
   - `AIRIA_GATEWAY_HOST`: your gateway host, from the **Your Gateway Endpoint** banner on
     **Gateway > AI Gateway** (no `https://`)
   - `AWS_REGION`: the region of the Bedrock provider on your gateway configuration
   - `AIRIA_GW_OPENAI_KEY`, `AIRIA_GW_ANTHROPIC_KEY`, `AIRIA_GW_BEDROCK_KEY`: one `agk-` key per
     gateway configuration
2. **Start LiteLLM** (2 minutes the first time, it installs dependencies):
   ```bash
   ./start_litellm.sh
   ```
   Wait for `Uvicorn running on http://0.0.0.0:4000`.
3. **Run the checks** in a second terminal (about 1 minute):
   ```bash
   ./venv/bin/python demo.py
   ```
   You should see `16/16 checks passed`.
4. **Open Airia > Audit > Gateway monitoring.** Each request is listed under the gateway
   configuration whose key LiteLLM used.

![LiteLLM proxy log on the left, demo.py output on the right](docs/images/live-run.png)

## What you need first

- Python 3.10 or newer
- An Airia tenant with 3 AI Gateway configurations:
  1. OpenAI enabled, allowing `gpt-6.2-astra`
  2. Anthropic enabled, allowing `claude-haiku-5-5`
  3. AWS Bedrock enabled with an AWS credential, allowing `deepseek.v3.2` and
     `au.anthropic.claude-sonnet-5`

Using different models? Change them in `config.yaml` and in `MODELS` at the top of `demo.py`.

## What the checks prove

### DeepSeek on Bedrock works from Anthropic Messages (section 4)

The client sends Anthropic Messages. LiteLLM translates to Bedrock Converse. Airia applies policy,
logs the request and signs the call to AWS. Tool calls, streaming, the tool round trip and the
stock Anthropic Python SDK all pass.

![Section 4: DeepSeek tool call, streaming tool call, round trip and Anthropic SDK all pass](docs/images/deepseek.svg)

### Every model goes through Airia (section 2)

Airia adds routing headers to each response. The demo prints them, so you can see which provider
Airia sent each request to.

![Section 2: Airia routing headers for OpenAI, Anthropic and Bedrock](docs/images/routing.svg)

### Full list

| # | Check | Count |
|---|---|---|
| 1 | All models served from one LiteLLM endpoint | 1 |
| 2 | OpenAI-format requests reach each provider through Airia | 4 |
| 3 | Anthropic-format requests reach each provider | 4 |
| 4 | DeepSeek on Bedrock: tool call, streaming tool call, round trip, Anthropic SDK | 4 |
| 5 | Claude on Bedrock: same tool-call checks | 3 |

## How the routing works

```
Client (OpenAI or Anthropic Messages format)
   │
   ▼
LiteLLM  :4000
   ├─ gpt-6.2-astra     ──► Airia gateway config 1 ──► OpenAI
   ├─ claude-haiku-5-5  ──► Airia gateway config 2 ──► Anthropic
   ├─ bedrock-model     ──► Airia gateway config 3 ──► AWS Bedrock (Claude)
   └─ deepseek-v3.2     ──► Airia gateway config 3 ──► AWS Bedrock (DeepSeek V3.2)
```

- LiteLLM picks the Airia gateway configuration by presenting that configuration's key.
- Bedrock calls use Airia's Bedrock-native routes (`/model/{id}/converse` and `/converse-stream`).
- AWS keys stay in Airia. LiteLLM holds only Airia gateway keys.

## Know before you use this in production

1. **Identity is per route, not per developer.** Airia sees the key LiteLLM presents. For
   per-developer keys, policies and logs, give each developer their own Airia gateway key and put
   LiteLLM behind Airia instead.
2. **Start LiteLLM with `./start_litellm.sh`.** It fills `{{AIRIA_GATEWAY_HOST}}` and
   `{{AWS_REGION}}` into `config.yaml`. Running `litellm --config config.yaml` directly fails.
3. **Tool-call checks retry up to 3 times.** A model can answer in text instead of calling the
   tool. The output shows the attempt count when a retry happens.
4. **Tested with** LiteLLM 1.112.0 and anthropic 2.16.0.
