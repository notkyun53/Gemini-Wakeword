"""
Answers the transcribed question using whichever provider is picked in
config.yaml: Gemini, Groq, or NVIDIA NIM. Groq and NVIDIA both expose
OpenAI-compatible chat endpoints, so they share one code path; Gemini uses
Google's own SDK.

When cfg["enable_actions"] is true, the model is given tool/function access
(see actions.py) and can choose to DO something (open an app, take a
screenshot, shut down...) instead of just answering in words. Gemini's SDK
takes the actual Python functions as tools and calls them automatically;
Groq/NVIDIA need a manual "model asks for a tool -> we run it -> send the
result back" loop, since the OpenAI-style API doesn't execute functions for you.
"""

from openai import OpenAI
from google import genai
from google.genai import types as genai_types

import actions


SYSTEM_PROMPT = (
    "You are a fast voice assistant popping up on someone's Windows desktop, "
    "like Google Assistant on Android. Answer in 1-3 short sentences unless "
    "the question clearly needs more detail. No markdown, since this is "
    "shown in a small popup window. If a tool is available and the user is "
    "clearly asking you to DO something (open an app, take a screenshot, "
    "shut down, etc.) rather than asking a question, call the matching tool "
    "instead of just describing what you'd do. "
    "If computer-control tools are available: for clicking a button/menu/field "
    "in a normal Windows app, always use click_control (it finds things by "
    "name via the accessibility tree) rather than click_at/move_mouse, which "
    "are blind pixel coordinates with no idea what's actually there. If "
    "you're not sure what's on screen or what a window contains, call "
    "describe_screen or list_window_controls first rather than guessing."
)


def ask(provider: str, question: str, cfg: dict) -> str:
    use_tools = cfg.get("enable_actions", False)

    if provider == "gemini":
        return _ask_gemini(question, cfg, use_tools)
    elif provider == "groq":
        return _ask_openai_compatible(
            question, cfg,
            api_key=cfg["groq_api_key"],
            base_url="https://api.groq.com/openai/v1",
            model=cfg["groq_model"],
            use_tools=use_tools,
        )
    elif provider == "nvidia":
        return _ask_openai_compatible(
            question, cfg,
            api_key=cfg["nvidia_api_key"],
            base_url="https://integrate.api.nvidia.com/v1",
            model=cfg["nvidia_model"],
            use_tools=use_tools,
        )
    else:
        raise ValueError(f"Unknown provider in config.yaml: {provider!r}")


def _ask_gemini(question: str, cfg: dict, use_tools: bool) -> str:
    client = genai.Client(api_key=cfg["gemini_api_key"])

    tools = None
    if use_tools:
        funcs, _ = actions.enabled_tools(cfg)
        tools = funcs  # plain Python functions: google-genai builds the
        # schemas itself from type hints + docstrings and calls them
        # automatically (this is the SDK's default behavior, not opt-in).

    response = client.models.generate_content(
        model=cfg["gemini_model"],
        contents=question,
        config=genai_types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT, tools=tools
        ),
    )
    return response.text.strip()


def _ask_openai_compatible(
    question: str, cfg: dict, api_key: str, base_url: str, model: str, use_tools: bool
) -> str:
    client = OpenAI(api_key=api_key, base_url=base_url)
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]

    if not use_tools:
        completion = client.chat.completions.create(
            model=model, messages=messages, max_tokens=300
        )
        return completion.choices[0].message.content.strip()

    funcs, schemas = actions.enabled_tools(cfg)
    func_map = {f.__name__: f for f in funcs}

    completion = client.chat.completions.create(
        model=model, messages=messages, tools=schemas, tool_choice="auto", max_tokens=300
    )
    msg = completion.choices[0].message

    if not msg.tool_calls:
        return (msg.content or "").strip()

    # Run every tool call the model asked for, then let it phrase a final
    # reply using the results (so "opened notepad" sounds natural, not raw).
    messages.append(msg.model_dump(exclude_unset=True))
    for call in msg.tool_calls:
        import json

        fn = func_map.get(call.function.name)
        if fn is None:
            result = f"Unknown tool: {call.function.name}"
        else:
            try:
                args = json.loads(call.function.arguments or "{}")
                result = fn(**args)
            except Exception as e:
                result = f"Tool failed: {e}"
        messages.append(
            {"role": "tool", "tool_call_id": call.id, "content": str(result)}
        )

    follow_up = client.chat.completions.create(
        model=model, messages=messages, max_tokens=200
    )
    return follow_up.choices[0].message.content.strip()
