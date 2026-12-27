# BMV System Integration (BMVSI), Ahmedabad

Public pages only, read on 26 and 27 December 2026. "My guess" means nobody at the company has said it.

## What they do
An AI and software development company at A-503 The First, Vastrapur, Ahmedabad.
Services include generative AI and AI agents, AI/ML, n8n workflow automation, custom LLMs and chatbots,
web, mobile, cloud and DevOps, data engineering and IoT.
Sources: <https://systemintegration.in/>, <https://systemintegration.in/services/generative-ai/>,
<https://systemintegration.in/services/ai-ml-development/>

A Crunchbase search snippet puts the team at 11 to 50 people (not opened or checked).

## Projects and solutions they show
| Project | What the page says | Source |
|---|---|---|
| AI HR assistant | A router sends HR, finance and admin questions to separate agents. Gemini, Agno, FastAPI, FAISS | <https://systemintegration.in/solution/intelligent-hr-assistant/> |
| Finance AI agent | Team of agents for market data, sentiment, risk and forecasting. Gemini, Agno, FastAPI | <https://systemintegration.in/solution/finance-ai-agent/> |
| Customer support chatbot | n8n with Gemini, Google Sheets as knowledge base and log, escalation alerts | <https://systemintegration.in/casestudy/customer-support-chatbot/> |
| Smart lead capture | n8n: business card photo, OCR, OpenAI sorting and email drafting | <https://systemintegration.in/casestudy/n8n-smart-lead-capture-automation/> |
| Email to Asana and Slack | n8n workflow on Outlook keywords. The page names no AI model | <https://systemintegration.in/casestudy/automating-tasks-and-slack-alerts-with-n8n/> |
| Portfolio tracking | n8n with Google Sheets and threshold alerts | <https://systemintegration.in/casestudy/smart-portfolio-tracking-using-n8n-automation/> |

The menu also lists factory automation, inventory, part sequencing and ticketing solutions (not opened).
A website can lag behind reality: ask which of these are live.

## Possible challenges

### Stated publicly
- I found no page where BMVSI describes an engineering problem of its own.
- The support chatbot page describes its customers' problem: repetitive questions, slow replies and missed
  urgent complaints. <https://systemintegration.in/casestudy/customer-support-chatbot/>

### My guesses (not confirmed)
- **Cost visibility:** several agents and client projects call paid models. The pages I read show no token or
  cost tracking.
- **Repeated questions:** HR and support bots tend to get the same question often, which is where a cache helps.
- **Provider dependence:** pages name Gemini, OpenAI and Claude for different work. One place to manage keys,
  limits and fallbacks could help.
- **Accuracy checks:** the finance agent page claims accurate live data and lists no caveats. Checking answers
  against sources would matter there.
- **Measuring results:** the solution pages quote improvement figures without a method, and the chatbot case
  study showed placeholder "0%" figures. Do not raise this as criticism.

## Openings
- Only one listed on their careers page: **Android / Mobile Developer (BLE and IoT)**, 1.5 to 3 years.
  **No AI opening.** <https://systemintegration.in/career/>
- The page invites applications for unlisted roles at jobs@systemintegration.in.
- I did not query Google Jobs for them: that needs your SearchAPI key. The `company` command does it.

## How my work could help
- **AI Gateway:** token and estimated cost tracking per client, daily budgets, rate limits, caching, routing.
- **Dossier Copilot:** cited answers and number checks, relevant to policy-document and finance assistants.
- **Gap to state plainly:** the gateway supports Groq and Ollama only. Gemini, OpenAI and Claude need adapters.

## Questions to ask them
1. Which agent projects are in production, and who pays the model bill, you or the client?
2. Can you see cost per client or per agent today?
3. Which models do you use most?
