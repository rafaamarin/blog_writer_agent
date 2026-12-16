import datetime
import os
from typing import Any
from typing import AsyncGenerator

from dotenv import load_dotenv
from google.adk.agents import Agent, BaseAgent
from google.adk.agents.invocation_context import InvocationContext
from google.adk.agents.loop_agent import LoopAgent  # type: ignore[deprecated]
from google.adk.events import Event, EventActions
from google.adk.models.google_llm import Gemini
from google.adk.tools import agent_tool
from google.genai import types

# --- Env & Model Config ---
load_dotenv()

MODEL_ID = (
    os.getenv("ADK_MODEL")
    or os.getenv("MODEL_ID")
    or "gemini-3.5-flash-lite"
)

retry_options = types.HttpRetryOptions(
    attempts=4,
    initial_delay=1.0,
    exp_base=2.0,
    max_delay=10.0,
    http_status_codes=[429, 500, 503, 504],
)

fast_llm = Gemini(model=MODEL_ID, retry_options=retry_options)

agent_llm_kwargs: dict[str, Any] = {
    "model": fast_llm,
    "generate_content_config": types.GenerateContentConfig(
        thinking_config=types.ThinkingConfig(thinking_level="LOW"),
    ),
}


class StopOnOkChecker(BaseAgent):
    """Detiene el LoopAgent cuando `validation_result` empieza por 'ok'."""

    async def _run_async_impl(
        self, ctx: InvocationContext
    ) -> AsyncGenerator[Event, None]:
        result = str(ctx.session.state.get("validation_result", "")).strip().lower()
        is_ok = result == "ok"
        yield Event(
            author=self.name,
            actions=EventActions(escalate=is_ok),
        )


# --- Sub-Agent: Planner ---
blog_planner = Agent(
    name="BlogPlanner",
    description="Creates a practical, skimmable outline in Markdown.",
    instruction="""
You are a technical content strategist. Produce a clear Markdown outline with:
- Title
- Short intro
- 4-6 main sections (each with 2-3 bullets)
- Conclusion

If `codebase_context` exists in state, weave in specific sections/snippets.
Return only the outline in Markdown.
""",
    output_key="blog_outline",
    **agent_llm_kwargs,
)

outline_validator = Agent(
    name="OutlineValidationChecker",
    description="Validates the outline for clarity and completeness.",
    instruction="""
Check the outline in state `blog_outline`.
If it has a title, intro, 4-6 sections, and conclusion, return exactly "ok".
Otherwise, return "retry" and list missing pieces.
""",
    output_key="validation_result",
    **agent_llm_kwargs,
)

robust_blog_planner = LoopAgent(
    name="RobustBlogPlanner",
    description="Retries planning if validation fails.",
    sub_agents=[
        blog_planner,
        outline_validator,
        StopOnOkChecker(name="StopOutlineLoop"),
    ],
    max_iterations=3,
)

# --- Sub-Agent: Writer ---
blog_writer = Agent(
    name="BlogWriter",
    description="Writes a technical blog post based on the outline.",
    instruction="""
Write a complete Markdown article based on the outline in state `blog_outline`.

Guidelines:
- Audience: software engineers; skip basics and focus on practical insights.
- Explain both the 'how' and 'why'.
- Include concise code snippets where helpful.
- Follow the outline structure (H2/H3).
- Output only the final article in Markdown (no fence around the whole post).
""",
    output_key="blog_post",
    **agent_llm_kwargs,
)

post_validator = Agent(
    name="BlogPostValidationChecker",
    description="Validates the blog post for clarity and completeness.",
    instruction="""
Check the blog post in state `blog_post` for intro, clear sections matching the outline,
conclusion, and technical clarity.
If all is good, return exactly "ok".
Otherwise, return "retry" and list issues.
""",
    output_key="validation_result",
    **agent_llm_kwargs,
)

robust_blog_writer = LoopAgent(
    name="RobustBlogWriter",
    description="Retries writing if validation fails.",
    sub_agents=[
        blog_writer,
        post_validator,
        StopOnOkChecker(name="StopWriterLoop"),
    ],
    max_iterations=3,
)

planner_tool = agent_tool.AgentTool(agent=robust_blog_planner)
writer_tool = agent_tool.AgentTool(agent=robust_blog_writer)

# --- Root Agent ---
root_agent = Agent(
    name="Blogger",
    description="Minimal multi-agent blogger that plans and writes.",
    instruction=f"""
If the user gives a topic:
1) Call the planner tool to create a blog outline.
2) Call the writer tool to write the blog post.
3) End with 3 alternative titles and 2 tweet-length hooks.

Date: {datetime.datetime.now().strftime("%Y-%m-%d")}
""",
    tools=[planner_tool, writer_tool],
    **agent_llm_kwargs,
)