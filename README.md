# LiteLLM in front of the Airia AI Gateway

A working example of LiteLLM as a single model endpoint, with each model routed through its own
[Airia](https://airia.com) AI Gateway configuration. It includes the case of Anthropic Messages
clients using DeepSeek V3.2 on AWS Bedrock.

```
Client (OpenAI or Anthropic Messages format)
   │
   ▼
LiteLLM  :4000
   ├─ gpt-6.2-astra     ──► Airia gateway config #1 ──► OpenAI
   ├─ claude-haiku-5-5  ──► Airia gateway config #2 ──► Anthropic
   ├─ bedrock-model     ──► Airia gateway config #3 ──► AWS Bedrock (Claude, Converse)
   └─ deepseek-v3.2     ──► Airia gateway config #3 ──► AWS Bedrock (DeepSeek V3.2, Converse)
```

## What it shows

- **One endpoint, many providers.** Clients call LiteLLM in either OpenAI or Anthropic format.
  LiteLLM picks the Airia gateway configuration per model by presenting that configuration's key.
- **Anthropic Messages to Bedrock Converse for DeepSeek.** Anthropic-native clients such as the
  Anthropic SDK send Anthropic Messages requests, and DeepSeek on Bedrock speaks Bedrock Converse.
  LiteLLM does the translation, including tool calls and streaming. The requests reach Bedrock
  through Airia's Bedrock-native routes (`/model/{id}/converse` and `/converse-stream`).
- **No AWS keys outside Airia.** Airia signs the call to AWS with the credential stored on the
  gateway configuration. LiteLLM only holds an Airia gateway key.
- **Airia policies and logging on every request.** Each request appears under
  **Audit > Gateway monitoring**, attributed to the gateway configuration whose key was used, with
  that configuration's guardrails, budgets and allowed-model list applied.

## Checks in `demo.py`

| # | Check |
|---|---|
| 1 | All models served from one LiteLLM endpoint |
| 2 | OpenAI-format requests routed through Airia to each provider, with Airia's routing headers printed |
| 3 | Anthropic Messages requests answered by each provider |
| 4 | **DeepSeek V3.2 on Bedrock from Anthropic Messages**: tool call, streaming tool call, tool round trip, and the stock Anthropic Python SDK with only `base_url` changed |
| 5 | The same tool-call checks on Claude on Bedrock |

## Run it

Requires Python 3.10+ and an Airia tenant with three AI Gateway configurations (or fewer, if you
trim `config.yaml`): one with OpenAI enabled, one with Anthropic, and one with AWS Bedrock plus an
AWS credential. Each configuration must allow the models you route to it.

```bash
cp .env.example .env        # add your gateway host, AWS region and three agk- gateway keys
./start_litellm.sh          # terminal 1: creates a venv on first run, starts LiteLLM on :4000
./venv/bin/python demo.py   # terminal 2: runs the checks
```

Then open **Audit > Gateway monitoring** in Airia to see each request logged against its gateway
configuration.

To use different models, edit `config.yaml` and the `MODELS` dictionary at the top of `demo.py`.

## Notes

- **Identity in Airia is per route in this layout.** Airia sees the gateway key LiteLLM presents,
  so all traffic on a route is attributed to that key. For per-developer keys, policies and
  logging in Airia, issue each developer their own Airia gateway key and point clients at the
  Airia gateway, with LiteLLM placed behind Airia for format translation.
- `start_litellm.sh` fills `{{AIRIA_GATEWAY_HOST}}` and `{{AWS_REGION}}` in `config.yaml` from
  `.env`. Start LiteLLM through the script rather than pointing `litellm --config` at the template.
- Tool-call checks retry up to three times, because a model can occasionally answer in text
  instead of calling the tool.
- Tested with LiteLLM 1.112.0 and anthropic 2.16.0.
