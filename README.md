# Blog Writer

A small multi-agent pipeline that turns a topic into a technical blog post. It is built with the [Google Agent Development Kit (ADK)](https://google.github.io/adk-docs/) and Gemini. One coordinator owns the conversation. It calls two specialist loops as tools: one plans an outline, the other writes the article. Each loop checks its own output and stops only when that check returns `ok`, with a hard cap of three attempts.

The entry point is `root_agent` in [`agent.py`](agent.py). ADK discovers that name when you run the project.

## What a run does

1. You give **Blogger** a topic.
2. Blogger calls **RobustBlogPlanner**, which drafts a Markdown outline and keeps redrafting until the outline check passes or three iterations are used.
3. Blogger calls **RobustBlogWriter**, which writes the article from `blog_outline` under the same retry rule.
4. Blogger returns the article, then three alternative titles and two short hooks.

```mermaid
flowchart TD
  user[Topic] --> blogger[Blogger]
  blogger --> planLoop[RobustBlogPlanner]
  planLoop --> planner[BlogPlanner]
  planner --> outlineCheck[OutlineValidationChecker]
  outlineCheck --> stopPlan[StopOnOkChecker]
  stopPlan -->|validation_result is not ok| planner
  stopPlan -->|ok| writeLoop[RobustBlogWriter]
  writeLoop --> writer[BlogWriter]
  writer --> postCheck[BlogPostValidationChecker]
  postCheck --> stopWrite[StopOnOkChecker]
  stopWrite -->|validation_result is not ok| writer
  stopWrite -->|ok| blogger
  blogger --> out[Article, titles, hooks]
```

Both loops share the same session. Each specialist writes its result into session state with `output_key`, and the next agent reads that key by name.

| Key | Written by | Used for |
| --- | --- | --- |
| `blog_outline` | BlogPlanner | The outline the writer follows |
| `blog_post` | BlogWriter | The finished Markdown article |
| `validation_result` | Either checker | `ok` to stop the loop, otherwise `retry` plus what is missing |
| `codebase_context` | Not set in this repo | Optional notes the planner will weave in if something else puts them in state |

## Parts

### Model setup

`load_dotenv()` reads `.env`. The model id comes from `ADK_MODEL`, then `MODEL_ID`, then `gemini-3.5-flash-lite`.

Every LLM agent shares one `Gemini` client:

- Retries up to 4 times on HTTP 429, 500, 503, and 504, with exponential backoff from 1s to 10s.
- `thinking_level` is `LOW`, so drafting stays cheaper and faster than a deep-reasoning call.
- The coordinator prompt includes the date at import time, so titles and examples can sit in the current day.

### `StopOnOkChecker`

A custom `BaseAgent` with no model call. It reads `validation_result`. When the value is exactly `ok` (after trim and lowercasing), it emits an ADK event with `escalate=True`. `LoopAgent` treats that as “stop this loop”. Any other value, including `retry` plus a list of gaps, lets the loop continue.

The same class is used twice, under the names `StopOutlineLoop` and `StopWriterLoop`.

### Planner loop — `RobustBlogPlanner`

A `LoopAgent` with `max_iterations=3` and three children, in order:

- **BlogPlanner** writes a skimmable Markdown outline: title, short intro, 4–6 sections with 2–3 bullets each, and a conclusion. Audience is implied by the outline shape; the writer prompt is the one that names software engineers. Output goes to `blog_outline`.
- **OutlineValidationChecker** reads `blog_outline`. It returns exactly `ok`, or `retry` plus the missing pieces. Output goes to `validation_result`.
- **StopOnOkChecker** ends the loop on `ok`.

The whole loop is wrapped in an `AgentTool` named by the planner agent. Blogger calls that tool; it does not run the planner as a child it always executes.

### Writer loop — `RobustBlogWriter`

Same shape, different job:

- **BlogWriter** turns `blog_outline` into a full Markdown article for software engineers: how and why, short code where it helps, H2/H3 following the outline, no fence around the whole post. Output goes to `blog_post`.
- **BlogPostValidationChecker** checks intro, sections that match the outline, conclusion, and technical clarity. Same `ok` / `retry` contract, same `validation_result` key.
- **StopOnOkChecker** ends this loop on `ok`.

Because the planner loop finishes before the writer loop starts, reusing `validation_result` does not mix the two checks.

### Root agent — `Blogger`

The only agent the CLI talks to. Its tools are the planner loop and the writer loop. The instruction is a fixed sequence: plan, write, then close with three titles and two tweet-length hooks. It does not write the article itself.

## Setup

Python 3.11+ and a Gemini API key.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Put the real key in `.env`. That file is gitignored.

`requirements.txt` installs `google-adk` and `python-dotenv`, which this agent imports, plus `mcp` and `pytrends`. Those last two are not called from `agent.py`.

## Run

From this directory, with the virtualenv active:

```bash
adk run .
```

That opens an interactive session. A one-shot message works too:

```bash
adk run . "Write a post on retry loops in multi-agent systems"
```

For the local ADK web UI (binds to localhost, no auth — keep it on your machine):

```bash
adk web .
```

## What stays off GitHub

`.gitignore` keeps out `.env`, `.venv/`, `__pycache__/`, `.adk/` (local session SQLite), `.vscode/`, and `.DS_Store`. The key template is `.env.example` only.
