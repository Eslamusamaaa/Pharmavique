"""One way to run a chat model that calls tools: a LangGraph loop (assistant speed plan D1, D4).

The loop is: the model answers or calls tools; tool calls run and the model is called again; an
answer goes to an optional review step, which may add one instruction and send the same messages
back to the model (never a run from zero). After `max_rounds` rounds of tool calls the model is
given `last_word` and called once without tools, so a model that keeps searching still answers.

The assistant, the scan identifier and the smart-search resolver run on it, each with its own
prompt, tools, limits and review. Callers that must start without the model libraries import this
module inside the function that needs it.
"""

from collections.abc import Callable, Sequence
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, BaseMessage, HumanMessage
from langchain_core.tools import BaseTool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

# Reads the conversation after the model answered; an instruction sends it back to the model.
Review = Callable[[Sequence[BaseMessage]], str | None]
MAX_REVIEWS = 3


class LoopState(TypedDict):
    messages: Annotated[list[AnyMessage], add_messages]
    rounds: int  # rounds of tool calls so far
    reviews: int  # instructions the review step added


def final_text(messages: Sequence[BaseMessage]) -> str:
    """The text of the last model message that calls no tool ("" when there is none)."""
    for message in reversed(messages):
        if isinstance(message, AIMessage) and not message.tool_calls:
            content = message.content
            if isinstance(content, str):
                return content
            return "".join(
                part.get("text", "") if isinstance(part, dict) else str(part) for part in content
            )
    return ""


def build_tool_loop(
    model: Any,
    tools: Sequence[BaseTool],
    *,
    prompt: Sequence[BaseMessage] = (),
    max_rounds: int | None = None,
    last_word: str | None = None,
    review: Review | None = None,
    max_reviews: int = MAX_REVIEWS,
    handle_tool_errors: bool = True,
) -> Any:
    """The compiled graph. `prompt`: messages put before the conversation on every model call
    (the system prompt), never stored in the state. `max_rounds` None: no limit of its own (the
    caller's recursion limit and tool budget stop it)."""
    bound = model.bind_tools(list(tools))

    async def call_model(state: LoopState) -> dict[str, Any]:
        return {"messages": [await bound.ainvoke([*prompt, *state["messages"]])]}

    tool_node = ToolNode(list(tools), handle_tool_errors=handle_tool_errors)

    async def call_tools(state: LoopState) -> dict[str, Any]:
        result = await tool_node.ainvoke({"messages": state["messages"]})
        return {"messages": result["messages"], "rounds": state["rounds"] + 1}

    async def answer_now(state: LoopState) -> dict[str, Any]:
        # without tools: a model still searching could otherwise call one more instead of answering
        asked = HumanMessage(last_word or "")
        reply = await model.ainvoke([*prompt, *state["messages"], asked])
        return {"messages": [asked, reply]}

    def review_answer(state: LoopState) -> dict[str, Any]:
        if review is None or state["reviews"] >= max_reviews:
            return {}
        instruction = review(state["messages"])
        if not instruction:
            return {}
        return {"messages": [HumanMessage(instruction)], "reviews": state["reviews"] + 1}

    def after_model(state: LoopState) -> str:
        last = state["messages"][-1]
        if isinstance(last, AIMessage) and last.tool_calls:
            return "tools"
        return "review" if review is not None else END

    def after_tools(state: LoopState) -> str:
        if max_rounds is not None and state["rounds"] >= max_rounds and last_word:
            return "answer_now"
        return "model"

    def after_review(state: LoopState) -> str:
        return "model" if isinstance(state["messages"][-1], HumanMessage) else END

    graph = StateGraph(LoopState)
    graph.add_node("model", call_model)
    graph.add_node("tools", call_tools)
    graph.add_node("answer_now", answer_now)
    graph.add_node("review", review_answer)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", after_model, ["tools", "review", END])
    graph.add_conditional_edges("tools", after_tools, ["model", "answer_now"])
    graph.add_edge("answer_now", "review" if review is not None else END)
    graph.add_conditional_edges("review", after_review, ["model", END])
    return graph.compile()


async def run_tool_loop(
    model: Any,
    tools: Sequence[BaseTool],
    messages: Sequence[BaseMessage],
    *,
    recursion_limit: int = 25,
    **options: Any,
) -> list[BaseMessage]:
    """Runs the loop on `messages` and returns the whole conversation it ended with."""
    app = build_tool_loop(model, tools, **options)
    state: Any = {"messages": list(messages), "rounds": 0, "reviews": 0}
    result = await app.ainvoke(state, {"recursion_limit": recursion_limit})
    return list(result["messages"])
