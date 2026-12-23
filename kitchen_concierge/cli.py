"""Interactive async CLI runner for Kitchen Concierge with persistent sessions & HITL support."""

from __future__ import annotations

import asyncio
import sys

from google.genai import types

from kitchen_concierge.agent import build_runner
from kitchen_concierge.config.settings import get_settings
from kitchen_concierge.memory.async_consolidator import get_async_consolidator


async def _interactive_loop(user_id: str = "default_user", session_id: str = "cli_session") -> None:
    runner = build_runner()
    settings = get_settings()
    sys.stdout.write(
        f"Kitchen Concierge CLI ({settings.app_name}) — type 'exit' to quit.\n"
        "Tip: try 'I have 20 minutes and want to use what is expiring in my pantry.'\n\n"
    )
    sys.stdout.flush()

    try:
        while True:
            try:
                user_text = await asyncio.to_thread(input, "you> ")
            except EOFError:
                break
            user_text = user_text.strip()
            if not user_text:
                continue
            if user_text.lower() in {"exit", "quit"}:
                break

            content = types.Content(role="user", parts=[types.Part.from_text(text=user_text)])
            async for event in runner.run_async(
                user_id=user_id,
                session_id=session_id,
                new_message=content,
            ):
                # Handle ADK Human-in-the-Loop confirmation pause events interactively
                for fn_call in event.get_function_calls():
                    if fn_call.name == "adk_request_confirmation":
                        hint = (fn_call.args or {}).get("hint", "Confirm high-stakes action?")
                        answer = await asyncio.to_thread(input, f"[HITL Confirmation] {hint} (y/N): ")
                        confirmed = answer.strip().lower() in {"y", "yes"}
                        confirm_msg = types.Content(
                            role="user",
                            parts=[
                                types.Part(
                                    function_response=types.FunctionResponse(
                                        id=fn_call.id,
                                        name="adk_request_confirmation",
                                        response={"confirmed": confirmed},
                                    )
                                )
                            ],
                        )
                        async for resumed_event in runner.run_async(
                            user_id=user_id,
                            session_id=session_id,
                            invocation_id=event.invocation_id,
                            new_message=confirm_msg,
                        ):
                            _emit_text(resumed_event)
                _emit_text(event)
    finally:
        await get_async_consolidator().shutdown()


def _emit_text(event: object) -> None:
    content = getattr(event, "content", None)
    if not content or not getattr(content, "parts", None):
        return
    texts = [p.text for p in content.parts if getattr(p, "text", None)]
    if texts:
        author = getattr(event, "author", "agent")
        sys.stdout.write(f"\n[{author}] {' '.join(texts)}\n\n")
        sys.stdout.flush()


def main() -> None:
    """Run the interactive Kitchen Concierge CLI."""
    asyncio.run(_interactive_loop())


if __name__ == "__main__":
    main()
